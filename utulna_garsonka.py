# -*- coding: utf-8 -*-
"""
ÚTULNÁ GARSONKA – satirický realitní spot (9:16, 30 fps, 28 s / 840 snímků)

Samostatný procedurální skript pro Blender 4.2 LTS – 5.3.
Spuštění:  Scripting > Open > Run Script   (nebo přes MCP / `blender -P utulna_garsonka.py`)
Render:    Ctrl+F12  ->  //utulna_garsonka_cs.mp4 (nebo _en podle LANGUAGE)

POZOR: skript smaže objekty a kolekce v AKTUÁLNÍ scéně (ostatní scény nechá být).

Souřadnice (metry): X 0–2.1 = šířka, Y 0–2.7 = hloubka, Z 0–2.5 = výška.
  Y=0    přední stěna (dveře, záchod)      Y=2.7  okno s „výhledem“ na cihly
  X=0    kuchyň se sprchou                 X=2.1  sklápěcí postel + okénko na trať
"""

import math
import os
import random

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

# ─────────────────────────────── NASTAVENÍ ───────────────────────────────
W, D, H = 2.1, 2.7, 2.5          # vnitřní rozměry místnosti
T = 0.12                         # tloušťka stěn
FPS, F_START, F_END = 30, 1, 840
RES_X, RES_Y = 1080, 1920
SAMPLES = 64
USE_RAYTRACING = True            # hezčí odrazy; vypni pro rychlejší render
USE_MOTION_BLUR = False          # rozmaže vlak; render je výrazně pomalejší
SHOW_CAPTIONS = True             # realitní popisky nahoře v záběru
LANGUAGE = "cs"                  # jazyk popisků a cenovky: "cs" nebo "en"
#                od, do, ohnisko záběru [mm]
CAPTION_TIMES = ((8, 144, 15), (190, 322, 35), (362, 474, 35), (508, 638, 35), (668, 746, 35))
TEXTS = {
    "cs": {
        "captions": ("Útulný, světlem\nzalitý prostor", "Multifunkční kuchyně\ns wellness koutem",
                     "Exkluzivní výhled\na naprosté soukromí", "Perfektní dopravní\ndostupnost",
                     "Prakticky řešená\nnoční zóna"),
        "price": "24 900 Kč / měs.",
        "price_sub": "(+ energie a odvaha)",
    },
    "en": {
        "captions": ("Cosy, sun-drenched\nliving space", "Multifunctional kitchen\nwith wellness corner",
                     "Exclusive view,\ntotal privacy", "Excellent transport\nlinks",
                     "Cleverly designed\nsleeping area"),
        "price": "CZK 24,900 / month",
        "price_sub": "(+ utilities and courage)",
    },
}
OUTPUT = f"//utulna_garsonka_{LANGUAGE}.mp4"
SOUND = f"zvuk_{LANGUAGE}.wav"   # dabing + efekty; stačí uložit do stejné složky jako .blend
F_END_SOUND = 954                # se zvukem se poslední záběr podrží, než hlas domluví

F_CURTAIN = 380                  # roztažení závěsů
F_TRAIN = (520, 610)             # průjezd vlaku
F_BED = 682                      # začátek pádu postele
F_OPEN = 648                     # skrytí přední stěny, stropu a okolí trati
F_PRICE = 770                    # cenovka

PREFIX = "GARS_"                 # prefix všech vytvořených datablocků
COLLECTIONS = ("Room", "Kitchen_Shower", "Window_BrickWall", "Train",
               "Bed_Toilet", "Lighting", "Camera_Text")

rng = random.Random(24900)
scene = bpy.context.scene
COL = {}
MAT = {}


# ─────────────────────────────── ÚKLID ───────────────────────────────────
def clean_scene():
    """Smaže jen obsah aktuální scény. Žádný read_factory_settings()."""
    active = bpy.context.view_layer.objects.active
    if active and active.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except RuntimeError:
            pass

    for obj in list(scene.collection.all_objects):
        if len(obj.users_scene) > 1:            # sdílený s jinou scénou -> jen odpojit
            for c in list(obj.users_collection):
                if c == scene.collection:
                    c.objects.unlink(obj)
        else:
            bpy.data.objects.remove(obj, do_unlink=True)

    others = set()
    for s in bpy.data.scenes:
        if s != scene:
            others.update(s.collection.children_recursive)
    for c in list(scene.collection.children_recursive):
        if c not in others:
            bpy.data.collections.remove(c)
    for c in list(scene.collection.children):   # zbyly jen sdílené kolekce
        scene.collection.children.unlink(c)

    for m in [m for m in scene.timeline_markers if m.name.startswith(PREFIX)]:
        scene.timeline_markers.remove(m)

    # Osiřelá data z předchozího spuštění TOHOTO skriptu
    for store in (bpy.data.meshes, bpy.data.curves, bpy.data.lights, bpy.data.cameras,
                  bpy.data.materials, bpy.data.worlds, bpy.data.actions):
        for block in list(store):
            if block.name.startswith(PREFIX) and block.users == 0:
                store.remove(block)


# ─────────────────────────────── MATERIÁLY ───────────────────────────────
def node_tree_of(block):
    """Node tree materiálu/worldu (v 5.x existuje vždy, ve 4.x se musí zapnout)."""
    if block.node_tree is None:
        block.use_nodes = True
    return block.node_tree


def set_input(node, names, value):
    """Nastaví první existující vstup – názvy se mezi verzemi měnily."""
    for n in names:
        sock = node.inputs.get(n)
        if sock is not None:
            sock.default_value = value
            return sock
    return None


def material(key, color, rough=0.5, metal=0.0, emit=0.0, emit_color=None,
             alpha=1.0, coat=0.0, noise=None, spec=0.5):
    """Principled BSDF. noise=(měřítko_xyz, síla) přidá jemnou barevnou kresbu."""
    mat = bpy.data.materials.new(PREFIX + key)
    nt = node_tree_of(mat)
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (300, 0)
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    nt.links.new(bsdf.outputs[0], out.inputs['Surface'])

    rgba = (*color, 1.0)
    set_input(bsdf, ("Base Color",), rgba)
    set_input(bsdf, ("Roughness",), rough)
    set_input(bsdf, ("Metallic",), metal)
    set_input(bsdf, ("Alpha",), alpha)
    set_input(bsdf, ("Specular IOR Level", "Specular"), spec)
    set_input(bsdf, ("Coat Weight", "Clearcoat"), coat)
    set_input(bsdf, ("Emission Color", "Emission"), (*(emit_color or color), 1.0))
    set_input(bsdf, ("Emission Strength",), emit)

    if noise:
        scale, amount = noise
        tc = nt.nodes.new('ShaderNodeTexCoord')
        mp = nt.nodes.new('ShaderNodeMapping')
        tx = nt.nodes.new('ShaderNodeTexNoise')
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        for i, n in enumerate((tc, mp, tx, ramp)):
            n.location = (-900 + i * 220, 0)
        mp.inputs['Scale'].default_value = scale
        set_input(tx, ("Scale",), 1.0)
        set_input(tx, ("Detail",), 5.0)
        ramp.color_ramp.elements[0].position = 0.3
        ramp.color_ramp.elements[1].position = 0.7
        ramp.color_ramp.elements[0].color = (*[c * (1 - amount) for c in color], 1)
        ramp.color_ramp.elements[1].color = (*[min(1, c * (1 + amount * .4)) for c in color], 1)
        nt.links.new(tc.outputs['Object'], mp.inputs['Vector'])
        nt.links.new(mp.outputs['Vector'], tx.inputs['Vector'])
        nt.links.new(tx.outputs[0], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], bsdf.inputs['Base Color'])

    if alpha < 1.0:
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = 'BLENDED'
        elif hasattr(mat, "blend_method"):
            mat.blend_method = 'BLEND'
    mat.diffuse_color = (*color, alpha)
    MAT[key] = mat
    return mat


def emission_socket(mat):
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    return bsdf.inputs["Emission Strength"]


def build_materials():
    material("wall", (0.86, 0.82, 0.74), 0.85)
    material("ceiling", (0.90, 0.88, 0.84), 0.9)
    material("white", (0.88, 0.87, 0.84), 0.35)
    material("trim", (0.92, 0.91, 0.88), 0.3, coat=0.2)
    grain = ((2.0, 22.0, 22.0), 0.28)           # kresba dřeva podél X
    grain_y = ((22.0, 2.0, 22.0), 0.28)         # podél Y
    for i, c in enumerate(((.56, .36, .19), (.62, .41, .23), (.50, .31, .16), (.66, .45, .27))):
        material(f"floor{i}", c, 0.42, coat=0.15, noise=grain_y)
    material("oak", (0.60, 0.40, 0.22), 0.45, noise=grain_y)
    material("counter", (0.48, 0.29, 0.14), 0.4, noise=grain)
    material("sage", (0.36, 0.43, 0.35), 0.45)
    material("chrome", (0.80, 0.81, 0.83), 0.12, 1.0)
    material("steel", (0.55, 0.56, 0.58), 0.28, 1.0)
    material("black", (0.018, 0.018, 0.02), 0.18, coat=0.5)
    material("dark", (0.03, 0.03, 0.033), 0.6)
    material("hot", (0.25, 0.03, 0.015), 0.5, emit=0.9, emit_color=(1.0, 0.03, 0.0))
    material("tile", (0.86, 0.87, 0.85), 0.12, coat=0.4)
    material("toaster", (0.62, 0.08, 0.06), 0.22, coat=0.6)
    material("toast", (0.50, 0.26, 0.09), 0.9)
    material("water", (0.45, 0.75, 0.95), 0.05, emit=0.35, emit_color=(0.5, 0.8, 1.0))
    material("towel", (0.75, 0.38, 0.27), 0.95)
    material("rug", (0.80, 0.72, 0.60), 0.95, noise=((60, 60, 60), 0.25))
    material("glass", (0.85, 0.93, 0.95), 0.03, alpha=0.05)
    material("curtain", (0.95, 0.74, 0.44), 0.9, emit=1.0, emit_color=(1.0, 0.46, 0.12))
    material("mortar", (0.33, 0.30, 0.27), 0.95)
    for i, c in enumerate(((.36, .12, .07), (.42, .16, .09), (.28, .09, .06), (.33, .15, .10))):
        material(f"brick{i}", c, 0.92, noise=((30, 30, 30), 0.35))
    material("ac", (0.66, 0.63, 0.53), 0.55, noise=((7, 7, 2.5), 0.30))
    material("rust", (0.27, 0.10, 0.04), 0.9)
    material("pot", (0.85, 0.80, 0.72), 0.6)
    material("soil", (0.06, 0.035, 0.02), 1.0)
    material("leaf", (0.07, 0.22, 0.07), 0.4, coat=0.15)
    material("leaf2", (0.12, 0.30, 0.09), 0.4, coat=0.15)
    material("stem", (0.20, 0.16, 0.07), 0.8)
    material("ceramic", (0.90, 0.90, 0.89), 0.08, coat=0.6)
    material("bowlwater", (0.30, 0.48, 0.55), 0.05)
    material("mattress", (0.88, 0.87, 0.83), 0.9)
    material("duvet", (0.33, 0.45, 0.55), 0.95)
    material("pillow", (0.90, 0.88, 0.84), 0.95)
    material("bulb", (1.0, 0.85, 0.6), 0.4, emit=6.0, emit_color=(1.0, 0.74, 0.42))
    material("train_red", (0.60, 0.01, 0.01), 0.25, coat=0.5, emit=0.22)
    material("train_white", (0.85, 0.85, 0.85), 0.25, coat=0.5, emit=0.30)
    material("train_win", (1.0, 0.85, 0.55), 0.3, emit=2.2, emit_color=(1.0, 0.62, 0.22))
    material("dusk", (0.10, 0.14, 0.24), 1.0, emit=0.9, emit_color=(0.30, 0.36, 0.55))
    material("city", (0.03, 0.035, 0.05), 1.0)
    material("plinth", (0.80, 0.78, 0.74), 0.6)
    material("card", (1.0, 1.0, 1.0), 0.6, emit=1.1, emit_color=(1, 1, 1))
    material("price", (0.55, 0.0, 0.004), 0.6, spec=0.1, emit=0.12)
    material("sub", (0.004, 0.004, 0.005), 1.0, spec=0.0)   # bez odlesku = vždy čitelné


# ─────────────────────────────── GEOMETRIE ───────────────────────────────
def add_object(name, data, col, loc=(0, 0, 0), rot=(0, 0, 0), parent=None):
    obj = bpy.data.objects.new(PREFIX + name, data)
    COL[col].objects.link(obj)
    obj.location = loc
    obj.rotation_euler = rot
    if parent is not None:
        obj.parent = parent                     # loc/rot jsou pak lokální k rodiči
    return obj


def empty(name, col, loc=(0, 0, 0), parent=None):
    obj = add_object(name, None, col, loc, parent=parent)
    obj.empty_display_size = 0.15
    return obj


def add_bevel(obj, width, segments=2):
    if width > 0:
        m = obj.modifiers.new("Bevel", 'BEVEL')
        m.width = width
        m.segments = segments
        m.limit_method = 'ANGLE'
        m.angle_limit = math.radians(35)
        m.harden_normals = True
    return obj


def mesh_object(name, bm, col, mats, loc=(0, 0, 0), rot=(0, 0, 0), parent=None,
                bevel=0.0, segments=2, fix_normals=True):
    """bmesh -> objekt; hladké stínování s ostrými hranami (bez use_auto_smooth)."""
    if fix_normals:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(PREFIX + name)
    bm.to_mesh(me)
    bm.free()
    for m in ([mats] if isinstance(mats, str) else mats):
        me.materials.append(MAT[m])
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=math.radians(40))
    return add_bevel(add_object(name, me, col, loc, rot, parent), bevel, segments)


def bm_box(bm, center, size, mat=0, rot=None):
    mtx = Matrix.Translation(center)
    if rot:
        mtx = mtx @ Euler(rot).to_matrix().to_4x4()
    res = bmesh.ops.create_cube(bm, size=1.0, matrix=mtx @ Matrix.Diagonal((*size, 1.0)))
    for f in {f for v in res['verts'] for f in v.link_faces}:
        f.material_index = mat


def box(name, col, center, size, mat, bevel=0.004, rot=(0, 0, 0), parent=None, segments=2):
    bm = bmesh.new()
    bm_box(bm, (0, 0, 0), size)
    return mesh_object(name, bm, col, mat, center, rot, parent, bevel, segments)


def boxes(name, col, items, mat, bevel=0.003, loc=(0, 0, 0), rot=(0, 0, 0), parent=None):
    """Víc kvádrů v jednom objektu: items = [(střed, rozměr), ...]"""
    bm = bmesh.new()
    for c, s in items:
        bm_box(bm, c, s)
    return mesh_object(name, bm, col, mat, loc, rot, parent, bevel)


def lathe(name, col, profile, mat, loc=(0, 0, 0), rot=(0, 0, 0), parent=None,
          seg=40, scale=(1, 1), bevel=0.0):
    """Rotační těleso kolem Z z profilu [(poloměr, z), ...]. scale = ovál v X/Y."""
    bm = bmesh.new()
    rings = []
    for r, z in profile:
        if r < 1e-6:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * scale[0] * math.cos(2 * math.pi * i / seg),
                                        r * scale[1] * math.sin(2 * math.pi * i / seg), z))
                          for i in range(seg)])
    for a, b in zip(rings, rings[1:]):
        for i in range(seg):
            j = (i + 1) % seg
            if len(a) == 1 and len(b) > 1:
                bm.faces.new((a[0], b[j], b[i]))
            elif len(b) == 1 and len(a) > 1:
                bm.faces.new((a[i], a[j], b[0]))
            elif len(a) > 1:
                bm.faces.new((a[i], a[j], b[j], b[i]))
    return mesh_object(name, bm, col, mat, loc, rot, parent, bevel)


def cylinder(name, col, r, h, mat, loc, rot=(0, 0, 0), parent=None, bevel=0.002, seg=32):
    return lathe(name, col, [(0, -h / 2), (r, -h / 2), (r, h / 2), (0, h / 2)],
                 mat, loc, rot, parent, seg, bevel=bevel)


def tube(name, col, points, radius, mat, parent=None, smooth=True):
    """Trubka/hadice podél bodů."""
    cu = bpy.data.curves.new(PREFIX + name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = radius
    cu.bevel_resolution = 4
    cu.use_fill_caps = True
    sp = cu.splines.new('BEZIER')
    sp.bezier_points.add(len(points) - 1)
    for bp, p in zip(sp.bezier_points, points):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = 'AUTO' if smooth else 'VECTOR'
    cu.materials.append(MAT[mat])
    return add_object(name, cu, col, parent=parent)


def wall_with_hole(name, col, mat, axis, pos, u0, u1, v0, v1, hole):
    """Stěna s otvorem jako jeden čistý mesh – žádný boolean, žádný solver.
    axis='Y': stěna na y=pos..pos+T (u=x, v=z); axis='X': x=pos..pos+T (u=y, v=z)."""
    hu0, hu1, hv0, hv1 = hole
    us, vs = (u0, hu0, hu1, u1), (v0, hv0, hv1, v1)
    bm = bmesh.new()

    def vert(u, v, d):
        return bm.verts.new((u, pos + d, v) if axis == 'Y' else (pos + d, u, v))

    grid = [[[vert(u, v, d) for v in vs] for u in us] for d in (0, T)]
    for g in grid:
        for i in range(3):
            for j in range(3):
                if (i, j) != (1, 1):
                    bm.faces.new((g[i][j], g[i + 1][j], g[i + 1][j + 1], g[i][j + 1]))
    a, b = grid
    for i in range(3):                          # vnější obvod
        for j in (0, 3):
            bm.faces.new((a[i][j], a[i + 1][j], b[i + 1][j], b[i][j]))
            bm.faces.new((a[j][i], a[j][i + 1], b[j][i + 1], b[j][i]))
    for p, q in (((1, 1), (2, 1)), ((2, 1), (2, 2)), ((2, 2), (1, 2)), ((1, 2), (1, 1))):
        bm.faces.new((a[p[0]][p[1]], a[q[0]][q[1]], b[q[0]][q[1]], b[p[0]][p[1]]))
    return mesh_object(name, bm, col, mat, bevel=0.005)


# ─────────────────────────────── ANIMACE ─────────────────────────────────
def iter_fcurves(id_block):
    """F-křivky napříč verzemi: staré Action.fcurves i vrstvené akce (4.4+/5.x)."""
    ad = id_block.animation_data
    if not ad or not ad.action:
        return
    act = ad.action
    if getattr(act, "layers", None):
        for layer in act.layers:
            for strip in layer.strips:
                for bag in getattr(strip, "channelbags", ()):
                    yield from bag.fcurves
    elif hasattr(act, "fcurves"):
        yield from act.fcurves


def set_interp(id_block, interp, path=None, easing=None):
    for fc in iter_fcurves(id_block):
        if path is None or fc.data_path == path:
            for kp in fc.keyframe_points:
                kp.interpolation = interp
                if easing:
                    kp.easing = easing


def key(owner, path, frame, value, index=-1):
    """Nastaví hodnotu a vloží klíč. index>=0 = jen jedna osa."""
    if index >= 0:
        getattr(owner, path)[index] = value
        owner.keyframe_insert(path, index=index, frame=frame)
    else:
        setattr(owner, path, value)
        owner.keyframe_insert(path, frame=frame)


def key_hidden(objs, frame_states):
    """Skrývání v renderu i viewportu: [(snímek, skrýt?), ...]"""
    for o in objs:
        for f, hidden in frame_states:
            key(o, "hide_render", f, hidden)
            key(o, "hide_viewport", f, hidden)
        set_interp(o, 'CONSTANT', "hide_render")
        set_interp(o, 'CONSTANT', "hide_viewport")


# ─────────────────────────────── MÍSTNOST ────────────────────────────────
WIN = (0.50, 1.42, 0.92, 2.12)        # velké okno v zadní stěně: x0 x1 z0 z1
WIN2 = (0.98, 1.72, 1.46, 2.08)       # okénko v pravé stěně:     y0 y1 z0 z1


def build_room():
    """Vrací objekty, které se na konci skryjí (strop, přední stěna, lustr, dveře)."""
    c = "Room"
    # Prkna podlahy – jeden mesh, střídané odstíny
    bm = bmesh.new()
    plank, n = 0.15, 14
    for i in range(n):
        y = -rng.uniform(0.0, 0.7)
        while y < D:
            ln = rng.uniform(0.7, 1.2)
            y0, y1 = max(y, 0), min(y + ln, D)
            if y1 - y0 > 0.02:
                bm_box(bm, ((i + .5) * plank, (y0 + y1) / 2, -0.01),
                       (plank - .002, y1 - y0 - .002, 0.02), rng.randrange(4))
            y += ln
    mesh_object("Podlaha", bm, c, [f"floor{i}" for i in range(4)], bevel=0.0015, segments=1)
    box("Podklad", c, (W / 2, D / 2, -0.07), (W + 2 * T, D + 2 * T, 0.10), "trim", 0.004)
    box("Podstavec", c, (W / 2, D / 2 + .12, -0.19), (W + .7, D + .9, 0.14), "plinth", 0.03, segments=4)

    wall_with_hole("Stena_zadni", c, "wall", 'Y', D, -T, W + T, -.02, H, WIN)
    wall_with_hole("Stena_prava", c, "wall", 'X', W, 0, D, -.02, H, WIN2)
    box("Stena_leva", c, (-T / 2, D / 2, H / 2 - .01), (T, D, H + .02), "wall", 0.005)
    front = box("Stena_predni", c, (W / 2, -T / 2, H / 2 - .01), (W + 2 * T, T, H + .02), "wall", 0.005)
    ceil = box("Strop", c, (W / 2, D / 2, H + .05), (W + 2 * T, D + 2 * T, .10), "ceiling", 0.005)

    boxes("Listy", c, [((W / 2, D - .007, .035), (W, .014, .07)),
                       ((.007, D / 2, .035), (.014, D, .07)),
                       ((W - .007, D / 2, .035), (.014, D, .07))], "trim", 0.003)

    door = boxes("Dvere", c, [((.50, .018, 1.0), (.72, .036, 2.0))], "trim", 0.006)
    frame = boxes("Zarubne", c, [((.11, .02, 1.02), (.06, .05, 2.04)),
                                 ((.89, .02, 1.02), (.06, .05, 2.04)),
                                 ((.50, .02, 2.06), (.84, .05, .06))], "oak", 0.005)
    handle = tube("Klika", c, [(.80, .03, 1.02), (.80, .08, 1.02), (.70, .08, 1.02)], .008, "chrome", smooth=False)

    # Závěsné minimalistické světlo
    lx, ly, up = 1.08, 1.45, .12
    cord = tube("Lustr_kabel", c, [(lx, ly, H), (lx, ly, 2.17 + up)], .004, "dark", smooth=False)
    shade = lathe("Lustr_stinidlo", c,
                  [(.0, 2.19), (.025, 2.19), (.035, 2.16), (.11, 2.09), (.15, 2.00),
                   (.146, 2.00), (.105, 2.085), (.03, 2.15), (.0, 2.155)], "sage", (lx, ly, up))
    bulb = lathe("Lustr_zarovka", c, [(0, -.04), (.025, -.032), (.04, 0), (.025, .032), (0, .04)],
                 "bulb", (lx, ly, 2.06 + up))

    lathe("Koberec", c, [(0, 0), (.36, 0), (.37, .006), (.36, .012), (0, .012)], "rug",
          (.98, 1.72, .001), seg=64)
    build_plant(c, 1.76, 2.49)
    return [front, ceil, door, frame, handle, cord, shade, bulb]


def build_plant(c, px, py):
    lathe("Kvetinac", c, [(0, 0), (.095, 0), (.125, .25), (.13, .26), (.13, .275), (.113, .275),
                          (.108, .24), (0, .24)], "pot", (px, py, 0), bevel=0.003)
    cylinder("Hlina", c, .108, .012, "soil", (px, py, .242))
    bm = bmesh.new()
    n_leaf = 26
    for k in range(n_leaf):
        t = k / (n_leaf - 1)
        ang = k * 2.39996                                   # zlatý úhel
        base = Vector((px, py, .42 + .72 * t))
        d = Vector((math.cos(ang), math.sin(ang), 0))
        side = Vector((-d.y, d.x, 0))
        ln = .27 - .10 * t + rng.uniform(-.02, .02)
        wd = ln * .30
        rise = .35 + .9 * t
        rows = []
        for i in range(8):
            s = i / 7
            p = base + d * (ln * s) + Vector((0, 0, ln * (rise * s - (.75 - .2 * t) * s * s * 1.3)))
            w = wd * math.sin(math.pi * min(1, s * .93 + .05)) ** .8
            rows.append([p - side * w + Vector((0, 0, w * .35)), p, p + side * w + Vector((0, 0, w * .35))])
        vr = [[bm.verts.new((min(max(v.x, .02), W - .02), min(v.y, D - .02), v.z)) for v in r] for r in rows]
        for a, b in zip(vr, vr[1:]):
            for j in range(2):
                f = bm.faces.new((a[j], a[j + 1], b[j + 1], b[j]))
                f.material_index = k % 2
    mesh_object("Listy_rostliny", bm, c, ["leaf", "leaf2"], fix_normals=False)
    tube("Kmen", c, [(px, py, .22), (px + .015, py - .01, .6), (px, py, 1.15)], .010, "stem")


# ─────────────────────────── KUCHYŇ + SPRCHA ─────────────────────────────
STOVE = Vector((0.27, 1.47, 0.931))   # plotýnka přímo pod sprchou


def build_kitchen():
    c = "Kitchen_Shower"
    y0, y1, dep, top = .80, 1.70, .50, .90
    ym = (y0 + y1) / 2
    box("Sokl", c, (dep / 2 - .03, ym, .04), (dep - .06, y1 - y0 - .02, .08), "dark", .002)
    box("Skrinka", c, (dep / 2 - .01, ym, .47), (dep - .02, y1 - y0, .78), "sage", .004)
    boxes("Dvirka", c, [((dep, y0 + .225, .47), (.02, .435, .75)),
                        ((dep, y1 - .225, .47), (.02, .435, .75))], "sage", .005)
    for y in (ym - .05, ym + .05):
        tube(f"Uchytka_{y:.2f}", c, [(dep + .008, y, .60), (dep + .032, y, .60),
                                     (dep + .032, y, .76), (dep + .008, y, .76)], .005, "chrome", smooth=False)
    box("Deska", c, (dep / 2 + .012, ym, top - .02), (dep + .025, y1 - y0 + .02, .04), "counter", .005)

    # Obklad
    bm = bmesh.new()
    for i in range(9):
        for j in range(6):
            bm_box(bm, (.006, y0 + .05 + i * .1, top + .05 + j * .1), (.012, .097, .097))
    mesh_object("Obklad", bm, c, "tile", bevel=.002)

    # Dvouplotýnkový vařič
    box("Varic", c, (.27, 1.345, top + .012), (.32, .54, .024), "black", .006)
    for i, (y, m) in enumerate(((1.47, "hot"), (1.22, "dark"))):
        lathe(f"Plotynka_{i}", c, [(0, 0), (.088, 0), (.088, .006), (.078, .008), (0, .008)],
              m, (.27, y, top + .022), bevel=.001)
        cylinder(f"Knoflik_{i}", c, .013, .016, "steel", (.44, y, top + .03))

    # Hrnec s poklicí
    z = top + .031
    lathe("Hrnec", c, [(0, 0), (.080, 0), (.084, .006), (.084, .125), (.088, .128), (.088, .132), (.079, .132),
                       (.079, .01), (0, .01)], "steel", (.27, 1.22, z))
    lathe("Poklice", c, [(.086, .133), (.084, .139), (.05, .152), (.012, .156), (.010, .168), (.018, .174),
                         (.016, .184), (0, .186)], "chrome", (.27, 1.22, z))
    for s in (-1, 1):
        x = .27 + s * .082
        tube(f"Ucho_{s}", c, [(x, 1.195, z + .10), (x + s * .03, 1.205, z + .10),
                              (x + s * .03, 1.235, z + .10), (x, 1.245, z + .10)], .005, "dark")

    # Toustovač
    box("Toustovac", c, (.24, .93, top + .095), (.28, .16, .17), "toaster", .025, segments=5)
    boxes("Toustovac_sloty", c, [((.24, .90, top + .1795), (.20, .024, .003)),
                                 ((.24, .96, top + .1795), (.20, .024, .003))], "dark", 0)
    boxes("Tousty", c, [((.24, .90, top + .19), (.12, .014, .08)),
                        ((.24, .96, top + .18), (.12, .014, .08))], "toast", .005)
    box("Toustovac_paka", c, (.385, .93, top + .12), (.025, .035, .012), "chrome", .003)

    # ── Sprcha přímo nad vařičem ──
    sx, sy = STOVE.x, STOVE.y
    tube("Sprcha_tyc", c, [(.045, sy, 1.16), (.045, sy, 2.08), (.07, sy, 2.11), (sx, sy, 2.11), (sx, sy, 2.02)],
         .010, "chrome", smooth=False)
    lathe("Sprcha_hlavice", c, [(0, .045), (.016, .045), (.022, .025), (.105, .012), (.112, .005),
                                (.112, -.004), (.106, -.008), (0, -.008)], "chrome", (sx, sy, 1.98), seg=56)
    bm = bmesh.new()
    for ring, cnt in ((.03, 6), (.058, 12), (.086, 18)):
        for i in range(cnt):
            a = 2 * math.pi * i / cnt
            bm_box(bm, (ring * math.cos(a), ring * math.sin(a), 0), (.007, .007, .006))
    mesh_object("Sprcha_trysky", bm, c, "dark", (sx, sy, 1.971))
    cylinder("Baterie", c, .024, .17, "chrome", (.05, sy, 1.15), (math.pi / 2, 0, 0), bevel=.004)
    for s, m in ((-1, "hot"), (1, "water")):
        cylinder(f"Kohout_{s}", c, .021, .035, "chrome", (.05, sy + s * .105, 1.15), (math.pi / 2, 0, 0), bevel=.004)
        cylinder(f"Kohout_znacka_{s}", c, .006, .004, m, (.072, sy + s * .105, 1.15), (0, math.pi / 2, 0), bevel=0)
    tube("Sprcha_hadice", c, [(.055, sy + .03, 1.13), (.075, sy + .07, 1.02), (.085, sy + .15, 1.10),
                              (.065, sy + .17, 1.45), (.055, sy + .09, 1.80), (.07, sy + .035, 1.90)],
         .008, "steel")
    # ruční sprška v držáku
    cylinder("Sprska_drzadlo", c, .011, .15, "chrome", (.088, sy + .035, 1.92), (0, .35, 0), bevel=.003)
    cylinder("Sprska_hlava", c, .034, .018, "chrome", (.125, sy + .035, 2.00), (0, .95, 0), bevel=.005)

    # Odtokový rošt vedle linky
    gx, gy, g = .27, 1.95, .34
    box("Rost_jimka", c, (gx, gy, .003), (g, g, .004), "dark", 0)
    bars = [((gx, gy + s * g / 2, .007), (g + .02, .02, .012)) for s in (-1, 1)]
    bars += [((gx + s * g / 2, gy, .007), (.02, g - .02, .012)) for s in (-1, 1)]
    bars += [((gx - g / 2 + (i + 1) * g / 11, gy, .007), (.012, g, .010)) for i in range(10)]
    boxes("Rost", c, bars, "steel", .002)

    # Držák na ručník + ručník
    ty, tz = 1.97, 1.28
    tube("Drzak_rucniku", c, [(.0, ty - .17, tz), (.075, ty - .17, tz), (.075, ty + .17, tz), (.0, ty + .17, tz)],
         .007, "chrome", smooth=False)
    bm = bmesh.new()
    cols, prof = 14, [(.088, -.52), (.090, -.25), (.089, -.02), (.084, .010), (.075, .014), (.066, .010),
                      (.061, -.02), (.058, -.22), (.056, -.42)]
    rows = [[bm.verts.new((x + .005 * math.sin(i * 1.3) * min(1, abs(dz) * 5),
                           ty - .12 + .24 * i / cols, tz + dz)) for x, dz in prof] for i in range(cols + 1)]
    for a, b in zip(rows, rows[1:]):
        for j in range(len(prof) - 1):
            bm.faces.new((a[j], b[j], b[j + 1], a[j + 1]))
    tw = mesh_object("Rucnik", bm, c, "towel")
    sol = tw.modifiers.new("Tloustka", 'SOLIDIFY')
    sol.thickness = .006

    # ── Kapky: smyčka klíčů na Z (Q = zrychlující pád) ──
    z_top, z_bot = 1.962, STOVE.z + .004
    fall, period = 14, 27
    for i in range(3):
        ox, oy = ((-.03, .02), (.025, -.03), (.0, .05))[i]
        drop = lathe(f"Kapka_{i}", c, [(0, -.014), (.008, -.011), (.011, -.002), (.008, .008), (.003, .020), (0, .027)],
                     "water", (sx + ox, sy + oy, z_top), seg=16)
        ring = lathe(f"Cakanec_{i}", c, [(.9, 0), (1.0, .10), (1.1, 0)], "water",
                     (sx + ox, sy + oy, z_bot), seg=24)
        zero, one = (0, 0, 0), (1, 1, 1)
        key(drop, "scale", 1, zero)
        key(ring, "scale", 1, zero)
        f = 165 + i * 9
        while f < 345:
            key(drop, "scale", f, one)
            key(drop, "location", f, z_top, 2)
            key(drop, "location", f + fall, z_bot, 2)
            key(drop, "scale", f + fall, zero)
            key(ring, "scale", f + fall, (.006, .006, .05))
            key(ring, "scale", f + fall + 6, (.034, .034, .02))
            key(ring, "scale", f + fall + 7, zero)
            f += period
        set_interp(drop, 'CONSTANT', "scale")
        set_interp(drop, 'QUAD', "location", 'EASE_IN')
        for fc in iter_fcurves(ring):
            for kp in fc.keyframe_points:       # kroužek roste jen po dopadu, jinak skok
                kp.interpolation = 'LINEAR' if 0 < kp.co[1] <= .006 or kp.co[1] == .05 else 'CONSTANT'


# ─────────────────────────── OKNO + CIHLOVÁ ZEĎ ──────────────────────────
def build_window():
    c = "Window_BrickWall"
    x0, x1, z0, z1 = WIN
    gy = D + .05                                # rovina skla
    xm, zm, fw = (x0 + x1) / 2, (z0 + z1) / 2, .05
    boxes("Okno_ram", c, [((xm, gy, z0 + fw / 2), (x1 - x0, .06, fw)), ((xm, gy, z1 - fw / 2), (x1 - x0, .06, fw)),
                          ((x0 + fw / 2, gy, zm), (fw, .06, z1 - z0 - 2 * fw)), ((x1 - fw / 2, gy, zm), (fw, .06, z1 - z0 - 2 * fw)),
                          ((xm, gy, zm), (.06, .066, z1 - z0 - 2 * fw))], "trim", .006)
    box("Okno_sklo", c, (xm, gy, zm), (x1 - x0 - .06, .004, z1 - z0 - .06), "glass", 0)
    box("Parapet", c, (xm, D - .012, z0 - .012), (x1 - x0 + .12, .075, .028), "trim", .007)
    tube("Okno_klicka", c, [(xm, gy - .03, zm), (xm, gy - .055, zm), (xm, gy - .055, zm - .09)], .007, "chrome", smooth=False)

    # Cihlová zeď: líc přesně 20 cm za sklem
    face = gy + .20
    bm = bmesh.new()
    bw, bh, gap = .22, .068, .012
    for r in range(33):
        z = -.02 + (r + .5) * (bh + gap)
        x = -T - (bw / 2 if r % 2 else 0)
        while x < W + T:
            a, b = max(x, -T), min(x + bw, W + T)
            if b - a > .03 and z + bh / 2 < H + .1:
                jut = rng.uniform(0, .012)
                bm_box(bm, ((a + b) / 2, face + .05 + jut, z), (b - a, .10, bh), rng.randrange(4),
                       (rng.uniform(-.03, .03), rng.uniform(-.012, .012), rng.uniform(-.02, .02)))
            x += bw + gap
    mesh_object("Cihly", bm, c, [f"brick{i}" for i in range(4)], bevel=.005)
    box("Malta", c, (W / 2, face + .075, H / 2), (W + 2 * T, .10, H + .04), "mortar", 0)

    # Stará klimatizace (hloubka 14 cm, aby se do mezery vůbec vešla)
    ax, az, aw, ah, ad = xm - .10, 1.40, .62, .42, .14
    ay = face - ad / 2
    box("Klima_telo", c, (ax, ay, az), (aw, ad, ah), "ac", .012, segments=3)
    fx, fy = ax - .10, ay - ad / 2
    lathe("Klima_otvor", c, [(0, 0), (.165, 0), (.165, .004), (0, .004)], "dark", (fx, fy, az), (math.pi / 2, 0, 0))
    fan = empty("Klima_vrtule", c, (fx, fy - .007, az))
    boxes("Klima_lopatky", c, [((.07 * math.cos(a), 0, .07 * math.sin(a)), (.09, .004, .05))
                               for a in (0, math.pi / 2, math.pi, 3 * math.pi / 2)], "steel", 0, parent=fan)
    key(fan, "rotation_euler", 1, 0.0, 1)
    key(fan, "rotation_euler", F_END, math.radians(9 * F_END), 1)
    set_interp(fan, 'LINEAR')
    for i, r in enumerate((.05, .085, .12, .158)):
        tube(f"Klima_mrizka_{i}", c, [(fx + r * math.cos(a), fy - .016, az + r * math.sin(a))
                                      for a in [2 * math.pi * k / 24 for k in range(25)]], .003, "ac")
    boxes("Klima_zebra", c, [((ax + .20, fy - .003, az - .15 + k * .033), (.14, .008, .012)) for k in range(10)],
          "ac", .002)
    boxes("Klima_rez", c, [((ax + .29, fy - .001, az - .13), (.012, .003, .14)),
                           ((ax - .28, fy - .001, az - .16), (.018, .003, .09)),
                           ((ax + .02, face - .004, az - .30), (.03, .006, .18))], "rust", 0)
    boxes("Klima_konzole", c, [((ax + s * .22, ay + .01, az - ah / 2 - .012), (.03, .13, .022)) for s in (-1, 1)],
          "rust", .003)
    tube("Klima_trubka", c, [(ax + .29, face - .03, az + .15), (ax + .36, face - .025, az + .22),
                             (ax + .37, face - .02, az + .6), (ax + .37, face - .02, H)], .014, "dark")

    # Garnýž a závěsy (origin na vnějším okraji -> roztažení = scale X)
    zr = 2.24
    tube("Garnyz", c, [(x0 - .22, D - .095, zr), (x1 + .22, D - .095, zr)], .011, "oak", smooth=False)
    half = (x1 - x0) / 2 + .15
    for s, ox in ((1, x0 - .15), (-1, x1 + .15)):
        bm = bmesh.new()
        nx, nz, drop = 72, 10, 1.52
        g = []
        for i in range(nx + 1):
            u = i / nx
            row = []
            for j in range(nz + 1):
                v = j / nz
                fold = .022 * math.sin(u * 9 * 2 * math.pi + .7 * math.sin(v * 3)) * (.75 + .35 * v)
                row.append(bm.verts.new((s * u * (half + .012), fold, -v * drop)))
            g.append(row)
        for a, b in zip(g, g[1:]):
            for j in range(nz):
                bm.faces.new((a[j], b[j], b[j + 1], a[j + 1]))
        cur = mesh_object(f"Zaves_{'L' if s > 0 else 'P'}", bm, c, "curtain", (ox, D - .095, zr - .005))
        key(cur, "scale", 1, 1.0, 0)
        key(cur, "scale", F_CURTAIN, 1.0, 0)
        key(cur, "scale", F_CURTAIN + 24, .20, 0)
        key(cur, "scale", F_CURTAIN + 32, .24, 0)

    em = emission_socket(MAT["curtain"])        # falešné slunce v látce
    for f, v in ((1, .80), (F_CURTAIN, .95), (F_CURTAIN + 26, .04)):
        em.default_value = v
        em.keyframe_insert("default_value", frame=f)
    MAT["curtain"].node_tree.animation_data.action.name = PREFIX + "Zaves_svit"


# ─────────────────────────────── VLAK ────────────────────────────────────
def build_train():
    c = "Train"
    x0, x1, z0, z1 = WIN2[0], WIN2[1], WIN2[2], WIN2[3]
    gx = W + .05
    ym, zm, fw = (x0 + x1) / 2, (z0 + z1) / 2, .04
    w2 = "Window_BrickWall"
    boxes("Okenko_ram", w2, [((gx, ym, z0 + fw / 2), (.06, x1 - x0, fw)), ((gx, ym, z1 - fw / 2), (.06, x1 - x0, fw)),
                             ((gx, x0 + fw / 2, zm), (.06, fw, z1 - z0 - 2 * fw)), ((gx, x1 - fw / 2, zm), (.06, fw, z1 - z0 - 2 * fw))],
          "trim", .005)
    box("Okenko_sklo", w2, (gx, ym, zm), (.004, x1 - x0 - .05, z1 - z0 - .05), "glass", 0)
    box("Okenko_parapet", w2, (W - .012, ym, z0 - .01), (.06, x1 - x0 + .08, .022), "trim", .005)

    # Kulisa: soumrak a siluety domů
    scenery = [box("Obloha", c, (12, 1.3, 4), (.05, 40, 14), "dusk", 0),
               box("Nasep", c, (4.9, 1.3, .30), (3.0, 40, .30), "city", 0),
               boxes("Kolejnice", c, [((4.2, 1.3, .48), (.06, 40, .08)), ((5.6, 1.3, .48), (.06, 40, .08))], "steel", 0)]
    bm = bmesh.new()
    y = -16.0
    while y < 18:
        bw, bh = rng.uniform(1.0, 2.2), rng.uniform(1.2, 2.5)
        bm_box(bm, (11, y, bh / 2), (1, bw, bh))
        y += bw + rng.uniform(0, .3)
    scenery.append(mesh_object("Domy", bm, c, "city"))

    # Souprava: bok 1.5 m za oknem, jede v -Y
    near = W + 1.5
    wid, n, ln, gap = 2.2, 4, 7.0, .18
    root = empty("Vlak", c)
    parts = []
    for i in range(n):
        cy = i * (ln + gap) + ln / 2
        cx = near + wid / 2
        parts.append(box(f"Vagon_{i}", c, (cx, cy, 1.80), (wid, ln, 2.30), "train_white", .14, parent=root, segments=4))
        parts.append(box(f"Vagon_pruh_{i}", c, (cx, cy, 1.10), (wid + .02, ln - .25, .68), "train_red", .01, parent=root))
        parts.append(box(f"Vagon_linka_{i}", c, (cx, cy, 2.29), (wid + .02, ln - .25, .22), "train_red", .01, parent=root))
        k = 5
        pitch = (ln - .5) / k
        parts.append(boxes(f"Vagon_okna_{i}", c, [((near - .008, cy - ln / 2 + .25 + (j + .5) * pitch, 1.80),
                                                   (.02, pitch - .32, .58)) for j in range(k)],
                           "train_win", .02, parent=root))
        parts.append(boxes(f"Vagon_podvozek_{i}", c, [((cx, cy + s * 2.3, .60), (1.7, 1.5, .26)) for s in (-1, 1)],
                           "dark", .03, parent=root))
    parts.append(boxes("Vlak_svetla", c, [((near + .45, -.01, .95), (.28, .04, .16)),
                                          ((near + wid - .45, -.01, .95), (.28, .04, .16)),
                                          ((near + wid / 2, -.01, 1.95), (1.6, .03, .7))], "train_win", .02, parent=root))
    total = n * (ln + gap)
    f0, f1 = F_TRAIN
    key(root, "location", f0 - 4, 3.6, 1)       # čelo těsně před záběrem okna
    key(root, "location", f1 + 4, -total - .6, 1)
    set_interp(root, 'LINEAR')
    key_hidden(parts, ((1, True), (f0 - 4, False), (f1 + 5, True)))
    key_hidden(scenery, ((1, False), (F_OPEN, True)))

    # Problikávání lamp dovnitř
    fl = light("Vlak_blikani", c, 'AREA', (W + .35, ym, zm + .10), (-1, 0, -.22), 0, (1.0, .78, .48), .7, .6)
    key(fl.data, "energy", 1, 0.0)
    key(fl.data, "energy", f0, 0.0)
    f, on = f0 + 2, True
    while f < f1 - 1:
        key(fl.data, "energy", f, rng.uniform(130, 190) if on else rng.uniform(4, 14))
        on = not on
        f += 2 if on else 3
    key(fl.data, "energy", f1 + 2, 0.0)
    set_interp(fl.data, 'LINEAR')


# ─────────────────────────── POSTEL + ZÁCHOD ─────────────────────────────
def build_bed_toilet():
    c = "Bed_Toilet"
    by0, by1, bw = .44, 2.28, .80               # postel podél Y, šířka 0.8 m
    hx, hz = W - .215, .430                     # osa pantu; spodek postele 1 cm nad prkénkem
    ln, ym = by1 - by0, (by0 + by1) / 2

    boxes("Postel_skrin", c, [((W - .108, by0 - .022, .65), (.214, .03, 1.30)),
                              ((W - .108, by1 + .022, .65), (.214, .03, 1.30)),
                              ((W - .108, ym, .21), (.214, ln + .012, .42))], "trim", .004)

    hinge = empty("Postel_pant", c, (hx, ym, hz))
    box("Postel_ram", c, (-bw / 2, 0, .025), (bw, ln, .05), "oak", .006, parent=hinge)
    box("Postel_matrace", c, (-bw / 2, 0, .095), (bw - .05, ln - .05, .09), "mattress", .03, parent=hinge, segments=4)
    box("Postel_perina", c, (-bw / 2 - .035, -.22, .125), (bw + .03, ln - .50, .075), "duvet", .032, parent=hinge, segments=4)
    box("Postel_polstar", c, (-bw / 2 - .07, ln / 2 - .24, .150), (bw - .08, .40, .075), "pillow", .026, parent=hinge, segments=5)
    boxes("Postel_popruhy", c, [((-bw / 2, s * .55, .10), (bw - .01, .035, .155)) for s in (-1, 1)], "dark", .006, parent=hinge)
    tube("Postel_madlo", c, [(-bw + .06, -.10, 0), (-bw + .06, -.10, -.022), (-bw + .06, .10, -.022), (-bw + .06, .10, 0)],
         .006, "chrome", parent=hinge, smooth=False)

    up = math.pi / 2
    f = F_BED
    for fr, a in ((1, up), (f, up), (f + 7, up - .10), (f + 11, up - .07), (f + 27, 0.0),
                  (f + 32, .10), (f + 37, 0.0), (f + 40, .03), (f + 43, 0.0)):
        key(hinge, "rotation_euler", fr, a, 1)
    for fc in iter_fcurves(hinge):              # pád zrychluje, odskoky jsou paraboly
        for kp in fc.keyframe_points:
            if kp.co[0] in (f + 11, f + 32, f + 40):
                kp.interpolation, kp.easing = 'QUAD', 'EASE_IN'
            elif kp.co[0] in (f + 27, f + 37):
                kp.interpolation, kp.easing = 'QUAD', 'EASE_OUT'

    # Záchod u přední stěny, mísa pod nohama postele
    tx = hx - bw / 2
    lathe("Zachod_misa", c, [(0, 0), (.105, 0), (.110, .02), (.085, .12), (.095, .20), (.150, .31), (.180, .375),
                             (.182, .395), (.172, .400), (.128, .395), (.110, .33), (.06, .24), (0, .22)],
          "ceramic", (tx, .46, 0), scale=(1, 1.35), seg=56)
    box("Zachod_krk", c, (tx, .20, .20), (.20, .20, .39), "ceramic", .03, segments=4)
    cylinder("Zachod_voda", c, .085, .004, "bowlwater", (tx, .46, .30), bevel=0)
    lathe("Zachod_prkenko", c, [(.120, .402), (.118, .414), (.130, .420), (.172, .420), (.186, .412), (.186, .402), (.120, .402)],
          "trim", (tx, .46, 0), scale=(1, 1.33), seg=56)
    box("Zachod_nadrz", c, (tx, .095, .61), (.38, .17, .42), "ceramic", .025, segments=4)
    box("Zachod_viko_nadrze", c, (tx, .095, .835), (.40, .19, .035), "ceramic", .010, segments=3)
    cylinder("Zachod_splachovadlo", c, .024, .012, "chrome", (tx, .095, .857))
    lathe("Zachod_poklop", c, [(0, -.009), (.178, -.009), (.184, 0), (.178, .009), (0, .009)], "trim",
          (tx, .215, .655), (math.radians(82), 0, 0), scale=(1, 1.25), seg=56)
    cylinder("Papir_role", c, .052, .10, "pillow", (W - .07, .16, .74), (math.pi / 2, 0, 0), bevel=.004)
    tube("Papir_drzak", c, [(W, .225, .80), (W - .07, .225, .80), (W - .07, .225, .74), (W - .07, .09, .74)],
         .005, "chrome", smooth=False)


# ─────────────────────────────── SVĚTLA ──────────────────────────────────
def light(name, col, kind, loc, direction, energy, color, size=.5, size_y=None):
    data = bpy.data.lights.new(PREFIX + name, kind)
    data.energy = energy
    data.color = color
    if kind == 'AREA':
        data.shape = 'RECTANGLE'
        data.size = size
        data.size_y = size_y or size
    elif hasattr(data, "shadow_soft_size"):
        data.shadow_soft_size = size
    rot = Vector(direction).to_track_quat('-Z', 'Y').to_euler()
    return add_object(name, data, col, loc, rot)


def build_lighting():
    c = "Lighting"
    warm, sun = (1.0, .86, .68), (1.0, .70, .38)
    xm = (WIN[0] + WIN[1]) / 2

    # „Slunce“ z okna; po roztažení závěsů zhasne na smutné minimum
    s = light("Falesne_slunce", c, 'AREA', (xm, D - .16, 1.60), (0, -1, 0), 60, sun, .95, 1.1)      # rovnoběžně se závěsem, nesvítí na něj
    for f, e in ((1, 60), (F_CURTAIN, 66), (F_CURTAIN + 26, 5)):
        key(s.data, "energy", f, float(e))
    p = light("Slunecni_skvrna", c, 'SPOT', (xm, D - .22, 2.15), (.22, -1, -1.15), 130, sun, .04)
    p.data.spot_size, p.data.spot_blend = math.radians(52), .25   # kužel mine závěs
    for f, e in ((1, 130), (F_CURTAIN, 130), (F_CURTAIN + 26, 0)):
        key(p.data, "energy", f, float(e))
    # Denní světlo ve světlíku mezi domem a cihlami
    light("Svetlik", c, 'AREA', (xm, D + .17, 2.42), (0, .12, -1), 16, (.80, .88, 1.0), 1.5, .08)
    light("Svetlik_vypln", c, 'AREA', (xm, D - .30, 1.9), (0, 1, -.25), 0, (.9, .93, 1.0), .5, .3)
    fill = bpy.data.objects[PREFIX + "Svetlik_vypln"].data
    for f, e in ((1, 0), (F_CURTAIN, 0), (F_CURTAIN + 26, 3), (480, 3), (510, 0)):
        key(fill, "energy", f, float(e))

    light("Strop_vypln", c, 'AREA', (W / 2, D / 2, H - .03), (0, 0, -1), 20, warm, 1.7, 2.3)
    light("Predni_vypln", c, 'AREA', (W / 2, .05, 1.7), (0, 1, -.05), 16, (1.0, .92, .82), 1.5, 1.2)
    light("Lustr_svetlo", c, 'POINT', (1.08, 1.45, 2.10), (0, 0, -1), 6, sun, .05)

    # Studiové světlo pro závěrečné diorama
    k = light("Diorama_klic", c, 'AREA', (-2.2, -3.4, 5.2), (3.2, 4.6, -4.4), 0, (1.0, .93, .84), 2.5)
    for f, e in ((1, 0), (F_OPEN, 0), (756, 0), (800, 330)):
        key(k.data, "energy", f, float(e))

    # World: kamera vidí pastelové pozadí, scéna dostane jen slabé ambientní světlo
    world = bpy.data.worlds.new(PREFIX + "World")
    nt = node_tree_of(world)
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputWorld')
    mix = nt.nodes.new('ShaderNodeMixShader')
    path = nt.nodes.new('ShaderNodeLightPath')
    amb, cam = (nt.nodes.new('ShaderNodeBackground') for _ in range(2))
    amb.inputs[0].default_value, amb.inputs[1].default_value = (1.0, .90, .78, 1), .42
    cam.inputs[0].default_value, cam.inputs[1].default_value = (.46, .68, .66, 1), .95
    nt.links.new(path.outputs['Is Camera Ray'], mix.inputs[0])
    nt.links.new(amb.outputs[0], mix.inputs[1])
    nt.links.new(cam.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    scene.world = world


# ─────────────────────────── KAMERA + CENOVKA ────────────────────────────
#  snímek, pozice, kam se dívá, ohnisko [mm]
CAMERA_KEYS = (
    # 1) ultraširoký „vzdušný“ nájezd k rostlině a oknu
    (1,   (0.80, 0.30, 1.34), (1.66, 2.70, 1.24), 15),
    (150, (0.98, 0.74, 1.32), (1.62, 2.70, 1.22), 15),
    # 2) 35 mm: kuchyň se sprchou, pak sklopení k roštu
    (192, (1.60, 2.22, 1.62), (0.20, 1.44, 1.60), 35),
    (262, (1.62, 2.26, 1.66), (0.20, 1.46, 1.60), 35),
    (302, (1.62, 2.30, 1.66), (0.24, 1.68, 0.72), 35),
    (330, (1.62, 2.30, 1.66), (0.24, 1.70, 0.70), 35),
    # 3) okno a „výhled“
    (368, (1.00, 0.42, 1.52), (0.96, 2.70, 1.50), 35),
    (480, (0.97, 1.00, 1.52), (0.96, 2.70, 1.50), 35),
    # 4) postel a okénko na trať
    (514, (0.28, 1.76, 1.64), (2.10, 1.34, 1.54), 35),
    (645, (0.36, 1.73, 1.62), (2.10, 1.34, 1.56), 35),
    # 5) couvnutí skrz (skrytou) přední stěnu, sklopení postele
    (658, (0.66, 0.55, 1.72), (1.62, 1.50, 0.85), 35),
    (674, (0.16, -1.05, 1.90), (1.42, 1.08, 0.58), 35),
    (750, (0.13, -1.15, 1.95), (1.42, 1.06, 0.56), 35),
    # 6) diorama
    (802, (0.10, -5.00, 4.50), (1.05, 1.20, 2.05), 35),
    (840, (0.05, -5.35, 4.75), (1.05, 1.20, 2.10), 35),
)


def build_camera_text():
    c = "Camera_Text"
    rig = empty("Kamera_rig", c)
    data = bpy.data.cameras.new(PREFIX + "Kamera")
    data.sensor_width = 36
    data.clip_start, data.clip_end = .02, 100
    cam = add_object("Kamera", data, c, parent=rig)     # dítě rigu: nese jen otřesy
    scene.camera = cam

    yaw_prev = None
    for f, pos, look, lens in CAMERA_KEYS:
        d = Vector(look) - Vector(pos)
        pitch = math.atan2(d.z, math.hypot(d.x, d.y)) + math.pi / 2
        yaw = math.atan2(-d.x, d.y)
        if yaw_prev is not None:                        # vždy kratší cestou, bez přetočení
            yaw = yaw_prev + (yaw - yaw_prev + math.pi) % (2 * math.pi) - math.pi
        yaw_prev = yaw
        key(rig, "location", f, pos)
        key(rig, "rotation_euler", f, (pitch, 0, yaw))
        key(data, "lens", f, float(lens))
    set_interp(rig, 'BEZIER')

    # Otřesy při průjezdu vlaku
    f0, f1 = F_TRAIN
    key(cam, "location", f0 - 1, (0, 0, 0))
    key(cam, "rotation_euler", f0 - 1, (0, 0, 0))
    for f in range(f0 + 1, f1 + 2, 2):
        t = (f - f0) / (f1 + 2 - f0)
        env = min(1, t * 6, (1 - t) * 4)
        key(cam, "location", f, [rng.uniform(-1, 1) * .006 * env for _ in range(3)])
        key(cam, "rotation_euler", f, [math.radians(rng.uniform(-1, 1) * .45 * env) for _ in range(3)])
    key(cam, "location", f1 + 4, (0, 0, 0))
    key(cam, "rotation_euler", f1 + 4, (0, 0, 0))

    # Cenovka visí před kamerou (zorné pole ve vzdálenosti 1.5 m je 0.87 × 1.54 m)
    tag = empty("Cenovka", c, (0, .44, -1.5), parent=rig)
    card = box("Cenovka_karta", c, (0, 0, -.012), (.74, .27, .016), "card", .007, parent=tag, segments=3)
    price = text("Cenovka_cena", c, TEXTS[LANGUAGE]["price"], .105, "price", (0, .038, 0), tag, .008, .67)
    sub = text("Cenovka_dodatek", c, TEXTS[LANGUAGE]["price_sub"], .050, "sub", (0, -.072, 0), tag, .003, .60)
    key_hidden([card, price, sub], ((1, True), (F_PRICE, False)))
    for f, s in ((F_PRICE, .01), (F_PRICE + 10, 1.10), (F_PRICE + 16, .97), (F_PRICE + 21, 1.0)):
        key(tag, "scale", f, (s, s, s))

    if SHOW_CAPTIONS:
        build_captions(c, rig)


def build_captions(c, rig):
    """Popisky visí jen 30 cm před kamerou, aby nikdy neprotnuly stěnu ani nábytek."""
    dist = .30
    for i, ((f0, f1, lens), body) in enumerate(zip(CAPTION_TIMES, TEXTS[LANGUAGE]["captions"]), 1):
        k = dist / 1.5 * 35 / lens                      # stejná velikost v obraze při každém ohnisku
        root = empty(f"Popisek_{i}", c, (0, .58 * k, -dist), parent=rig)
        objs = [box(f"Popisek_{i}_karta", c, (0, 0, -.008), (.70, .185, .010), "card", .004, parent=root, segments=3),
                box(f"Popisek_{i}_linka", c, (-.325, 0, -.002), (.012, .135, .006), "price", .002, parent=root),
                text(f"Popisek_{i}_text", c, body, .062, "sub", (.01, 0, 0), root, .002, .60)]
        for o in objs:
            try_set(o, "visible_shadow", False)         # nesmí stínit scénu
        key_hidden(objs, ((1, True), (f0, False), (f1 + 1, True)))
        for f, s in ((f0, .01), (f0 + 8, 1.06), (f0 + 13, 1.0), (f1 - 7, 1.0), (f1, .01)):
            key(root, "scale", f, (s * k, s * k, s * k))


def text(name, col, body, size, mat, loc, parent, extrude, max_width):
    cu = bpy.data.curves.new(PREFIX + name, 'FONT')
    cu.body = body
    cu.size = size
    cu.align_x, cu.align_y = 'CENTER', 'CENTER'
    cu.extrude = extrude
    # Blender 4.2 při vyšším rozlišení rozbije výplň písmene „ě“
    cu.resolution_u = 12 if bpy.app.version >= (5, 0, 0) else 3
    cu.materials.append(MAT[mat])
    obj = add_object(name, cu, col, loc, parent=parent)
    bpy.context.view_layer.update()
    if obj.dimensions.x > max_width:                    # nikdy nepřeteče kartu
        cu.size *= max_width / obj.dimensions.x
    return obj


# ─────────────────────────────── RENDER ──────────────────────────────────
def try_set(owner, attr, value):
    """Nastaví vlastnost, pokud v této verzi existuje a hodnotu přijme."""
    if not hasattr(owner, attr):
        return False
    try:
        setattr(owner, attr, value)
        return True
    except (TypeError, ValueError, AttributeError):
        return False


def setup_render():
    r = scene.render
    ids = [e.identifier for e in r.bl_rna.properties['engine'].enum_items]
    eevee = [i for i in ids if 'EEVEE' in i] + ['BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE']
    if not any(try_set(r, "engine", i) for i in eevee):
        print("[garsonka] EEVEE nenalezeno, zůstává", r.engine)

    r.resolution_x, r.resolution_y, r.resolution_percentage = RES_X, RES_Y, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.fps, r.fps_base = FPS, 1.0
    r.film_transparent = False
    r.use_border = False
    try_set(r, "use_motion_blur", USE_MOTION_BLUR)
    try_set(r, "motion_blur_shutter", .5)
    scene.frame_start, scene.frame_end, scene.frame_step = F_START, F_END, 1

    ee = scene.eevee
    try_set(ee, "taa_render_samples", SAMPLES)
    try_set(ee, "taa_samples", 16)
    try_set(ee, "use_shadows", True)
    try_set(ee, "use_raytracing", USE_RAYTRACING)

    if not try_set(scene.view_settings, "view_transform", 'AgX'):
        try_set(scene.view_settings, "view_transform", 'Filmic')
    try_set(scene.view_settings, "look", 'AgX - Medium High Contrast')
    scene.view_settings.exposure = 0.25
    scene.view_settings.gamma = 1.0

    r.filepath = OUTPUT
    im = r.image_settings
    try_set(im, "media_type", 'VIDEO')                  # 5.0+: nutné před FFMPEG
    if try_set(im, "file_format", 'FFMPEG'):
        ff = r.ffmpeg
        try_set(ff, "format", 'MPEG4')
        try_set(ff, "codec", 'H264')
        try_set(ff, "constant_rate_factor", 'HIGH')
        try_set(ff, "ffmpeg_preset", 'GOOD')
        try_set(ff, "audio_codec", 'NONE')
    else:                                               # build bez FFmpeg -> sekvence PNG
        try_set(im, "media_type", 'IMAGE')
        im.file_format = 'PNG'
        r.filepath = f"//utulna_garsonka_{LANGUAGE}_####"

    for f, n in ((1, "1_Svetly_prostor"), (151, "2_Kuchyne_wellness"), (331, "3_Vyhled"),
                 (481, "4_Dopravni_dostupnost"), (646, "5_Nocni_zona"), (751, "6_Cenovka")):
        scene.timeline_markers.new(PREFIX + n, frame=f)


def add_sound():
    """Najde zvuk vedle .blend (nebo vedle skriptu) a vloží ho do střihu i exportu."""
    dirs = [os.path.dirname(bpy.data.filepath)] if bpy.data.filepath else []
    try:
        dirs.append(os.path.dirname(os.path.abspath(bpy.path.abspath(__file__))))
    except NameError:
        pass
    for t in bpy.data.texts:
        if t.filepath:
            dirs.append(os.path.dirname(bpy.path.abspath(t.filepath)))
    path = next((p for p in (os.path.join(d, SOUND) for d in dirs) if os.path.isfile(p)), None)

    se = scene.sequence_editor or scene.sequence_editor_create()
    strips = getattr(se, "strips", None)                # 4.4+; dříve sequences
    if strips is None:
        strips = se.sequences
    for s in [s for s in strips if s.name.startswith(PREFIX)]:
        strips.remove(s)
    if path is None:
        print(f"[garsonka] {SOUND} nenalezen vedle .blend – video bude bez zvuku")
        return
    try:
        strips.new_sound(PREFIX + "Zvuk", path, 1, F_START)
    except RuntimeError as err:                         # build bez Audaspace
        print("[garsonka] Zvuk nelze vložit:", err)
        return
    scene.frame_end = F_END_SOUND
    try_set(scene, "sync_mode", 'AUDIO_SYNC')
    ff = scene.render.ffmpeg
    try_set(ff, "audio_codec", 'AAC')
    try_set(ff, "audio_bitrate", 192)
    print("[garsonka] Zvuk:", path)


# ─────────────────────────────── MAIN ────────────────────────────────────
def main():
    clean_scene()
    for name in COLLECTIONS:
        col = bpy.data.collections.new(name)
        scene.collection.children.link(col)
        COL[name] = col
    build_materials()
    hide_at_end = build_room()
    build_kitchen()
    build_window()
    build_train()
    build_bed_toilet()
    build_lighting()
    build_camera_text()
    key_hidden(hide_at_end, ((1, False), (F_OPEN, True)))
    setup_render()
    add_sound()
    scene.frame_set(F_START)
    print(f"[garsonka] Hotovo: {len(scene.objects)} objektů, {scene.render.engine}, "
          f"{scene.view_settings.view_transform}, Blender {bpy.app.version_string}")


main()
