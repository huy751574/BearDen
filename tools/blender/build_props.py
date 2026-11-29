"""Model the props in Blender and export them as GLB (public/props/).

    blender -b -P tools/blender/build_props.py -- [--preview DIR] [name ...]

Every prop is built from code (bevelled planks, soft cushions, curved iron,
bark and tree rings), so it is reproducible and easy to tweak. Conventions
match the game's props: metres, standing on the ground (z = 0), centred,
front facing Blender -Y (the game's +Z after export). Seats are empties named
Seat_<n> on the seat surface, where the character's bottom goes; the game
lets the player click the prop and sit there (src/scenery/props/models.ts).
Materials are plain colours named by role; the game recolours "Fabric" and
"FabricSoft" per scene (sofa colours, chair cushions).

Seats: bench, log, sofa, chair, rocking_chair, haybale. Scenery: mammoth_bones,
stone_lantern, street_lamp, torch, campfire, tent, well, signpost, table,
crate, barrel, tombstone (all when no name is given). Flames and lights stay
in the game's code; lantern windows and embers use a "Glow" / "Ember"
material that the game makes glow; "Canvas", "Cloth" and "Iron" are tinted.
--preview DIR also renders a three-quarter view of each prop to DIR. Then
run `python tools/compress_models.py` to meshopt-compress public/props.
"""
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
PREVIEW = None
if "--preview" in args:
    i = args.index("--preview")
    PREVIEW = Path(args[i + 1])
    del args[i:i + 2]
ONLY = set(args)
OUT = Path(__file__).resolve().parents[2] / "public" / "props"


# ---------------------------------------------------------------- helpers

def srgb(hex_color: str):
    h = hex_color.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c) + (1.0,)


def material(name, color, rough=0.85, metal=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = srgb(color)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    m.diffuse_color = srgb(color)  # viewport / preview colour
    return m


def link(ob):
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mesh_object(name, bm, mats):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    return link(bpy.data.objects.new(name, me))


def select_only(ob):
    for o in bpy.context.scene.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob


def finish(ob, bevel=0.0, segments=2, smooth=35, subsurf=0):
    """Bevel the edges, optionally subdivide, and shade smooth with sharp creases."""
    select_only(ob)
    if bevel:
        mod = ob.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = segments
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(30)
        bpy.ops.object.modifier_apply(modifier=mod.name)
    if subsurf:
        mod = ob.modifiers.new("Subsurf", "SUBSURF")
        mod.levels = mod.render_levels = subsurf
        bpy.ops.object.modifier_apply(modifier=mod.name)
    ob.data.shade_smooth()
    ob.data.set_sharp_from_angle(angle=math.radians(smooth))
    return ob


def box(name, size, loc, mat, bevel=0.01, segments=2, rot=(0, 0, 0), smooth=35):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    ob = mesh_object(name, bm, [mat])
    ob.location, ob.rotation_euler = loc, rot
    return finish(ob, bevel, segments, smooth)


def cyl(name, r1, r2, depth, loc, mat, segs=12, rot=(0, 0, 0), bevel=0.0, smooth=40):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r1, radius2=r2, depth=depth)
    ob = mesh_object(name, bm, [mat])
    ob.location, ob.rotation_euler = loc, rot
    return finish(ob, bevel, 2, smooth)


def blob(name, size, loc, mat, rot=(0, 0, 0), subdiv=2):
    """A soft rounded lump (moss, cushions' piping): a squashed icosphere."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    ob = mesh_object(name, bm, [mat])
    ob.location, ob.rotation_euler = loc, rot
    return finish(ob, smooth=70)


def tube(name, points, radius, mat, res=5):
    """A round bar along a smooth curve through `points` (iron frames, rockers)."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 2
    cu.resolution_u = res
    cu.use_fill_caps = True
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(points) - 1)
    for bp, p in zip(sp.bezier_points, points):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    ob = link(bpy.data.objects.new(name, cu))
    cu.materials.append(mat)
    select_only(ob)
    bpy.ops.object.convert(target="MESH")
    ob = bpy.context.view_layer.objects.active
    ob.data.shade_smooth()
    ob.data.set_sharp_from_angle(angle=math.radians(60))
    return ob


def seat(i, x, y, z):
    """Where the character sits: on the seat surface, facing the front (-Y)."""
    e = link(bpy.data.objects.new(f"Seat_{i}", None))
    e.empty_display_size = 0.12
    e.location = (x, y, z)
    return e


def join_meshes(name):
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    for o in bpy.context.scene.objects:
        o.select_set(o in meshes)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = name
    return ob


def export(name):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.glb"
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", export_apply=True, export_yup=True,
        export_materials="EXPORT", export_cameras=False, export_lights=False, export_animations=False,
    )
    tris = sum(len(p.vertices) - 2 for o in bpy.context.scene.objects if o.type == "MESH" for p in o.data.polygons)
    seats = [o.name for o in bpy.context.scene.objects if o.type == "EMPTY"]
    print(f"wrote {path.name}: {path.stat().st_size / 1024:.0f} KB, {tris} triangles, seats {seats}")


def preview(name):
    """Workbench render, three-quarter front view, with outlines and cavity."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light, sh.color_type = "STUDIO", "MATERIAL"
    sh.show_cavity = True
    sh.show_object_outline = True
    scene.render.resolution_x = scene.render.resolution_y = 520
    scene.world = bpy.data.worlds.new("w")
    scene.world.color = (0.82, 0.85, 0.88)
    pts = [o.matrix_world @ Vector(c) for o in scene.objects if o.type == "MESH" for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center, size = (lo + hi) / 2, (hi - lo).length
    cam = link(bpy.data.objects.new("cam", bpy.data.cameras.new("cam")))
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = size * 1.05
    cam.location = center + Vector((size * 0.9, -size * 1.6, size * 0.8))
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    PREVIEW.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(PREVIEW / f"{name}.png")
    bpy.ops.render.render(write_still=True)


# ---------------------------------------------------------------- props

def bench():
    """Park bench: wooden slats on curved cast-iron frames with scrolled armrests."""
    wood = [material("Wood", "#b07a4a"), material("WoodLight", "#c79a62")]
    iron = material("Iron", "#33363e", rough=0.45, metal=0.5)
    L, H = 1.5, 0.44
    for i, y in enumerate((-0.17, -0.057, 0.057, 0.17)):
        box(f"slat{i}", (L, 0.098, 0.036), (0, y, H - 0.018), wood[i % 2], bevel=0.012)
        for s in (-1, 1):  # bolt heads where the slats meet the frames
            cyl(f"bolt{i}{s}", 0.011, 0.011, 0.008, (0.64 * s, y, H + 0.002), iron, segs=8)

    def post_y(z):  # rear post: up from the leg, leaning back
        return 0.19 + (z - 0.4) / 0.22 * 0.05 if z < 0.62 else 0.24 + (z - 0.62) / 0.28 * 0.07

    tilt = math.radians(14)
    for i, z in enumerate((0.58, 0.70, 0.82)):
        box(f"back{i}", (L, 0.03, 0.095), (0, post_y(z) - 0.035, z), wood[(i + 1) % 2], bevel=0.012, rot=(-tilt, 0, 0))
    for s in (-1, 1):
        x = 0.64 * s
        tube(f"legF{s}", [(x, -0.21, 0.0), (x, -0.23, 0.2), (x, -0.19, H - 0.04)], 0.022, iron)
        tube(f"legB{s}", [(x, 0.23, 0.0), (x, 0.19, H - 0.04), (x, post_y(0.62), 0.62), (x, post_y(0.9), 0.9)], 0.022, iron)
        tube(f"rail{s}", [(x, -0.22, H - 0.05), (x, 0.0, H - 0.058), (x, 0.21, H - 0.05)], 0.018, iron)
        tube(f"armpost{s}", [(x, -0.19, H - 0.04), (x, -0.2, 0.62)], 0.018, iron)
        tube(f"arm{s}", [(x, post_y(0.66), 0.66), (x, 0.05, 0.645), (x, -0.2, 0.635), (x, -0.27, 0.6),
                         (x, -0.255, 0.55), (x, -0.215, 0.57)], 0.02, iron)
        for y in (-0.21, 0.23):
            cyl(f"foot{s}{y}", 0.034, 0.04, 0.03, (x, y, 0.015), iron, segs=10)
    for i, x in enumerate((-0.46, 0.0, 0.46)):
        seat(i, x, -0.05, H)


def log():
    """Fallen log seat: ridged bark, growth rings on the cut ends, moss and mushrooms."""
    random.seed("log")
    mats = [material("Bark", "#6e4a32"), material("BarkDark", "#4a3021"),
            material("LogWood", "#dcb37c"), material("LogRing", "#b8895a")]
    moss, cap, dots, stem = (material("Moss", "#6f9a3f"), material("Mushroom", "#d9473f"),
                             material("MushroomDots", "#fff4e6"), material("Stem", "#f3e6d0"))
    L, R, N, M = 1.6, 0.21, 20, 12
    bm = bmesh.new()
    ridge = [1 + 0.05 * math.sin(j * 2.7) + 0.035 * random.uniform(-1, 1) for j in range(N)]
    rings = []
    for i in range(M + 1):
        x = -L / 2 + L * i / M
        flare = 1 + 0.035 * math.sin(i * 1.3) + (0.05 if i in (0, M) else 0)
        ring = []
        for j in range(N):
            a = 2 * math.pi * j / N
            r = R * ridge[j] * flare * (1 + 0.015 * random.uniform(-1, 1))
            ring.append(bm.verts.new((x, r * math.cos(a), R + r * math.sin(a))))
        rings.append(ring)
    for i in range(M):
        for j in range(N):
            f = bm.faces.new((rings[i][j], rings[i][(j + 1) % N], rings[i + 1][(j + 1) % N], rings[i + 1][j]))
            f.material_index = 1 if j % 3 == 0 else 0  # darker grooves between bark plates
    # Cut ends: a bark rim, then light wood with two growth rings.
    for outer in (rings[0], rings[M]):
        x = outer[0].co.x
        prev = outer
        for fac, mi in ((0.86, 1), (0.62, 2), (0.56, 3), (0.32, 2), (0.27, 3)):
            cur = [bm.verts.new((x, v.co.y * fac, R + (v.co.z - R) * fac)) for v in outer]
            for j in range(N):
                bm.faces.new((prev[j], prev[(j + 1) % N], cur[(j + 1) % N], cur[j])).material_index = mi
            prev = cur
        c = bm.verts.new((x, 0, R))
        for j in range(N):
            bm.faces.new((prev[j], prev[(j + 1) % N], c)).material_index = 2
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("trunk", bm, mats), smooth=50)
    # A broken branch stub on the side.
    cyl("stub", 0.04, 0.055, 0.22, (0.25, -0.2, 0.28), mats[0], segs=8, rot=(math.radians(70), 0, math.radians(15)))
    # Moss on the top and side (kept clear of the two seats).
    blob("moss1", (0.2, 0.13, 0.035), (0.02, 0.05, 2 * R - 0.005), moss)
    blob("moss2", (0.12, 0.09, 0.03), (-0.72, -0.08, 2 * R - 0.03), moss, rot=(0.3, 0, 0))
    blob("moss3", (0.14, 0.03, 0.09), (0.6, 0.2, R + 0.05), moss)
    # A little mushroom family by one end.
    for i, (dx, dy, h, r) in enumerate(((0.86, -0.12, 0.13, 0.07), (0.92, -0.02, 0.09, 0.05), (0.84, 0.06, 0.07, 0.04))):
        cyl(f"mstem{i}", r * 0.35, r * 0.45, h, (dx, dy, h / 2), stem, segs=8)
        blob(f"mcap{i}", (r, r, r * 0.6), (dx, dy, h), cap)
        for k in range(3):
            a = k * 2.1 + i
            blob(f"mdot{i}{k}", (r * 0.18,) * 3, (dx + math.cos(a) * r * 0.55, dy + math.sin(a) * r * 0.55, h + r * 0.38), dots, subdiv=1)
    for i, x in enumerate((-0.4, 0.4)):
        seat(i, x, 0.0, 2 * R - 0.02)


def sofa():
    """Cosy sofa: soft cushions, rolled arms, wooden feet and a throw pillow."""
    fabric, soft = material("Fabric", "#6d8fb8", rough=0.95), material("FabricSoft", "#7f9fc6", rough=0.95)
    wood, accent = material("WoodDark", "#5a3a26"), material("Accent", "#f2d4a8", rough=0.95)
    W, D = 1.8, 0.86
    box("base", (W - 0.3, D - 0.08, 0.22), (0, 0.0, 0.21), fabric, bevel=0.04, segments=3, smooth=50)
    box("back", (W - 0.3, 0.2, 0.5), (0, 0.33, 0.55), fabric, bevel=0.06, segments=4, smooth=50)
    for s in (-1, 1):
        x = (W / 2 - 0.12) * s
        box(f"arm{s}", (0.22, D, 0.42), (x, 0.0, 0.31), fabric, bevel=0.05, segments=3, smooth=50)
        cyl(f"roll{s}", 0.12, 0.12, D, (x, 0.0, 0.54), soft, segs=18, rot=(math.radians(90), 0, 0), bevel=0.03, smooth=50)
        box(f"seat{s}", (0.72, 0.52, 0.16), (0.37 * s, -0.08, 0.40), soft, bevel=0.06, segments=4, smooth=50)
        box(f"cush{s}", (0.72, 0.17, 0.42), (0.37 * s, 0.18, 0.66), soft, bevel=0.07, segments=4,
            rot=(-math.radians(10), 0, 0), smooth=50)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cyl(f"foot{sx}{sy}", 0.035, 0.024, 0.1, (0.78 * sx, 0.33 * sy, 0.05), wood, segs=10)
    box("pillow", (0.32, 0.12, 0.32), (-0.6, 0.04, 0.6), accent, bevel=0.06, segments=4, rot=(-0.25, 0, 0.35), smooth=50)
    for i, x in enumerate((-0.37, 0.37)):
        seat(i, x, -0.14, 0.48)


def chair():
    """Wooden chair: tapered legs, spindle back, a cushion pad (the game recolours it)."""
    wood, dark = material("Wood", "#a8743f"), material("WoodDark", "#7a5232")
    fabric = material("Fabric", "#c0533f", rough=0.95)
    H, lean = 0.44, -math.radians(8)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cyl(f"leg{sx}{sy}", 0.022, 0.03, H, (0.19 * sx, 0.18 * sy, H / 2), wood, segs=10)
        cyl(f"stretch{sx}", 0.012, 0.012, 0.36, (0.19 * sx, 0, 0.14), dark, segs=8, rot=(math.radians(90), 0, 0))
    box("seatboard", (0.48, 0.46, 0.05), (0, 0, H), wood, bevel=0.015)
    for sx in (-1, 1):
        cyl(f"post{sx}", 0.022, 0.025, 0.5, (0.19 * sx, 0.21, H + 0.25), wood, segs=10, rot=(lean, 0, 0))
    box("toprail", (0.46, 0.04, 0.09), (0, 0.245, 0.88), wood, bevel=0.015, rot=(lean, 0, 0))
    for i, x in enumerate((-0.09, 0.0, 0.09)):
        cyl(f"spindle{i}", 0.012, 0.012, 0.36, (x, 0.225, 0.68), dark, segs=8, rot=(lean, 0, 0))
    box("cushion", (0.42, 0.4, 0.05), (0, -0.01, H + 0.045), fabric, bevel=0.022, segments=3, smooth=50)
    seat(0, 0.0, -0.06, H + 0.07)


def rocking_chair():
    """Rocking chair: curved rockers, tall spindle back, armrests, a cushion."""
    wood, dark = material("Wood", "#b98a5e"), material("WoodDark", "#7a5232")
    fabric = material("Fabric", "#e8b4a0", rough=0.95)
    H = 0.42
    for s in (-1, 1):
        x = 0.23 * s
        tube(f"rocker{s}", [(x, y, 0.025 + 0.32 * y * y) for y in (-0.5, -0.3, 0.0, 0.3, 0.5)], 0.024, dark)
        cyl(f"legF{s}", 0.022, 0.026, 0.6, (x, -0.2, 0.3), wood, segs=10)  # front leg up to the armrest
        cyl(f"legB{s}", 0.022, 0.026, 1.06, (x, 0.24, 0.53), wood, segs=10, rot=(-math.radians(9), 0, 0))
        tube(f"arm{s}", [(x * 1.08, 0.24, 0.62), (x * 1.12, 0.0, 0.63), (x * 1.08, -0.24, 0.6)], 0.022, wood)
    box("seatboard", (0.5, 0.48, 0.05), (0, 0.0, H), wood, bevel=0.015)
    box("toprail", (0.5, 0.045, 0.1), (0, 0.32, 1.02), wood, bevel=0.018, rot=(-math.radians(9), 0, 0))
    for i, x in enumerate((-0.14, -0.07, 0.0, 0.07, 0.14)):
        cyl(f"spindle{i}", 0.011, 0.011, 0.56, (x, 0.28, 0.74), dark, segs=8, rot=(-math.radians(9), 0, 0))
    box("cushion", (0.44, 0.42, 0.06), (0, -0.01, H + 0.05), fabric, bevel=0.025, segments=3, smooth=50)
    box("backpad", (0.34, 0.05, 0.34), (0, 0.24, 0.68), fabric, bevel=0.024, segments=3, rot=(-math.radians(9), 0, 0), smooth=50)
    seat(0, 0.0, -0.07, H + 0.08)


def haybale():
    """A small rectangular hay bale: tufty straw, two twine bands, loose strands."""
    random.seed("hay")
    hay, pale, twine = material("Hay", "#e0c06a"), material("HayPale", "#f0d98e"), material("Twine", "#7a5a32")
    W, D, H = 0.95, 0.5, 0.46
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(W, D, H), verts=bm.verts)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=5, use_grid_fill=True)
    for v in bm.verts:  # rough, strawy surface
        n = Vector((v.co.x / W, v.co.y / D, v.co.z / H))
        v.co += n.normalized() * random.uniform(-0.012, 0.014)
    bmesh.ops.translate(bm, vec=(0, 0, H / 2), verts=bm.verts)
    ob = mesh_object("bale", bm, [hay])
    finish(ob, bevel=0.03, segments=1, smooth=25)
    for s in (-1, 1):
        box(f"twine{s}", (0.035, D + 0.02, H + 0.02), (0.22 * s, 0, H / 2), twine, bevel=0.008)
    for i in range(14):  # loose strands poking out
        side = random.choice((-1, 1))
        loc = (side * (W / 2 + 0.02), random.uniform(-0.2, 0.2), random.uniform(0.08, H - 0.05))
        cyl(f"straw{i}", 0.006, 0.002, random.uniform(0.08, 0.15), loc, pale, segs=4,
            rot=(random.uniform(-0.6, 0.6), side * math.radians(90) + random.uniform(-0.4, 0.4), 0))
    for i, x in enumerate((-0.22, 0.22)):
        seat(i, x, 0.0, H + 0.01)



# ---------------------------------------------------------------- more shapes

def tube2(name, points, radii, mat, closed=False, res=5):
    """Like tube, but tapering: one radius factor per point (ribs, tusks), or a closed loop (hoops)."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 1.0
    cu.bevel_resolution = 2
    cu.resolution_u = res
    cu.use_fill_caps = not closed
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(points) - 1)
    sp.use_cyclic_u = closed
    for bp, p, r in zip(sp.bezier_points, points, radii):
        bp.co = p
        bp.radius = r
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    ob = link(bpy.data.objects.new(name, cu))
    cu.materials.append(mat)
    select_only(ob)
    bpy.ops.object.convert(target="MESH")
    ob = bpy.context.view_layer.objects.active
    ob.data.shade_smooth()
    ob.data.set_sharp_from_angle(angle=math.radians(60))
    return ob


def ring(name, radius, z, thickness, mat, segs=24):
    pts = [(math.cos(2 * math.pi * i / segs) * radius, math.sin(2 * math.pi * i / segs) * radius, z) for i in range(segs)]
    return tube2(name, pts, [thickness] * segs, mat, closed=True, res=2)


def lathe(name, profile, mats, segs=16, stripes=False):
    """Turn a (radius, z) profile around Z; `stripes` alternates the two materials per column (barrel staves)."""
    bm = bmesh.new()
    rows = []
    for r, z in profile:
        rows.append([bm.verts.new((math.cos(2 * math.pi * j / segs) * r, math.sin(2 * math.pi * j / segs) * r, z)) for j in range(segs)])
    for i in range(len(rows) - 1):
        for j in range(segs):
            f = bm.faces.new((rows[i][j], rows[i][(j + 1) % segs], rows[i + 1][(j + 1) % segs], rows[i + 1][j]))
            f.material_index = (j % 2) if stripes else 0
    for row in (rows[0], rows[-1]):
        bm.faces.new(row).material_index = 0
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return finish(mesh_object(name, bm, mats), smooth=40)


def prism(name, outline, depth, loc, mat, rot=(0, 0, 0), bevel=0.01):
    """A flat board cut to a 2D outline in the X-Z plane, `depth` thick along Y (arrow signs)."""
    bm = bmesh.new()
    front = [bm.verts.new((x, -depth / 2, z)) for x, z in outline]
    back = [bm.verts.new((x, depth / 2, z)) for x, z in outline]
    bm.faces.new(front)
    bm.faces.new(back[::-1])
    n = len(outline)
    for i in range(n):
        bm.faces.new((front[i], front[(i + 1) % n], back[(i + 1) % n], back[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = mesh_object(name, bm, [mat])
    ob.location, ob.rotation_euler = loc, rot
    return finish(ob, bevel, 2)


# ---------------------------------------------------------------- scenery props

def mammoth_bones():
    """A mammoth skeleton half dug out: vertebrae, ribs, skull with curled tusks, a dig site."""
    random.seed("bones")
    bone, shade, dark = material("Bone", "#efe6d2"), material("BoneShade", "#d9cdb1"), material("Socket", "#3a3028")
    dirt, wood, iron, rope = material("Dirt", "#a07a52"), material("Wood", "#8a5a3a"), material("Iron", "#8a8f98", 0.4, 0.6), material("Rope", "#c8a874")
    spine = [(-2.0, 0.35), (-1.6, 0.62), (-1.2, 0.86), (-0.8, 1.02), (-0.4, 1.1), (0.0, 1.12), (0.4, 1.1), (0.8, 1.06), (1.2, 1.0), (1.55, 0.92)]
    for i, (x, z) in enumerate(spine):
        s = 0.07 + 0.05 * min(1, z / 1.1)
        blob(f"vert{i}", (s * 0.9, s * 1.1, s), (x, 0, z), bone)
        cyl(f"spike{i}", 0.012, s * 0.45, s * 1.6, (x, 0, z + s * 1.3), shade, segs=6)
    for i, x in enumerate((-0.9, -0.5, -0.1, 0.3, 0.7, 1.1)):
        h = next(z for sx, z in spine if abs(sx - x) < 0.25) - 0.03
        w = 0.55 + 0.35 * math.sin((i + 0.5) / 6 * math.pi)
        for s in (-1, 1):
            pts = [(x, 0.06 * s, h), (x + 0.04, w * 0.75 * s, h - 0.05), (x + 0.08, w * s, h * 0.55), (x + 0.1, w * 0.85 * s, 0.05)]
            tube2(f"rib{i}{s}", pts, [0.05, 0.045, 0.04, 0.03], bone)
    # Skull, eye sockets, jaw, and tusks curling forward and up.
    blob("skull", (0.5, 0.4, 0.42), (2.0, 0, 0.85), bone)
    blob("brow", (0.32, 0.38, 0.16), (2.2, 0, 1.12), shade)
    for s in (-1, 1):
        blob(f"eye{s}", (0.08, 0.06, 0.07), (2.33, 0.22 * s, 0.98), dark)
        tube2(f"tusk{s}", [(2.35, 0.2 * s, 0.6), (2.85, 0.38 * s, 0.32), (3.3, 0.42 * s, 0.6), (3.25, 0.3 * s, 1.0), (3.05, 0.22 * s, 1.1)],
              [0.09, 0.08, 0.06, 0.04, 0.02], bone, res=8)
    blob("jaw", (0.32, 0.26, 0.14), (2.25, 0, 0.45), shade)
    # Leg bones lying in the sand.
    for i, (x, y, a) in enumerate(((-0.6, -0.85, 0.3), (0.9, 0.9, -0.5), (1.6, -0.7, 0.9))):
        cyl(f"leg{i}", 0.05, 0.05, 0.75, (x, y, 0.06), bone, segs=10, rot=(0, math.radians(90), a))
        for e in (-1, 1):
            blob(f"knob{i}{e}", (0.09, 0.08, 0.07), (x + math.cos(a) * 0.38 * e, y + math.sin(a) * 0.38 * e, 0.07), shade)
    # Dig site: sand mounds, a shovel stuck in the ground, roped stakes.
    for i, (x, y, r) in enumerate(((-2.4, -0.9, 0.45), (-1.9, 1.0, 0.35), (2.9, -0.9, 0.4))):
        blob(f"mound{i}", (r, r * 0.8, r * 0.3), (x, y, 0.0), dirt)
    tube2("shovelhandle", [(-2.25, -1.25, 0.05), (-2.15, -1.3, 0.7), (-2.08, -1.33, 1.25)], [0.025, 0.025, 0.025], wood)
    box("shovelblade", (0.22, 0.03, 0.28), (-2.27, -1.24, 0.06), iron, bevel=0.01, rot=(0, 0.15, 0))
    stakes = [(-2.8, 1.6), (-2.8, -1.7), (3.6, -1.7), (3.6, 1.6)]
    for i, (x, y) in enumerate(stakes):
        box(f"stake{i}", (0.05, 0.05, 0.5), (x, y, 0.25), wood, bevel=0.008)
    for i in range(4):
        (x1, y1), (x2, y2) = stakes[i], stakes[(i + 1) % 4]
        tube2(f"rope{i}", [(x1, y1, 0.42), ((x1 + x2) / 2, (y1 + y2) / 2, 0.32), (x2, y2, 0.42)], [0.012] * 3, rope)


def stone_lantern():
    """Japanese stone lantern (toro): hexagonal base, glowing fire box, roof with a knob."""
    stone, stone2, glow = material("Stone", "#9a9a90"), material("StoneDark", "#7d7d75"), material("Glow", "#ffe2a0")
    cyl("base", 0.36, 0.3, 0.14, (0, 0, 0.07), stone2, segs=6, bevel=0.02)
    cyl("step", 0.24, 0.22, 0.08, (0, 0, 0.18), stone, segs=6, bevel=0.015)
    cyl("shaft", 0.1, 0.12, 0.58, (0, 0, 0.51), stone, segs=6, bevel=0.015)
    cyl("platform", 0.27, 0.3, 0.1, (0, 0, 0.85), stone2, segs=6, bevel=0.02)
    box("firebox", (0.3, 0.3, 0.26), (0, 0, 1.03), glow, bevel=0.01)
    for sx in (-1, 1):
        for sy in (-1, 1):
            box(f"post{sx}{sy}", (0.07, 0.07, 0.3), (0.15 * sx, 0.15 * sy, 1.03), stone, bevel=0.012)
    box("lintel", (0.4, 0.4, 0.05), (0, 0, 1.2), stone, bevel=0.012)
    cyl("roof", 0.46, 0.12, 0.24, (0, 0, 1.34), stone2, segs=6, bevel=0.03, rot=(0, 0, math.radians(30)))
    blob("knob", (0.08, 0.08, 0.1), (0, 0, 1.52), stone)
    cyl("finial", 0.0, 0.045, 0.1, (0, 0, 1.62), stone, segs=6)


def street_lamp():
    """Victorian street lamp: plinth, ringed pole, curled brackets, a glass lantern."""
    iron, glow = material("Iron", "#2d2d35", 0.5, 0.5), material("Glow", "#fff1c4")
    box("plinth", (0.3, 0.3, 0.24), (0, 0, 0.12), iron, bevel=0.03)
    cyl("pole", 0.045, 0.07, 2.35, (0, 0, 1.4), iron, segs=12)
    for z in (0.32, 1.1, 2.2):
        cyl(f"collar{z}", 0.085, 0.085, 0.05, (0, 0, z), iron, segs=12, bevel=0.01)
    for s in (-1, 1):
        tube2(f"scroll{s}", [(0, 0, 2.25), (0.16 * s, 0, 2.36), (0.18 * s, 0, 2.5), (0.1 * s, 0, 2.56)], [0.02] * 4, iron)
    cyl("lampbase", 0.12, 0.16, 0.06, (0, 0, 2.58), iron, segs=6, bevel=0.01)
    cyl("glass", 0.17, 0.13, 0.34, (0, 0, 2.78), glow, segs=6)
    for i in range(6):
        a = (i + 0.5) / 6 * 2 * math.pi
        cyl(f"rib{i}", 0.012, 0.012, 0.36, (math.cos(a) * 0.15, math.sin(a) * 0.15, 2.78), iron, segs=6)
    cyl("cap", 0.24, 0.04, 0.2, (0, 0, 3.05), iron, segs=6, bevel=0.01)
    blob("finial", (0.04, 0.04, 0.05), (0, 0, 3.18), iron)


def torch():
    """Standing torch: dark wooden shaft, cloth wraps, iron cup with glowing coals (the flame is code)."""
    wood, cloth, iron, ember = material("WoodDark", "#4f3a2a"), material("Cloth", "#b89a6a"), material("Iron", "#55555c", 0.5, 0.5), material("Ember", "#ff8a3c")
    cyl("shaft", 0.045, 0.06, 1.45, (0, 0, 0.725), wood, segs=8)
    for z in (1.18, 1.28, 1.38):
        cyl(f"wrap{z}", 0.064, 0.064, 0.05, (0, 0, z), cloth, segs=8, bevel=0.008)
    cyl("cup", 0.13, 0.07, 0.16, (0, 0, 1.53), iron, segs=8)
    ring("rim", 0.12, 1.61, 0.015, iron, segs=12)
    blob("coals", (0.1, 0.1, 0.05), (0, 0, 1.6), ember)


def campfire():
    """Campfire: a ring of rounded stones, a teepee of logs, a glowing bed of embers (the flames are code)."""
    random.seed("fire")
    stones = [material("Stone", "#8d8d95"), material("StoneDark", "#74747c")]
    bark, endwood, ember, ash = material("Bark", "#6b4a33"), material("LogEnd", "#c9a26e"), material("Ember", "#ff7a2a"), material("Ash", "#4a4440")
    for i in range(10):
        a = (i / 10) * 2 * math.pi + random.uniform(-0.1, 0.1)
        s = random.uniform(0.13, 0.18)
        blob(f"stone{i}", (s, s * 0.85, s * 0.7), (math.cos(a) * 0.58, math.sin(a) * 0.58, s * 0.45), stones[i % 2], rot=(0, 0, a))
    blob("ash", (0.4, 0.4, 0.04), (0, 0, 0.0), ash)
    blob("embers", (0.28, 0.28, 0.05), (0, 0, 0.03), ember)
    for i in range(5):
        a = (i / 5) * 2 * math.pi + 0.3
        foot = Vector((math.cos(a) * 0.38, math.sin(a) * 0.38, 0.04))
        top = Vector((math.cos(a) * 0.06, math.sin(a) * 0.06, 0.5))
        mid = (foot + top) / 2
        d = top - foot
        rot = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_euler()
        cyl(f"log{i}", 0.05, 0.06, d.length, tuple(mid), bark, segs=8, rot=rot)
        cyl(f"logend{i}", 0.05, 0.05, 0.005, tuple(foot - d.normalized() * 0.002), endwood, segs=8, rot=rot)


def tent():
    """A-frame canvas tent: door flaps tied open, ridge pole, guy ropes and stakes. The game tints the canvas."""
    canvas, inner = material("Canvas", "#d9864a", rough=0.95), material("Shade", "#3a2a22")
    wood, rope = material("Wood", "#8a5a3a"), material("Rope", "#c8a874")
    W, D, H = 1.0, 0.9, 1.4
    lean = math.atan(W / H)
    side = math.hypot(W, H)
    for s in (-1, 1):
        box(f"panel{s}", (0.03, 2 * D, side), (s * W / 2, 0, H / 2), canvas, bevel=0.01,
            rot=(0, -s * lean, 0))
    prism("back", [(-W, 0), (W, 0), (0, H)], 0.03, (0, D, 0), canvas)
    prism("doorway", [(-W * 0.8, 0), (W * 0.8, 0), (0, H * 0.82)], 0.02, (0, -D + 0.08, 0), inner)
    for s in (-1, 1):  # door flaps folded back to each side
        prism(f"flap{s}", [(0, 0), (s * W * 0.55, 0), (0, H * 0.75)], 0.025, (s * W * 0.45, -D - 0.02, 0), canvas,
              rot=(0, 0, -s * 0.5))
    cyl("ridge", 0.03, 0.03, 2 * D + 0.3, (0, 0, H + 0.02), wood, segs=8, rot=(math.radians(90), 0, 0))
    for y in (-D - 0.1, D + 0.1):
        cyl(f"pole{y}", 0.03, 0.03, H + 0.05, (0, y, (H + 0.05) / 2), wood, segs=8)
        for s in (-1, 1):
            tube2(f"guy{y}{s}", [(0, y, H), (0.5 * s, y * 1.25, H * 0.45), (0.85 * s, y * 1.45, 0.05)], [0.01] * 3, rope)
            box(f"stake{y}{s}", (0.04, 0.04, 0.16), (0.85 * s, y * 1.45, 0.06), wood, bevel=0.005)


def well():
    """Village well: three courses of stones, a crank with rope and bucket, a shingled roof."""
    random.seed("well")
    stones = [material("Stone", "#9a9aa2"), material("StoneDark", "#80808a")]
    water, wood, roof, rope = material("Water", "#2a4a6a"), material("Wood", "#8a5a3a"), material("Roof", "#b5553f"), material("Rope", "#c8a874")
    R, n = 0.6, 14
    for c in range(3):
        for i in range(n):
            a = (i + (0.5 if c % 2 else 0)) / n * 2 * math.pi
            box(f"stone{c}_{i}", (0.18, 0.26, 0.2), (math.cos(a) * R, math.sin(a) * R, 0.1 + c * 0.21),
                stones[(i + c) % 2], bevel=0.03, segments=1, rot=(0, 0, a))
    ring("rim", R, 0.66, 0.07, stones[1], segs=28)
    cyl("water", R - 0.05, R - 0.05, 0.02, (0, 0, 0.5), water, segs=20)
    for s in (-1, 1):
        box(f"post{s}", (0.1, 0.1, 1.45), (0.58 * s, 0, 1.0), wood, bevel=0.015)
    cyl("axle", 0.05, 0.05, 1.3, (0, 0, 1.45), wood, segs=10, rot=(0, math.radians(90), 0))
    tube2("crank", [(0.68, 0, 1.45), (0.74, 0, 1.45), (0.76, -0.16, 1.4), (0.85, -0.16, 1.4)], [0.02] * 4, wood)
    tube2("rope", [(0, 0, 1.4), (0, 0, 1.15), (0, 0, 0.92)], [0.012] * 3, rope)
    cyl("bucket", 0.1, 0.12, 0.16, (0, 0, 0.84), wood, segs=10, bevel=0.01)
    ring("hoop", 0.115, 0.86, 0.01, stones[1], segs=12)
    for s in (-1, 1):
        box(f"roof{s}", (1.5, 0.8, 0.05), (0, 0.32 * s, 1.83), roof, bevel=0.012, rot=(-s * math.radians(38), 0, 0))
        for k in range(3):
            box(f"shingle{s}{k}", (1.52, 0.04, 0.03), (0, (0.12 + 0.2 * k) * s, 1.98 - 0.16 * k), stones[1], bevel=0.005,
                rot=(-s * math.radians(38), 0, 0))
    cyl("ridge", 0.04, 0.04, 1.56, (0, 0, 2.08), wood, segs=8, rot=(0, math.radians(90), 0))


def signpost():
    """Signpost with two arrow boards, nail heads and a little roof cap."""
    wood, board, ink, nail = material("Wood", "#7a5436"), material("Board", "#c9a26e"), material("Ink", "#5a3a26"), material("Nail", "#55555c")
    cyl("post", 0.05, 0.06, 1.75, (0, 0, 0.875), wood, segs=8)
    cyl("cap", 0.1, 0.0, 0.12, (0, 0, 1.81), wood, segs=4, rot=(0, 0, math.radians(45)))
    arrow = [(-0.4, -0.1), (0.3, -0.1), (0.42, 0.0), (0.3, 0.1), (-0.4, 0.1)]
    for i, (x, z, flip, tilt) in enumerate(((0.25, 1.4, 1, 0.08), (-0.22, 1.08, -1, -0.06))):
        pts = [(px * flip, pz) for px, pz in arrow]
        if flip < 0:
            pts = pts[::-1]
        prism(f"arrow{i}", pts, 0.04, (x, -0.05, z), board, rot=(0, -tilt, 0))
        for k in range(2):  # a scribble of writing
            box(f"ink{i}{k}", (0.32 - 0.1 * k, 0.005, 0.018), (x - 0.04 * flip, -0.072, z + 0.03 - 0.05 * k), ink, bevel=0.0,
                rot=(0, -tilt, 0))
        blob(f"nail{i}", (0.015, 0.012, 0.015), (0, -0.075, z), nail)


def table():
    """Round cafe table: draped tablecloth (the game tints it), iron pedestal, a cup."""
    cloth, iron, cup = material("Cloth", "#f4efe6", rough=0.95), material("Iron", "#333338", 0.5, 0.5), material("Cup", "#ffffff")
    cyl("top", 0.6, 0.6, 0.05, (0, 0, 0.75), cloth, segs=24, bevel=0.015)
    lathe("drape", [(0.6, 0.76), (0.63, 0.66), (0.66, 0.56), (0.62, 0.56)], [cloth], segs=24)
    cyl("pedestal", 0.04, 0.06, 0.7, (0, 0, 0.38), iron, segs=10)
    for i in range(4):
        a = i * math.pi / 2 + math.pi / 4
        tube2(f"foot{i}", [(0, 0, 0.1), (math.cos(a) * 0.22, math.sin(a) * 0.22, 0.04), (math.cos(a) * 0.3, math.sin(a) * 0.3, 0.02)],
              [0.02, 0.018, 0.015], iron)
    cyl("cup", 0.045, 0.055, 0.09, (0.2, -0.1, 0.82), cup, segs=12)
    cyl("saucer", 0.09, 0.08, 0.012, (0.2, -0.1, 0.78), cup, segs=14)


def crate():
    """Wooden crate (0.7 m; the game scales it): planks with a frame and diagonal braces."""
    plank, frame, nail = material("Wood", "#b0855a"), material("WoodDark", "#7a5436"), material("Nail", "#55555c")
    S, t = 0.7, 0.06
    box("core", (S - 0.04, S - 0.04, S - 0.04), (0, 0, S / 2), plank, bevel=0.01)
    for i in range(3):  # plank seams
        for sy in (-1, 1):
            box(f"seam{i}{sy}", (S - 0.06, 0.005, 0.012), (0, sy * (S / 2 - 0.018), 0.18 + i * 0.17), frame, bevel=0)
    h = S / 2 - t / 2
    for a in (-h, h):
        for b in (-h, h):
            box(f"ex{a}{b}", (S, t, t), (0, a, S / 2 + b), frame, bevel=0.01)
            box(f"ey{a}{b}", (t, S, t), (a, 0, S / 2 + b), frame, bevel=0.01)
            box(f"ez{a}{b}", (t, t, S), (a, b, S / 2), frame, bevel=0.01)
    d = math.hypot(S - 2 * t, S - 2 * t)
    box("braceF", (d, 0.025, t * 0.9), (0, -S / 2 + 0.005, S / 2), frame, bevel=0.008, rot=(0, math.radians(45), 0))
    box("braceS", (0.025, d, t * 0.9), (S / 2 - 0.005, 0, S / 2), frame, bevel=0.008, rot=(math.radians(45), 0, 0))
    for x in (-h, h):
        for z in (t / 2, S - t / 2):
            blob(f"nail{x}{z}", (0.012, 0.006, 0.012), (x, -S / 2 - 0.004, z), nail)


def barrel():
    """Wooden barrel: bulging staves in two tones, three iron hoops, a planked lid."""
    staves, iron, lid = [material("Wood", "#8a5a3a"), material("WoodLight", "#9a6a44")], material("Iron", "#44444a", 0.5, 0.5), material("Lid", "#7a4e30")
    H = 0.82
    prof = [(0.27 + 0.06 * math.sin(math.pi * z / H), z) for z in (0.0, 0.1, 0.22, 0.34, 0.41, 0.48, 0.6, 0.72, H)]
    lathe("staves", prof, staves, segs=18, stripes=True)
    for z in (0.1, 0.41, 0.72):
        ring(f"hoop{z}", 0.27 + 0.06 * math.sin(math.pi * z / H) + 0.008, z, 0.018, iron, segs=20)
    cyl("lid", 0.25, 0.25, 0.02, (0, 0, H - 0.005), lid, segs=18)
    for x in (-0.08, 0.08):
        box(f"lidseam{x}", (0.005, 0.46, 0.006), (x, 0, H + 0.006), staves[0], bevel=0)


def tombstone():
    """Gravestone: an arched slab with a carved cross, a base, a patch of moss."""
    stone, carve, moss = material("Stone", "#8a8a92"), material("Carve", "#6a6a72"), material("Moss", "#6f9a3f")
    box("slab", (0.6, 0.16, 0.62), (0, 0, 0.41), stone, bevel=0.025)
    cyl("arch", 0.3, 0.3, 0.16, (0, 0, 0.72), stone, segs=24, rot=(math.radians(90), 0, 0), bevel=0.02)
    box("base", (0.78, 0.32, 0.12), (0, 0, 0.06), carve, bevel=0.02)
    box("crossV", (0.06, 0.02, 0.34), (0, -0.08, 0.66), carve, bevel=0.004)
    box("crossH", (0.22, 0.02, 0.06), (0, -0.08, 0.72), carve, bevel=0.004)
    blob("moss", (0.18, 0.1, 0.06), (-0.18, -0.02, 0.92), moss)
    blob("moss2", (0.12, 0.08, 0.05), (0.26, -0.06, 0.14), moss)



# ---------------------------------------------------------------- buildings and big pieces

def house():
    """Half-timbered cottage: gabled roof (tinted), chimney, door, shuttered windows with flower boxes."""
    wall, roof = material("Wall", "#f1e3c8"), material("Roof", "#c0533f")
    timber, door, stone = material("Timber", "#5a3a26"), material("Door", "#7a4e30"), material("Stone", "#9a9aa2")
    window, flowers, leaf = material("Window", "#9fc4e8"), material("Flowers", "#ff8fb1"), material("Leaf", "#5f9a45")
    W, D, H, R = 2.2, 1.8, 1.6, 2.7
    box("body", (W, D, H), (0, 0, H / 2), wall, bevel=0.02)
    for s in (-1, 1):  # gable ends (triangles) on the left and right walls
        prism(f"gable{s}", [(-D / 2, 0), (D / 2, 0), (0, R - H - 0.08)], 0.04, (s * (W / 2 - 0.02), 0, H), wall,
              rot=(0, 0, math.radians(90)))
    pitch = math.atan((R - H) / (D / 2))
    slope = math.hypot(D / 2, R - H) + 0.25
    for s in (-1, 1):
        box(f"roof{s}", (W + 0.4, slope, 0.09), (0, s * (D / 4 + 0.05), (H + R) / 2 + 0.04), roof, bevel=0.02,
            rot=(-s * pitch, 0, 0))
    cyl("ridgecap", 0.06, 0.06, W + 0.45, (0, 0, R + 0.06), timber, segs=8, rot=(0, math.radians(90), 0))
    # Timber frame: corner posts, sill and top beams, a cross beam on the front.
    for sx in (-1, 1):
        for sy in (-1, 1):
            box(f"corner{sx}{sy}", (0.1, 0.1, H), (sx * W / 2, sy * D / 2, H / 2), timber, bevel=0.01)
    for sy in (-1, 1):
        box(f"top{sy}", (W + 0.08, 0.1, 0.1), (0, sy * D / 2, H - 0.05), timber, bevel=0.01)
        box(f"sill{sy}", (W + 0.08, 0.1, 0.1), (0, sy * D / 2, 0.05), timber, bevel=0.01)
    for sx in (-0.55, 0.55):
        box(f"brace{sx}", (0.07, 0.04, 1.4), (sx, -D / 2 - 0.02, 0.8), timber, bevel=0.008)
    # Door with a frame, a knob and a step.
    box("doorframe", (0.66, 0.06, 1.06), (0, -D / 2 - 0.02, 0.53), timber, bevel=0.01)
    box("door", (0.52, 0.06, 0.94), (0, -D / 2 - 0.04, 0.47), door, bevel=0.012)
    blob("knob", (0.03, 0.03, 0.03), (0.17, -D / 2 - 0.08, 0.48), stone)
    box("step", (0.8, 0.3, 0.08), (0, -D / 2 - 0.15, 0.04), stone, bevel=0.015)
    for s in (-1, 1):  # windows: glass (lit at night by the game), frame, shutters, flower box
        x = 0.72 * s
        box(f"glass{s}", (0.38, 0.04, 0.38), (x, -D / 2 - 0.01, 1.0), window, bevel=0.005)
        box(f"wframeH{s}", (0.44, 0.05, 0.04), (x, -D / 2 - 0.03, 1.0), timber, bevel=0.005)
        box(f"wframeV{s}", (0.04, 0.05, 0.44), (x, -D / 2 - 0.03, 1.0), timber, bevel=0.005)
        for t in (-1, 1):
            box(f"shutter{s}{t}", (0.15, 0.03, 0.42), (x + t * 0.3, -D / 2 - 0.04, 1.0), door, bevel=0.008)
        box(f"planter{s}", (0.44, 0.14, 0.1), (x, -D / 2 - 0.09, 0.74), timber, bevel=0.01)
        for i in range(4):
            blob(f"flower{s}{i}", (0.05, 0.05, 0.05), (x - 0.15 + i * 0.1, -D / 2 - 0.09, 0.82), flowers if i % 2 else leaf, subdiv=1)
    # Chimney
    box("chimney", (0.32, 0.32, 1.0), (0.6, 0.35, 2.45), stone, bevel=0.02)
    box("chimneycap", (0.4, 0.4, 0.08), (0.6, 0.35, 2.98), stone, bevel=0.015)


def hut():
    """Round village hut: mud wall with posts, a shaggy two-layer thatch roof, a curtained doorway."""
    mud, post, thatch, thatch2 = material("Mud", "#c9a26e"), material("Wood", "#6b4a33"), material("Thatch", "#c9a85a"), material("ThatchDark", "#a88a42")
    cloth = material("Curtain", "#b8463e")
    cyl("wall", 1.1, 1.15, 1.3, (0, 0, 0.65), mud, segs=16, bevel=0.02)
    for i in range(8):
        a = (i + 0.5) / 8 * 2 * math.pi
        if abs(math.sin(a) + 1) < 0.2:  # leave the doorway (front, -Y) clear
            continue
        cyl(f"post{i}", 0.05, 0.06, 1.35, (math.cos(a) * 1.15, math.sin(a) * 1.15, 0.67), post, segs=8)
    cyl("roof", 1.75, 0.1, 1.2, (0, 0, 1.85), thatch, segs=16, bevel=0.03)
    cyl("roof2", 1.15, 0.05, 0.75, (0, 0, 2.35), thatch2, segs=16, bevel=0.02)
    ring("eave", 1.72, 1.27, 0.06, thatch2, segs=32)
    blob("topknot", (0.12, 0.12, 0.12), (0, 0, 2.74), post)
    box("doorframe", (0.66, 0.1, 0.98), (0, -1.12, 0.49), post, bevel=0.012)
    box("curtain", (0.52, 0.04, 0.88), (0, -1.16, 0.46), cloth, bevel=0.01)


def stall():
    """Market stall: planked counter, striped scalloped canopy (tinted), fruit baskets and a sign."""
    random.seed("stall")
    wood, dark = material("Wood", "#a0703f"), material("WoodDark", "#5a3a26")
    canopy, stripe, basket = material("Canopy", "#d9473f"), material("Stripe", "#fff4e6"), material("Basket", "#c8a06a")
    fruit = [material("Orange", "#ff8a3c"), material("Apple", "#d9473f"), material("Lime", "#9fd36e"), material("Lemon", "#ffd36e")]
    box("counter", (1.8, 0.8, 0.78), (0, 0, 0.39), wood, bevel=0.02)
    for i in range(5):
        box(f"plank{i}", (0.008, 0.01, 0.7), (-0.72 + i * 0.36, -0.405, 0.4), dark, bevel=0)
    box("countertop", (1.92, 0.9, 0.06), (0, 0, 0.81), dark, bevel=0.012)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cyl(f"post{sx}{sy}", 0.04, 0.045, 1.95, (0.88 * sx, 0.36 * sy, 0.97), dark, segs=8)
    tilt = math.radians(10)
    for i in range(8):  # striped canopy, sloping to the front
        x = -0.875 + i * 0.25
        box(f"canopy{i}", (0.25, 1.15, 0.04), (x, -0.05, 1.93), canopy if i % 2 == 0 else stripe, bevel=0.005, rot=(tilt, 0, 0))
        cyl(f"scallop{i}", 0.125, 0.125, 0.03, (x, -0.62, 1.84), canopy if i % 2 == 0 else stripe, segs=12,
            rot=(math.radians(90), 0, 0))
    for i, x in enumerate((-0.55, 0.0, 0.55)):  # baskets of fruit
        cyl(f"basket{i}", 0.2, 0.16, 0.12, (x, -0.05, 0.9), basket, segs=12, bevel=0.01)
        for j in range(5):
            a = j * 1.3
            blob(f"fruit{i}{j}", (0.07, 0.07, 0.07), (x + math.cos(a) * 0.08, -0.05 + math.sin(a) * 0.08, 0.99 + (j == 4) * 0.06),
                 fruit[(i + j) % 4], subdiv=1)
    box("sign", (0.6, 0.04, 0.2), (0, -0.46, 1.72), stripe, bevel=0.01, rot=(tilt, 0, 0))


def fence():
    """Rustic fence, 2 m (the game stretches it): pointed posts and two rails."""
    wood, dark = material("Wood", "#a67c52"), material("WoodDark", "#7a5436")
    L = 2.0
    for i in range(4):
        x = -L / 2 + i * L / 3
        box(f"post{i}", (0.09, 0.09, 0.66), (x, 0, 0.33), dark, bevel=0.012)
        cyl(f"tip{i}", 0.065, 0.0, 0.1, (x, 0, 0.71), dark, segs=4, rot=(0, 0, math.radians(45)))
    for z in (0.24, 0.52):
        box(f"rail{z}", (L + 0.1, 0.05, 0.08), (0, -0.06, z), wood, bevel=0.01)


def arch_bridge():
    """Arched garden bridge, 4 m span (the game stretches it): plank deck, curved stringers, rail posts (tinted)."""
    deck, rail, cap = material("Deck", "#7fc7a8"), material("Rail", "#c0392b"), material("Cap", "#e0b84a")
    span, width, n = 4.0, 1.3, 13
    rise = span * 0.22

    def y(x):
        return math.sin((x / span + 0.5) * math.pi) * rise

    for i in range(n):
        x0 = -span / 2 + i * span / n
        xm = x0 + span / n / 2
        slope = math.atan2(y(x0 + span / n) - y(x0), span / n)
        box(f"plank{i}", (span / n - 0.02, width, 0.08), (xm, 0, y(xm) + 0.12), deck, bevel=0.012, rot=(0, -slope, 0))
    for s in (-1, 1):
        pts = [(-span / 2 + span * t / 8, s * (width / 2 - 0.05), y(-span / 2 + span * t / 8) + 0.02) for t in range(9)]
        tube2(f"stringer{s}", pts, [0.07] * 9, rail)
        rail_pts = [(-span / 2 + span * t / 8, s * width / 2, y(-span / 2 + span * t / 8) + 0.62) for t in range(9)]
        tube2(f"handrail{s}", rail_pts, [0.035] * 9, rail)
        for t in range(0, 9, 2):
            x = -span / 2 + span * t / 8
            cyl(f"post{s}{t}", 0.04, 0.045, 0.52, (x, s * width / 2, y(x) + 0.4), rail, segs=8)
            blob(f"cap{s}{t}", (0.05, 0.05, 0.05), (x, s * width / 2, y(x) + 0.68), cap, subdiv=1)


def pavilion():
    """Octagonal Chinese pavilion: stone base with steps, red pillars, double flared roof, gold finial."""
    stone, pillar, roof, roof2 = material("Stone", "#d8d2c0"), material("Pillar", "#b8322a"), material("Roof", "#3f8f6e"), material("RoofDark", "#2f7258")
    gold, wood, beam = material("Gold", "#e0b84a", 0.4, 0.4), material("Table", "#7a5436"), material("Beam", "#8f2a24")
    cyl("base", 1.95, 2.05, 0.3, (0, 0, 0.15), stone, segs=8, bevel=0.03, rot=(0, 0, math.radians(22.5)))
    box("step", (0.9, 0.4, 0.15), (0, -2.0, 0.075), stone, bevel=0.02)
    for i in range(8):
        a = (i / 8) * 2 * math.pi + math.pi / 8
        x, yy = math.cos(a) * 1.55, math.sin(a) * 1.55
        cyl(f"pillar{i}", 0.08, 0.09, 2.0, (x, yy, 1.3), pillar, segs=10)
        cyl(f"pbase{i}", 0.13, 0.15, 0.1, (x, yy, 0.35), stone, segs=10)
    ring("beamring", 1.58, 2.25, 0.07, beam, segs=8)
    # Lower roof: a wide flared octagon with upturned tips at the corners.
    lathe("roof1", [(2.55, 2.42), (2.3, 2.5), (1.6, 2.75), (0.9, 2.9), (0.9, 2.95)], [roof], segs=8)
    lathe("roof2", [(1.55, 2.95), (1.35, 3.03), (0.6, 3.38), (0.08, 3.55), (0.0, 3.56)], [roof2], segs=8)
    for i in range(8):  # upturned gold tips on the eave corners
        a = (i / 8) * 2 * math.pi
        tube2(f"tip{i}", [(math.cos(a) * 2.35, math.sin(a) * 2.35, 2.5), (math.cos(a) * 2.6, math.sin(a) * 2.6, 2.45),
                          (math.cos(a) * 2.75, math.sin(a) * 2.75, 2.62)], [0.07, 0.06, 0.025], gold)
    blob("finial", (0.13, 0.13, 0.16), (0, 0, 3.68), gold)
    cyl("finialtip", 0.05, 0.0, 0.22, (0, 0, 3.88), gold, segs=8)
    cyl("table", 0.5, 0.42, 0.08, (0, 0, 0.75), wood, segs=16, bevel=0.015)
    cyl("tableleg", 0.12, 0.2, 0.42, (0, 0, 0.5), wood, segs=12)


def bookshelf():
    """Bookshelf: dark wood case with four shelves of colourful books (some leaning) and a plant on top."""
    random.seed("books")
    case, back = material("Wood", "#5a3a26"), material("Back", "#4a2e1e")
    pot, plant = material("Pot", "#c0533f"), material("Plant", "#5f9a45")
    covers = [material(f"Book{i}", c) for i, c in enumerate(("#c0533f", "#3f7f8f", "#e0b84a", "#6d5fa8", "#4f8f3a", "#d98a6e"))]
    W, D, H = 1.4, 0.4, 2.0
    box("back", (W, 0.04, H), (0, D / 2 - 0.02, H / 2), back, bevel=0.005)
    for s in (-1, 1):
        box(f"side{s}", (0.06, D, H), (s * (W / 2 - 0.03), 0, H / 2), case, bevel=0.012)
    for i in range(5):
        box(f"shelf{i}", (W - 0.06, D, 0.05), (0, 0, 0.03 + i * 0.47 + (0.02 if i == 4 else 0)), case, bevel=0.01)
    box("crown", (W + 0.08, D + 0.06, 0.06), (0, 0, H + 0.01), case, bevel=0.012)
    for shelf in range(4):
        x, z0 = -W / 2 + 0.08, 0.055 + shelf * 0.47
        while x < W / 2 - 0.16:
            w, h = random.uniform(0.05, 0.09), random.uniform(0.28, 0.38)
            lean = random.random() < 0.12
            box(f"book{shelf}_{x:.2f}", (w, 0.26, h), (x + w / 2, 0.0, z0 + h / 2 - (0.03 if lean else 0)),
                random.choice(covers), bevel=0.006, rot=(0, math.radians(14) if lean else 0, 0))
            x += w + (0.05 if lean else 0.008)
    cyl("pot", 0.1, 0.08, 0.14, (0.4, 0, H + 0.11), pot, segs=12, bevel=0.01)
    for i in range(5):
        a = i * 1.25
        blob(f"leaf{i}", (0.09, 0.05, 0.03), (0.4 + math.cos(a) * 0.07, math.sin(a) * 0.07, H + 0.22 + (i % 2) * 0.04), plant,
             rot=(0.4, 0, a), subdiv=1)


def fireplace():
    """Brick fireplace: stone surround, dark firebox with logs, mantel with candles and a clock (the flame is code)."""
    random.seed("fire2")
    bricks = [material("Brick", "#b07a5a"), material("BrickDark", "#9a6448")]
    stone, soot, mantel = material("Stone", "#cfc6b8"), material("Soot", "#2a1a14"), material("Mantel", "#6b4a33")
    log, candle, flame, clock = material("Log", "#5a3a26"), material("Candle", "#fff4e6"), material("Ember", "#ffcf70"), material("Clock", "#e0b84a")
    W, D, H = 1.8, 0.6, 1.5
    box("body", (W, D, H), (0, 0, H / 2), bricks[0], bevel=0.02)
    for row in range(7):  # brick courses on the front
        z = 0.12 + row * 0.2
        off = 0.12 if row % 2 else 0.0
        x = -W / 2 + 0.06 + off
        while x < W / 2 - 0.2:
            if not (abs(x + 0.11) < 0.55 and z < 0.95):
                box(f"brick{row}_{x:.2f}", (0.22, 0.03, 0.08), (x + 0.11, -D / 2 - 0.01, z), random.choice(bricks), bevel=0.008)
            x += 0.25
    box("surround", (1.1, 0.12, 0.95), (0, -D / 2 - 0.02, 0.5), stone, bevel=0.03)
    box("firebox", (0.82, 0.14, 0.72), (0, -D / 2 - 0.03, 0.4), soot, bevel=0.01)
    box("hearth", (1.4, 0.45, 0.06), (0, -D / 2 - 0.15, 0.03), stone, bevel=0.015)
    for i, a in enumerate((0.4, -0.4)):
        cyl(f"log{i}", 0.06, 0.06, 0.6, (0, -0.32, 0.14 + i * 0.05), log, segs=8, rot=(0, math.radians(90), a))
    box("mantel", (W + 0.25, D + 0.18, 0.1), (0, -0.05, H + 0.05), mantel, bevel=0.015)
    for i, x in enumerate((-0.7, -0.6, 0.65)):
        h = 0.18 - i * 0.04
        cyl(f"candle{i}", 0.03, 0.03, h, (x, -0.1, H + 0.1 + h / 2), candle, segs=8)
        blob(f"wick{i}", (0.018, 0.018, 0.035), (x, -0.1, H + 0.12 + h), flame, subdiv=1)
    cyl("clock", 0.12, 0.12, 0.06, (0.05, -0.1, H + 0.24), clock, segs=16, rot=(math.radians(90), 0, 0))
    box("clockbase", (0.3, 0.1, 0.06), (0.05, -0.08, H + 0.13), mantel, bevel=0.01)


def training_dummy():
    """Training dummy: cross-footed stand, rope-bound straw body, sack head with a stitched face, arm bar."""
    wood, straw, rope = material("Wood", "#8a5a3a"), material("Straw", "#d9bf8c"), material("Rope", "#8a6a3a")
    sack, stitch = material("Sack", "#e8d8b0"), material("Stitch", "#5a3a26")
    for a in (0, 90):
        box(f"foot{a}", (0.7, 0.1, 0.08), (0, 0, 0.04), wood, bevel=0.012, rot=(0, 0, math.radians(a + 45)))
    cyl("post", 0.06, 0.07, 1.4, (0, 0, 0.7), wood, segs=8)
    cyl("body", 0.25, 0.28, 0.8, (0, 0, 1.1), straw, segs=14, bevel=0.04)
    for z in (0.82, 1.1, 1.38):
        ring(f"band{z}", 0.27, z, 0.022, rope, segs=16)
    cyl("arm", 0.045, 0.045, 1.1, (0, 0, 1.3), wood, segs=8, rot=(0, math.radians(90), 0))
    for s in (-1, 1):
        blob(f"fist{s}", (0.09, 0.09, 0.09), (0.56 * s, 0, 1.3), straw, subdiv=1)
    blob("head", (0.2, 0.19, 0.21), (0, 0, 1.72), sack)
    ring("neck", 0.1, 1.53, 0.02, rope, segs=12)
    for s in (-1, 1):  # stitched X eyes
        for r in (-1, 1):
            box(f"eye{s}{r}", (0.07, 0.01, 0.015), (0.075 * s, -0.19, 1.76), stitch, bevel=0, rot=(0, math.radians(45 * r), 0))
    box("mouth", (0.14, 0.01, 0.014), (0, -0.195, 1.64), stitch, bevel=0)


def wagon():
    """Covered wagon: plank bed, canvas cover on hoops, four spoked wheels, a drawbar."""
    wood, dark, canvas, iron = material("Wood", "#a0703f"), material("WoodDark", "#5a3a26"), material("Canvas", "#f1e3c8", rough=0.95), material("Iron", "#44444a", 0.5, 0.5)
    box("bed", (1.4, 2.2, 0.12), (0, 0, 0.56), wood, bevel=0.015)
    for s in (-1, 1):
        box(f"side{s}", (0.06, 2.2, 0.32), (s * 0.67, 0, 0.76), wood, bevel=0.012)
        box(f"endboard{s}", (1.4, 0.06, 0.32), (0, s * 1.07, 0.76), wood, bevel=0.012)
    for i, yy in enumerate((-0.95, -0.32, 0.32, 0.95)):  # hoops under the canvas
        pts = [(math.cos(math.pi * t / 8) * 0.72, yy, 0.9 + math.sin(math.pi * t / 8) * 0.72) for t in range(9)]
        tube2(f"hoop{i}", pts, [0.025] * 9, dark)
    bm = bmesh.new()  # the canvas: a half tube along Y, bulging a little between hoops
    rows = []
    for j in range(9):
        yy = -1.0 + j * 0.25
        bulge = 0.03 * abs(math.sin(j * math.pi / 2.7))
        rows.append([bm.verts.new((math.cos(math.pi * t / 12) * (0.74 + bulge), yy, 0.9 + math.sin(math.pi * t / 12) * (0.74 + bulge)))
                     for t in range(13)])
    for j in range(8):
        for t in range(12):
            bm.faces.new((rows[j][t], rows[j][t + 1], rows[j + 1][t + 1], rows[j + 1][t]))
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.02)
    finish(mesh_object("canvas", bm, [canvas]), smooth=50)
    for sx in (-1, 1):
        for sy in (-1, 1):
            x, yy = 0.76 * sx, 0.7 * sy
            pts = [(x, yy + math.cos(2 * math.pi * t / 20) * 0.33, 0.35 + math.sin(2 * math.pi * t / 20) * 0.33) for t in range(20)]
            tube2(f"tyre{sx}{sy}", pts, [0.045] * 20, iron, closed=True, res=2)
            cyl(f"hub{sx}{sy}", 0.07, 0.07, 0.12, (x, yy, 0.35), dark, segs=10, rot=(0, math.radians(90), 0))
            for k in range(8):
                a = k * math.pi / 4
                box(f"spoke{sx}{sy}{k}", (0.03, 0.03, 0.6), (x, yy, 0.35), wood, bevel=0, rot=(a, 0, 0))
    cyl("axleF", 0.04, 0.04, 1.52, (0, -0.7, 0.35), dark, segs=8, rot=(0, math.radians(90), 0))
    cyl("axleB", 0.04, 0.04, 1.52, (0, 0.7, 0.35), dark, segs=8, rot=(0, math.radians(90), 0))
    tube2("drawbar", [(0, -1.1, 0.45), (0, -1.5, 0.35), (0, -1.9, 0.3)], [0.04] * 3, dark)



# ---------------------------------------------------------------- rooms and shrines

def torii():
    """Shinto gate: tapered red pillars on black feet, curved black kasagi beam, nuki tie beam, a name plaque."""
    red, black, gold = material("Red", "#d9473f"), material("Black", "#2a2a2a"), material("Gold", "#e0b84a", 0.4, 0.4)
    for s in (-1, 1):
        cyl(f"pillar{s}", 0.14, 0.12, 2.55, (1.1 * s, 0, 1.33), red, segs=14)
        cyl(f"foot{s}", 0.19, 0.19, 0.22, (1.1 * s, 0, 0.11), black, segs=14, bevel=0.02)
        box(f"cap{s}", (0.36, 0.36, 0.08), (1.1 * s, 0, 2.38), red, bevel=0.015)
    box("nuki", (2.75, 0.16, 0.16), (0, 0, 2.2), red, bevel=0.02)
    pts = [(-1.65, 0, 2.92), (-0.8, 0, 2.74), (0, 0, 2.7), (0.8, 0, 2.74), (1.65, 0, 2.92)]
    tube2("kasagi", pts, [0.12, 0.12, 0.12, 0.12, 0.12], black)
    tube2("shimaki", [(-1.5, 0, 2.66), (0, 0, 2.53), (1.5, 0, 2.66)], [0.1, 0.1, 0.1], red)
    box("gakuzuka", (0.12, 0.12, 0.3), (0, 0, 2.38), red, bevel=0.01)
    box("plaque", (0.34, 0.06, 0.44), (0, -0.08, 2.42), black, bevel=0.015)
    box("plaqueframe", (0.4, 0.04, 0.5), (0, -0.05, 2.42), gold, bevel=0.01)


def coffee_table():
    """Round coffee table: turned pedestal, a mug and a book on top."""
    wood, dark, mug, book, page = material("Wood", "#a0703f"), material("WoodDark", "#5a3a26"), material("Mug", "#ffffff"), material("Book", "#d9473f"), material("Pages", "#f4efe6")
    cyl("top", 0.5, 0.5, 0.06, (0, 0, 0.45), wood, segs=24, bevel=0.015)
    ring("edge", 0.49, 0.42, 0.02, dark, segs=32)
    lathe("stem", [(0.0, 0.02), (0.22, 0.02), (0.2, 0.06), (0.08, 0.1), (0.06, 0.2), (0.1, 0.3), (0.06, 0.4), (0.0, 0.42)], [dark], segs=14)
    cyl("mug", 0.06, 0.06, 0.11, (0.18, -0.06, 0.535), mug, segs=14)
    tube2("handle", [(0.24, -0.06, 0.56), (0.28, -0.06, 0.535), (0.24, -0.06, 0.51)], [0.012] * 3, mug)
    box("book", (0.3, 0.22, 0.05), (-0.14, 0.06, 0.505), book, bevel=0.01, rot=(0, 0, 0.4))
    box("pages", (0.28, 0.2, 0.035), (-0.135, 0.06, 0.507), page, bevel=0.004, rot=(0, 0, 0.4))


def floor_lamp():
    """Floor lamp: weighted base, slim pole with a joint, pleated fabric shade (it glows; the light is code)."""
    metal, shade, bulb = material("Metal", "#333338", 0.4, 0.6), material("Glow", "#ffe6b0"), material("Bulb", "#fff4d0")
    lathe("base", [(0.0, 0.0), (0.22, 0.0), (0.22, 0.03), (0.16, 0.06), (0.03, 0.08), (0.0, 0.08)], [metal], segs=20)
    cyl("pole", 0.022, 0.022, 1.45, (0, 0, 0.8), metal, segs=8)
    blob("joint", (0.035, 0.035, 0.035), (0, 0, 1.0), metal, subdiv=1)
    blob("bulb", (0.06, 0.06, 0.07), (0, 0, 1.6), bulb, subdiv=1)
    bm = bmesh.new()  # pleated conical shade
    n = 28
    rows = []
    for r, z in ((0.3, 1.52), (0.18, 1.87)):
        rows.append([bm.verts.new((math.cos(2 * math.pi * j / n) * (r + (0.012 if j % 2 else 0)),
                                   math.sin(2 * math.pi * j / n) * (r + (0.012 if j % 2 else 0)), z)) for j in range(n)])
    for j in range(n):
        bm.faces.new((rows[0][j], rows[0][(j + 1) % n], rows[1][(j + 1) % n], rows[1][j]))
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.012)
    finish(mesh_object("shade", bm, [shade]), smooth=30)
    ring("trim", 0.305, 1.52, 0.012, metal, segs=28)


def bed():
    """Wooden bed: headboard and footboard with posts, mattress, puffy duvet (tinted), two pillows."""
    wood, sheet, blanket, pillow = material("Wood", "#5a3a26"), material("Sheet", "#ffffff"), material("Blanket", "#8fb3e8"), material("Pillow", "#fff4e0")
    box("frame", (1.3, 2.1, 0.26), (0, 0, 0.2), wood, bevel=0.02)
    for sy in (-1, 1):
        for sx in (-1, 1):
            cyl(f"post{sx}{sy}", 0.05, 0.05, 0.95 if sy > 0 else 0.6, (0.62 * sx, 1.02 * sy, 0.475 if sy > 0 else 0.3), wood, segs=10)
            blob(f"knob{sx}{sy}", (0.06, 0.06, 0.06), (0.62 * sx, 1.02 * sy, 0.97 if sy > 0 else 0.62), wood, subdiv=1)
    box("headboard", (1.2, 0.07, 0.55), (0, 1.03, 0.62), wood, bevel=0.025)
    box("footboard", (1.2, 0.07, 0.25), (0, -1.03, 0.42), wood, bevel=0.02)
    box("mattress", (1.2, 1.98, 0.2), (0, 0, 0.43), sheet, bevel=0.05, segments=3)
    box("duvet", (1.28, 1.35, 0.12), (0, -0.3, 0.57), blanket, bevel=0.05, segments=3)
    box("fold", (1.26, 0.2, 0.1), (0, 0.32, 0.6), sheet, bevel=0.04, segments=3)
    for s in (-1, 1):
        blob(f"pillow{s}", (0.26, 0.17, 0.08), (0.28 * s, 0.72, 0.6), pillow)


def radio():
    """Vintage radio on a little stand: rounded wooden cabinet, cloth speaker grille, glowing dial, knobs, antenna."""
    wood, dark, grille, dial, knob, metal = (material("Wood", "#a0673e"), material("WoodDark", "#5a3a26"), material("Grille", "#e8d9b5"),
                                            material("Glow", "#ffcf70"), material("Knob", "#3a2a22"), material("Metal", "#aaaaaa", 0.3, 0.7))
    box("stand", (0.7, 0.4, 0.05), (0, 0, 0.35), dark, bevel=0.01)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cyl(f"leg{sx}{sy}", 0.022, 0.016, 0.34, (0.3 * sx, 0.15 * sy, 0.17), dark, segs=8)
    box("cabinet", (0.6, 0.3, 0.42), (0, 0, 0.6), wood, bevel=0.06, segments=4)
    cyl("grille", 0.13, 0.13, 0.02, (-0.12, -0.155, 0.62), grille, segs=20, rot=(math.radians(90), 0, 0))
    ring("grillerim", 0.135, 0, 0.012, dark, segs=20).location = (-0.12, -0.16, 0.62)
    bpy.context.view_layer.objects.active.rotation_euler = (math.radians(90), 0, 0)
    box("dial", (0.18, 0.02, 0.08), (0.15, -0.155, 0.68), dial, bevel=0.008)
    for i, x in enumerate((0.1, 0.2)):
        cyl(f"knob{i}", 0.03, 0.03, 0.03, (x, -0.165, 0.55), knob, segs=12, rot=(math.radians(90), 0, 0))
    cyl("antenna", 0.005, 0.005, 0.5, (0.2, 0.05, 1.0), metal, segs=6, rot=(0, math.radians(23), 0))


def counter():
    """Bar counter, 2.4 m (the game stretches it): panelled front, a thick top, bottles and glasses."""
    random.seed("counter")
    dark, panel, top, glass = material("WoodDark", "#5a3a26"), material("Panel", "#7a4e30"), material("Top", "#6b4a33"), material("Glass", "#cfe8ff")
    bottles = [material(f"Bottle{i}", c) for i, c in enumerate(("#4f8f3a", "#c0533f", "#e0b84a", "#6d5fa8"))]
    L = 2.4
    box("body", (L, 0.6, 1.0), (0, 0, 0.5), dark, bevel=0.02)
    for i in range(4):
        box(f"panel{i}", (L / 4 - 0.12, 0.03, 0.66), (-L / 2 + L / 8 + i * L / 4, -0.31, 0.52), panel, bevel=0.015)
    box("kick", (L, 0.64, 0.08), (0, 0, 0.04), panel, bevel=0.01)
    box("top", (L + 0.1, 0.75, 0.08), (0, 0, 1.04), top, bevel=0.025)
    for i in range(5):
        x = -L / 2 + 0.3 + i * (L - 0.6) / 4
        b = bottles[i % 4]
        lathe(f"bottle{i}", [(0.0, 1.08), (0.055, 1.08), (0.055, 1.27), (0.02, 1.33), (0.02, 1.4), (0.0, 1.4)], [b], segs=10).location.x += x
        bpy.context.view_layer.objects.active.location.y = 0.12
    for i, x in enumerate((-0.75, 0.45)):
        lathe(f"glass{i}", [(0.0, 1.08), (0.04, 1.08), (0.01, 1.1), (0.01, 1.16), (0.05, 1.2), (0.045, 1.26), (0.0, 1.21)], [glass], segs=10).location.x += x
        bpy.context.view_layer.objects.active.location.y = -0.15


def piano():
    """Grand piano: curved case with an open lid on a prop stick, keyboard, three turned legs, pedals."""
    black, white, gold, ivory = material("Lacquer", "#15151a", 0.3), material("Keys", "#ffffff"), material("Gold", "#e0b84a", 0.4, 0.4), material("Felt", "#8f2a24")
    # The grand's curved outline (top view), front edge (keyboard side) toward -Y.
    outline = [(-0.75, -0.55), (0.75, -0.55), (0.75, -0.1), (0.7, 0.08), (0.55, 0.2), (0.3, 0.3), (0.05, 0.4),
               (-0.2, 0.52), (-0.45, 0.58), (-0.65, 0.58), (-0.75, 0.5)]
    bm = bmesh.new()
    lo = [bm.verts.new((x, y, 0.68)) for x, y in outline]
    hi = [bm.verts.new((x, y, 1.02)) for x, y in outline]
    bm.faces.new(lo[::-1])
    bm.faces.new(hi)
    n = len(outline)
    for i in range(n):
        bm.faces.new((lo[i], lo[(i + 1) % n], hi[(i + 1) % n], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("case", bm, [black]), bevel=0.02)
    # Lid: same outline, hinged on the left (-X) side, propped open.
    bm = bmesh.new()
    lo = [bm.verts.new((x + 0.75, y, 0)) for x, y in outline]
    hi = [bm.verts.new((x + 0.75, y, 0.03)) for x, y in outline]
    bm.faces.new(lo[::-1])
    bm.faces.new(hi)
    for i in range(n):
        bm.faces.new((lo[i], lo[(i + 1) % n], hi[(i + 1) % n], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    lid = finish(mesh_object("lid", bm, [black]), bevel=0.01)
    lid.location = (-0.75, 0.0, 1.03)
    lid.rotation_euler = (0, math.radians(-35), 0)
    lid.location.y = 0.05
    cyl("stick", 0.012, 0.012, 0.62, (0.15, 0.05, 1.34), gold, segs=6)
    box("felt", (1.36, 0.05, 0.03), (0, -0.46, 1.02), ivory, bevel=0.005)
    box("keybed", (1.5, 0.3, 0.08), (0, -0.66, 0.9), black, bevel=0.015)
    box("keys", (1.36, 0.22, 0.04), (0, -0.66, 0.95), white, bevel=0.006)
    for i in range(36):
        if i % 7 in (2, 6):
            continue
        box(f"sharp{i}", (0.018, 0.12, 0.025), (-0.66 + i * 0.038, -0.61, 0.98), black, bevel=0.003)
    box("musicstand", (0.6, 0.03, 0.26), (0, -0.4, 1.17), black, bevel=0.01, rot=(math.radians(-12), 0, 0))
    for i, (x, y) in enumerate(((-0.62, -0.42), (0.62, -0.42), (0.45, 0.45))):
        lathe(f"leg{i}", [(0.0, 0.0), (0.06, 0.0), (0.05, 0.08), (0.045, 0.5), (0.07, 0.62), (0.07, 0.68), (0.0, 0.68)], [black], segs=10)
        bpy.context.view_layer.objects.active.location = (x, y, 0)
        cyl(f"caster{i}", 0.04, 0.04, 0.03, (x, y, 0.015), gold, segs=10)
    box("lyre", (0.2, 0.05, 0.5), (0, -0.1, 0.35), black, bevel=0.015)
    for i, x in enumerate((-0.06, 0.0, 0.06)):
        box(f"pedal{i}", (0.03, 0.1, 0.015), (x, -0.16, 0.08), gold, bevel=0.004)


def crib():
    """Baby crib: rounded headboards, turned spindles, a quilted mattress, a hanging mobile with stars."""
    wood, sheet, mobile = material("Wood", "#f4e6d4"), material("Sheet", "#bfe0f5"), material("Mobile", "#ffd36e")
    star = material("Star", "#ff9ec4")
    for s in (-1, 1):
        prism(f"end{s}", [(-0.36, 0), (0.36, 0)] + [(math.cos(a) * 0.36, 0.78 + math.sin(a) * 0.22) for a in
                                                     [i / 8 * math.pi for i in range(9)]], 0.06,
              (s * 0.53, 0, 0.0), wood, rot=(0, 0, math.radians(90)), bevel=0.015)
    box("base", (1.06, 0.68, 0.08), (0, 0, 0.38), wood, bevel=0.015)
    box("mattress", (1.0, 0.62, 0.1), (0, 0, 0.47), sheet, bevel=0.035, segments=3)
    for sy in (-1, 1):
        box(f"rail{sy}", (1.06, 0.05, 0.05), (0, 0.33 * sy, 0.98), wood, bevel=0.015)
        for i in range(9):
            cyl(f"spindle{sy}{i}", 0.017, 0.017, 0.56, (-0.44 + i * 0.11, 0.33 * sy, 0.7), wood, segs=6)
    cyl("mobilepole", 0.015, 0.015, 0.7, (0.5, 0.3, 1.3), wood, segs=6)
    tube2("mobilearm", [(0.5, 0.3, 1.65), (0.3, 0.15, 1.72), (0.05, 0.0, 1.66)], [0.012] * 3, wood)
    for i in range(4):
        a = i * math.pi / 2
        x, y = 0.05 + math.cos(a) * 0.16, math.sin(a) * 0.16
        cyl(f"string{i}", 0.003, 0.003, 0.18, (x, y, 1.55), wood, segs=4)
        blob(f"star{i}", (0.045, 0.02, 0.045), (x, y, 1.45), star if i % 2 else mobile, subdiv=1)


def easel():
    """Painter's easel: A-frame with a back leg, a ledge, a landscape painting, a palette."""
    wood, canvas, sky, hill, sun = material("Wood", "#a0703f"), material("Canvas", "#ffffff"), material("Sky", "#f2a65a"), material("Hill", "#6fae5a"), material("Sun", "#ffe08a")
    palette = material("Palette", "#c8a06a")
    paints = [material(f"Paint{i}", c) for i, c in enumerate(("#d9473f", "#3f7f8f", "#e0b84a", "#ffffff"))]
    tilt = 0.1
    for s in (-1, 1):
        box(f"leg{s}", (0.045, 0.045, 1.75), (0.35 * s, 0.0, 0.86), wood, bevel=0.008, rot=(-tilt, -0.15 * s, 0))
    box("backleg", (0.04, 0.04, 1.65), (0, 0.3, 0.8), wood, bevel=0.008, rot=(0.35, 0, 0))
    box("ledge", (0.9, 0.12, 0.04), (0, -0.1, 0.86), wood, bevel=0.008)
    box("topbar", (0.4, 0.05, 0.05), (0, -0.01, 1.66), wood, bevel=0.008)
    box("canvas", (0.9, 0.04, 0.7), (0, -0.1, 1.24), canvas, bevel=0.01, rot=(-tilt, 0, 0))
    box("sky", (0.82, 0.01, 0.34), (0, -0.12, 1.38), sky, bevel=0, rot=(-tilt, 0, 0))
    box("hill", (0.82, 0.01, 0.28), (0, -0.145, 1.08), hill, bevel=0, rot=(-tilt, 0, 0))
    cyl("sun", 0.07, 0.07, 0.01, (0.22, -0.125, 1.42), sun, segs=14, rot=(math.radians(90) - tilt, 0, 0))
    cyl("palette", 0.17, 0.17, 0.02, (0.25, -0.16, 0.89), palette, segs=16, rot=(0.0, 0, 0))
    for i, p in enumerate(paints):
        blob(f"dab{i}", (0.03, 0.03, 0.012), (0.17 + i * 0.05, -0.2 + (i % 2) * 0.05, 0.905), p, subdiv=1)


def telescope():
    """Brass telescope on a wooden tripod: a tapered tube with rings, an eyepiece, a finder scope."""
    wood, brass, dark, lens = material("Wood", "#7a5436"), material("Brass", "#e0b84a", 0.35, 0.6), material("Dark", "#2a2a30"), material("Lens", "#9fd8ff")
    for i in range(3):
        a = i / 3 * 2 * math.pi + math.pi / 2
        tube2(f"leg{i}", [(math.cos(a) * 0.4, math.sin(a) * 0.4, 0.0), (math.cos(a) * 0.05, math.sin(a) * 0.05, 1.05)], [0.025, 0.02], wood)
    cyl("mount", 0.07, 0.07, 0.1, (0, 0, 1.08), dark, segs=12)
    tilt = math.radians(50)
    d = (0, math.cos(tilt), math.sin(tilt))  # pointing up and back (+Y)

    def along(t):
        return (0, d[1] * t, 1.2 + d[2] * t)

    cyl("tube", 0.075, 0.11, 1.1, along(0.1), brass, segs=16, rot=(-(math.pi / 2 - tilt), 0, 0))
    for t in (-0.35, 0.1, 0.55):
        ring(f"band{t}", 0.095 + t * 0.03, 0, 0.012, dark, segs=16)
        ob = bpy.context.view_layer.objects.active
        ob.location = along(t)
        ob.rotation_euler = (-(math.pi / 2 - tilt), 0, 0)
    cyl("lens", 0.1, 0.1, 0.02, along(0.66), lens, segs=16, rot=(-(math.pi / 2 - tilt), 0, 0))
    cyl("eyepiece", 0.03, 0.035, 0.16, along(-0.52), dark, segs=10, rot=(-(math.pi / 2 - tilt), 0, 0))
    finder = along(0.0)
    cyl("finder", 0.025, 0.025, 0.3, (finder[0] + 0.12, finder[1], finder[2] + 0.04), brass, segs=8, rot=(-(math.pi / 2 - tilt), 0, 0))


def weapon_rack():
    """Weapon rack: two posts with a top bar and a base, spears and a sword leaning in it, a round shield."""
    wood, dark, steel, shield, rim = material("Wood", "#8a5a3a"), material("WoodDark", "#6b4a33"), material("Steel", "#c8ccd4", 0.3, 0.7), material("Shield", "#b8322a"), material("Iron", "#55555c", 0.5, 0.5)
    for s in (-1, 1):
        box(f"post{s}", (0.09, 0.09, 1.25), (0.72 * s, 0, 0.62), wood, bevel=0.012)
        box(f"foot{s}", (0.12, 0.5, 0.08), (0.72 * s, 0, 0.04), wood, bevel=0.012)
    box("topbar", (1.56, 0.1, 0.09), (0, 0, 1.12), wood, bevel=0.012)
    box("base", (1.44, 0.35, 0.06), (0, 0.05, 0.1), wood, bevel=0.01)
    for i in range(3):
        x = -0.5 + i * 0.3
        cyl(f"shaft{i}", 0.018, 0.018, 1.5, (x - 0.06, -0.06, 0.82), dark, segs=6, rot=(0.08, -0.08, 0))
        cyl(f"spear{i}", 0.05, 0.0, 0.22, (x - 0.12, -0.12, 1.66), steel, segs=4, rot=(0.08, -0.08, 0))
    # Sword: blade, crossguard, grip, pommel.
    box("blade", (0.06, 0.015, 0.8), (0.42, -0.06, 0.62), steel, bevel=0.004, rot=(0.08, 0, 0))
    box("guard", (0.22, 0.04, 0.04), (0.42, -0.03, 1.04), rim, bevel=0.008)
    cyl("grip", 0.02, 0.02, 0.16, (0.42, -0.02, 1.14), dark, segs=8)
    blob("pommel", (0.035, 0.035, 0.035), (0.42, -0.02, 1.24), rim, subdiv=1)
    cyl("shield", 0.3, 0.3, 0.05, (0.15, -0.14, 0.45), shield, segs=24, rot=(math.radians(80), 0, 0), bevel=0.01)
    ring("shieldrim", 0.3, 0, 0.022, rim, segs=24)
    ob = bpy.context.view_layer.objects.active
    ob.location, ob.rotation_euler = (0.15, -0.14, 0.45), (math.radians(80), 0, 0)
    blob("boss", (0.07, 0.07, 0.04), (0.15, -0.175, 0.455), rim, rot=(math.radians(80), 0, 0), subdiv=1)



# ---------------------------------------------------------------- more scenery

def desk():
    """Gaming desk: two monitors on stands (screens glow), keyboard with an RGB strip, mouse, a mug, a desk lamp."""
    top, leg, bezel, screen = material("Top", "#3a3a42"), material("Leg", "#2a2a30"), material("Bezel", "#1a1a22"), material("Screen", "#5fd3ff")
    keys, rgb, mug = material("Keys", "#222226"), material("RGB", "#ff4fd8"), material("Mug", "#ffd36e")
    box("top", (1.6, 0.7, 0.06), (0, 0, 0.75), top, bevel=0.015)
    for s in (-1, 1):
        box(f"leg{s}", (0.06, 0.6, 0.72), (0.75 * s, 0, 0.36), leg, bevel=0.01)
    box("modesty", (1.44, 0.03, 0.4), (0, 0.28, 0.5), leg, bevel=0.008)
    for i, x in enumerate((-0.375, 0.375)):
        a = 0.18 * (1 if x < 0 else -1)
        box(f"bezel{i}", (0.66, 0.04, 0.4), (x, 0.2, 1.08), bezel, bevel=0.012, rot=(0, 0, a))
        box(f"screen{i}", (0.6, 0.01, 0.34), (x - math.sin(a) * 0.022, 0.2 - math.cos(a) * 0.022, 1.08), screen, bevel=0, rot=(0, 0, a))
        cyl(f"neck{i}", 0.02, 0.02, 0.22, (x, 0.24, 0.89), leg, segs=8)
        box(f"foot{i}", (0.22, 0.16, 0.015), (x, 0.22, 0.785), leg, bevel=0.005)
    box("keyboard", (0.5, 0.16, 0.025), (0, -0.12, 0.79), keys, bevel=0.006)
    box("rgb", (0.48, 0.01, 0.012), (0, -0.2, 0.785), rgb, bevel=0)
    for r in range(4):
        for c in range(14):
            box(f"key{r}_{c}", (0.026, 0.026, 0.01), (-0.21 + c * 0.032, -0.17 + r * 0.032, 0.806), leg, bevel=0.002)
    blob("mouse", (0.035, 0.055, 0.02), (0.38, -0.12, 0.79), keys, subdiv=1)
    cyl("mug", 0.045, 0.045, 0.1, (-0.6, -0.15, 0.83), mug, segs=12)


def wall_segment():
    """Castle wall, 4 m (the game stretches it): stone courses, a walkway lip, crenellations."""
    random.seed("wall")
    stones = [material("Stone", "#9a948a"), material("StoneLight", "#aaa49a"), material("StoneDark", "#8a847a")]
    L = 4.0
    box("core", (L, 0.6, 1.8), (0, 0, 0.9), stones[0], bevel=0.02)
    for row in range(6):  # raised stone blocks on both faces
        z = 0.15 + row * 0.29
        x = -L / 2 + (0.25 if row % 2 else 0.0)
        while x < L / 2 - 0.05:
            w = min(random.uniform(0.38, 0.6), L / 2 - x)
            if w > 0.12:
                for s in (-1, 1):
                    box(f"block{row}_{x:.2f}_{s}", (w - 0.04, 0.05, 0.25), (x + w / 2, s * 0.31, z), random.choice(stones), bevel=0.02, segments=1)
            x += w
    box("lip", (L + 0.05, 0.7, 0.1), (0, 0, 1.84), stones[2], bevel=0.02)
    x = -L / 2 + 0.3
    while x <= L / 2:
        box(f"merlon{x:.2f}", (0.45, 0.62, 0.42), (x, 0, 2.08), random.choice(stones), bevel=0.03)
        x += 0.8


def broken_column():
    """Ruined fluted column, 1.8 m shaft (the game stretches it): a cracked plinth, a fallen capital chunk, ivy."""
    marble, light, ivy = material("Marble", "#e6e0d0"), material("MarbleLight", "#f0ebde"), material("Ivy", "#5f9a45")
    box("plinth", (0.8, 0.8, 0.2), (0, 0, 0.1), material("Plinth", "#d8d2c0"), bevel=0.025)
    cyl("torus", 0.34, 0.32, 0.08, (0, 0, 0.24), marble, segs=20, bevel=0.02)
    h = 1.8
    bm = bmesh.new()  # fluted shaft with a broken, jagged top
    n, flutes = 32, 16
    rows = []
    random.seed("column")
    for k2 in range(2):
        z = 0.28 if k2 == 0 else None
        row = []
        for j in range(n):
            a = 2 * math.pi * j / n
            r = (0.3 if k2 == 0 else 0.28) - (0.02 if j % 2 else 0)
            zz = z if k2 == 0 else 0.28 + h - 0.15 + 0.15 * math.sin(a * 2 + 0.5) + random.uniform(-0.04, 0.04)
            row.append(bm.verts.new((math.cos(a) * r, math.sin(a) * r, zz)))
        rows.append(row)
    for j in range(n):
        bm.faces.new((rows[0][j], rows[0][(j + 1) % n], rows[1][(j + 1) % n], rows[1][j]))
    bm.faces.new(rows[1])
    bm.faces.new(rows[0][::-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("shaft", bm, [marble]), smooth=25)
    # A fallen chunk of the capital leaning at the foot.
    cyl("chunk", 0.3, 0.26, 0.28, (0.55, -0.4, 0.15), light, segs=16, rot=(0.5, 0.3, 0.2), bevel=0.02)
    box("abacus", (0.5, 0.5, 0.1), (0.62, -0.45, 0.33), light, bevel=0.02, rot=(0.5, 0.3, 0.2))
    tube2("vine", [(0.25, -0.15, 0.3), (0.3, 0.0, 0.7), (0.18, 0.22, 1.05), (-0.12, 0.27, 1.35), (-0.28, 0.05, 1.6)], [0.015] * 5, ivy)
    for i, (x, y, z) in enumerate(((0.3, -0.07, 0.55), (0.27, 0.12, 0.88), (0.02, 0.29, 1.2), (-0.24, 0.18, 1.45), (-0.29, -0.02, 1.62))):
        blob(f"leaf{i}", (0.07, 0.03, 0.05), (x, y, z), ivy, rot=(0, 0.5, i), subdiv=1)


def ship_wheel_stand():
    """The ship wheel's pedestal: a turned post with an iron collar (the wheel is separate, it turns)."""
    wood, iron = material("WoodDark", "#5a3a26"), material("Iron", "#55555c", 0.5, 0.5)
    box("deck", (0.6, 0.6, 0.06), (0, 0, 0.03), wood, bevel=0.01)
    lathe("post", [(0.0, 0.06), (0.17, 0.06), (0.14, 0.15), (0.12, 0.9), (0.16, 1.0), (0.15, 1.08), (0.0, 1.08)], [wood], segs=8)
    cyl("hub", 0.06, 0.06, 0.25, (0, -0.12, 1.2), iron, segs=12, rot=(math.radians(90), 0, 0))
    box("arm", (0.12, 0.25, 0.22), (0, 0.0, 1.13), wood, bevel=0.02)


def ship_wheel():
    """Ship's wheel, centred on its hub, facing -Y: rim, eight spokes with turned handles, a brass boss."""
    wood, dark, brass = material("Wood", "#a0703f"), material("WoodDark", "#5a3a26"), material("Brass", "#e0b84a", 0.35, 0.6)
    pts = [(math.cos(2 * math.pi * i / 24) * 0.42, 0, math.sin(2 * math.pi * i / 24) * 0.42) for i in range(24)]
    tube2("rim", pts, [0.045] * 24, wood, closed=True, res=2)
    pts = [(math.cos(2 * math.pi * i / 24) * 0.33, 0, math.sin(2 * math.pi * i / 24) * 0.33) for i in range(24)]
    tube2("inner", pts, [0.02] * 24, dark, closed=True, res=2)
    for i in range(8):
        a = i * math.pi / 4
        c, s = math.cos(a), math.sin(a)
        tube2(f"spoke{i}", [(c * 0.06, 0, s * 0.06), (c * 0.6, 0, s * 0.6)], [0.022, 0.022], wood)
        lathe(f"handle{i}", [(0.0, 0.0), (0.03, 0.0), (0.04, 0.06), (0.025, 0.1), (0.04, 0.15), (0.0, 0.17)], [dark], segs=8)
        ob = bpy.context.view_layer.objects.active
        ob.location = (c * 0.47, 0, s * 0.47)
        ob.rotation_euler = (0, math.pi / 2 - a, 0)
    cyl("boss", 0.08, 0.08, 0.1, (0, 0, 0), brass, segs=16, rot=(math.radians(90), 0, 0), bevel=0.01)


def boat():
    """Little rowing boat: a planked hull (tinted), thwart seats, oars, a woven reed shelter."""
    hull, inner, wood, reed = material("Hull", "#8a5a3a"), material("Inside", "#c8a06a"), material("WoodDark", "#5a3a26"), material("Reed", "#c9a26e")
    # Hull: lofted cross-sections along Y (bow at -Y is pointed and raised).
    bm = bmesh.new()
    secs = []
    widths = [0.02, 0.22, 0.36, 0.44, 0.47, 0.46, 0.42, 0.35, 0.28]
    lifts = [0.18, 0.1, 0.04, 0.01, 0.0, 0.0, 0.01, 0.03, 0.06]
    rim = []
    for j in range(9):
        y, w, lift = -1.2 + j * 0.3, widths[j], lifts[j]
        depth = 0.32 * (max(w, 0.05) / 0.47) ** 0.5 + 0.02
        rim.append((w, y, 0.42 + lift))
        secs.append([bm.verts.new((-math.cos(math.pi * i / 8) * w, y, 0.42 + lift - math.sin(math.pi * i / 8) * depth)) for i in range(9)])
    for j in range(8):
        for i in range(8):
            bm.faces.new((secs[j][i], secs[j][i + 1], secs[j + 1][i + 1], secs[j + 1][i]))
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.04)
    finish(mesh_object("hull", bm, [hull]), smooth=50)
    pts = [(-w, y, z + 0.01) for w, y, z in rim]
    tube2("gunwaleL", pts, [0.03] * len(pts), wood)
    tube2("gunwaleR", [(-x, y, z) for x, y, z in pts], [0.03] * len(pts), wood)
    box("floor", (0.3, 0.9, 0.03), (0, 0.2, 0.17), inner, bevel=0.005)
    for y in (-0.55, 0.75):
        box(f"thwart{y}", (0.78, 0.16, 0.04), (0, y, 0.36), wood, bevel=0.01)
    # Arched reed shelter over the middle.
    bm = bmesh.new()
    rows = []
    for j in range(5):
        y = -0.3 + j * 0.2
        rows.append([bm.verts.new((math.cos(math.pi * t / 10) * 0.42, y, 0.4 + math.sin(math.pi * t / 10) * 0.4)) for t in range(11)])
    for j in range(4):
        for t in range(10):
            bm.faces.new((rows[j][t], rows[j][t + 1], rows[j + 1][t + 1], rows[j + 1][t]))
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.03)
    finish(mesh_object("shelter", bm, [reed]), smooth=50)
    for y in (-0.3, 0.5):
        pts = [(math.cos(math.pi * t / 8) * 0.43, y, 0.4 + math.sin(math.pi * t / 8) * 0.41) for t in range(9)]
        tube2(f"hoop{y}", pts, [0.02] * 9, wood)
    for s in (-1, 1):
        tube2(f"oar{s}", [(0.35 * s, -0.3, 0.45), (0.75 * s, 0.4, 0.3)], [0.02, 0.02], wood)
        box(f"blade{s}", (0.1, 0.3, 0.02), (0.8 * s, 0.52, 0.28), wood, bevel=0.008, rot=(0.2, 0, -0.5 * s))


def tiki_hut():
    """Beach tiki bar: bamboo poles, shaggy palm-thatch roof, a bar with a carved tiki face, stools aside."""
    bamboo, thatch, thatch2, wood = material("Bamboo", "#8a6a44"), material("Thatch", "#c9a95e"), material("ThatchDark", "#a88a42"), material("Wood", "#a0703f")
    carve, tiki_eye = material("Carve", "#6b4a33"), material("Eye", "#ffd36e")
    for x in (-0.9, 0.9):
        for y in (-0.9, 0.9):
            cyl(f"pole{x}{y}", 0.07, 0.075, 1.95, (x, y, 0.97), bamboo, segs=8)
            for z in (0.45, 1.0, 1.55):
                ring(f"node{x}{y}{z}", 0.075, z, 0.012, carve, segs=10).location = (x, y, 0)
    # Four-sided thatched roof in two shaggy layers.
    for layer, (r, z0, z1, m) in enumerate(((1.85, 1.85, 3.0, thatch), (1.45, 2.25, 3.05, thatch2))):
        cyl(f"roof{layer}", r, 0.05, z1 - z0, (0, 0, (z0 + z1) / 2), m, segs=4, rot=(0, 0, math.radians(45)), bevel=0.02)
    for i in range(24):  # fringe
        a = i / 24 * 2 * math.pi
        side = max(abs(math.cos(a)), abs(math.sin(a)))
        x, y = math.cos(a) / side * 1.3, math.sin(a) / side * 1.3
        box(f"fringe{i}", (0.28, 0.04, 0.22), (x, y, 1.8), thatch2, bevel=0.01, rot=(0, 0, a + math.pi / 2))
    box("bar", (1.4, 0.6, 0.8), (0, -0.5, 0.4), bamboo, bevel=0.03)
    for i in range(7):
        cyl(f"slat{i}", 0.045, 0.045, 0.78, (-0.6 + i * 0.2, -0.81, 0.4), wood, segs=8)
    box("bartop", (1.55, 0.7, 0.07), (0, -0.5, 0.83), wood, bevel=0.02)
    # Tiki face on the front.
    box("tiki", (0.3, 0.06, 0.4), (0, -0.86, 0.45), carve, bevel=0.03)
    for s in (-1, 1):
        blob(f"eye{s}", (0.04, 0.02, 0.03), (0.07 * s, -0.9, 0.52), tiki_eye, subdiv=1)
    box("mouth", (0.18, 0.02, 0.04), (0, -0.9, 0.36), tiki_eye, bevel=0.008)


def windmill():
    """Windmill tower: whitewashed stone with a door and windows, a shingled cap (the sails are separate, they turn)."""
    wall, cap, wood, window, stone = material("Wall", "#efe6d2"), material("Cap", "#b5553f"), material("WoodDark", "#5a3a26"), material("Window", "#9fc4e8"), material("Stone", "#9a9aa2")
    cyl("base", 1.18, 1.18, 0.3, (0, 0, 0.15), stone, segs=16, bevel=0.03)
    cyl("tower", 1.1, 0.7, 3.8, (0, 0, 2.2), wall, segs=16, bevel=0.02)
    ring("band", 0.86, 2.9, 0.04, wood, segs=24)
    cyl("cap", 1.0, 0.05, 1.2, (0, 0, 4.7), cap, segs=16, bevel=0.02)
    ring("eave", 0.98, 4.12, 0.05, wood, segs=24)
    box("door", (0.55, 0.1, 0.95), (0, -1.06, 0.78), wood, bevel=0.02)
    cyl("doorarch", 0.275, 0.275, 0.1, (0, -1.06, 1.25), wood, segs=12, rot=(math.radians(90), 0, 0))
    for i, (a, z) in enumerate(((math.radians(240), 2.2), (math.radians(300), 2.5), (math.radians(90), 2.0))):
        r = 1.1 - (z - 0.3) / 3.8 * 0.4
        box(f"window{i}", (0.3, 0.08, 0.38), (math.cos(a) * r, math.sin(a) * r, z), window, bevel=0.01, rot=(0, 0, a + math.pi / 2))
        box(f"wframe{i}", (0.36, 0.06, 0.44), (math.cos(a) * (r - 0.02), math.sin(a) * (r - 0.02), z), wood, bevel=0.01, rot=(0, 0, a + math.pi / 2))
    cyl("axle", 0.12, 0.12, 0.5, (0, -0.95, 3.8), wood, segs=10, rot=(math.radians(90), 0, 0))


def windmill_sails():
    """Four lattice sails around the hub at the origin, in the X-Z plane (they spin about Y)."""
    wood, cloth = material("Wood", "#a0703f"), material("Sail", "#f4ecd8")
    cyl("hub", 0.18, 0.18, 0.16, (0, 0, 0), wood, segs=12, rot=(math.radians(90), 0, 0), bevel=0.02)
    for i in range(4):
        a = i * math.pi / 2
        c, s = math.cos(a), math.sin(a)
        rot = (0, -a + math.pi / 2, 0)
        box(f"stock{i}", (0.08, 0.05, 2.5), (c * 1.3, 0, s * 1.3), wood, bevel=0.01, rot=rot)
        # The sail sits to one side of the stock; a lattice of bars over it.
        ox, oz = -s * 0.34, c * 0.34
        box(f"sail{i}", (0.58, 0.02, 1.9), (c * 1.5 + ox, 0.03, s * 1.5 + oz), cloth, bevel=0.005, rot=rot)
        for t in range(5):
            d = 0.7 + t * 0.4
            box(f"bar{i}_{t}", (0.62, 0.03, 0.03), (c * d + ox, -0.01, s * d + oz), wood, bevel=0.004, rot=rot)
        box(f"edge{i}", (0.03, 0.03, 1.9), (c * 1.5 + ox * 2, -0.01, s * 1.5 + oz * 2), wood, bevel=0.004, rot=rot)


def sundial():
    """Garden sundial: a stone pedestal, a brass dial with hour marks, a triangular gnomon."""
    stone, brass, mark = material("Stone", "#e6e0d0"), material("Brass", "#e0b84a", 0.35, 0.6), material("Mark", "#6b4a33")
    lathe("pedestal", [(0.0, 0.0), (0.55, 0.0), (0.55, 0.1), (0.42, 0.18), (0.32, 0.3), (0.28, 0.6), (0.36, 0.78), (0.52, 0.84), (0.52, 0.9), (0.0, 0.9)],
          [stone], segs=20)
    cyl("dial", 0.58, 0.58, 0.05, (0, 0, 0.925), brass, segs=32, bevel=0.01)
    for i in range(12):
        a = i / 12 * 2 * math.pi
        box(f"hour{i}", (0.1 if i % 3 == 0 else 0.06, 0.02, 0.01), (math.cos(a) * 0.46, math.sin(a) * 0.46, 0.953), mark, bevel=0, rot=(0, 0, a))
    prism("gnomon", [(-0.3, 0), (0.25, 0), (-0.3, 0.32)], 0.03, (0, 0, 0.95), brass, rot=(0, 0, math.radians(90)), bevel=0.005)


def garden_arch():
    """Rose arch: white lattice arch with crossbars, climbing leaves and flowers (tinted)."""
    white, leaf, flower = material("Frame", "#f4f4f4"), material("Leaf", "#5f9a45"), material("Flower", "#ff9ec4")
    for y in (-0.2, 0.2):
        pts = [(-1.1, y, 0.0), (-1.1, y, 1.3)] + [(-math.cos(math.pi * t / 8) * 1.1, y, 1.3 + math.sin(math.pi * t / 8) * 1.1) for t in range(1, 8)] + [(1.1, y, 1.3), (1.1, y, 0.0)]
        tube2(f"rail{y}", pts, [0.045] * len(pts), white)
    for i in range(11):  # rungs across the two rails
        if i < 3 or i > 7:
            x, z = (-1.1 if i < 3 else 1.1), 0.3 + (i if i < 3 else 10 - i) * 0.45
        else:
            a = math.pi * (i - 2) / 6
            x, z = -math.cos(a) * 1.1, 1.3 + math.sin(a) * 1.1
        cyl(f"rung{i}", 0.025, 0.025, 0.42, (x, 0, z), white, segs=6, rot=(math.radians(90), 0, 0))
    random.seed("roses")
    for i in range(34):
        t = random.uniform(0, 1)
        if t < 0.25:
            x, z = -1.1, t / 0.25 * 1.3
        elif t > 0.75:
            x, z = 1.1, (1 - t) / 0.25 * 1.3
        else:
            a = math.pi * (t - 0.25) / 0.5
            x, z = -math.cos(a) * 1.1, 1.3 + math.sin(a) * 1.1
        y = random.uniform(-0.25, 0.25)
        if i % 3 == 0:
            blob(f"flower{i}", (0.09, 0.09, 0.09), (x, y, z + 0.02), flower, subdiv=1)
        else:
            blob(f"leaf{i}", (0.1, 0.06, 0.04), (x + random.uniform(-0.06, 0.06), y, z), leaf, rot=(random.uniform(0, 3), 0, random.uniform(0, 3)), subdiv=1)


def loom():
    """Weaving loom: four posts, cloth and warp beams, glowing red warp threads (the red thread), a woven cloth, a bench."""
    wood, dark, thread = material("Wood", "#a0703f"), material("WoodDark", "#5a3a26"), material("Thread", "#e0303a")
    for x in (-0.8, 0.8):
        for y in (-0.5, 0.5):
            box(f"post{x}{y}", (0.1, 0.1, 1.6), (x, y, 0.8), wood, bevel=0.012)
        box(f"side{x}", (0.08, 1.1, 0.08), (x, 0, 1.5), wood, bevel=0.01)
        box(f"low{x}", (0.08, 1.1, 0.08), (x, 0, 0.3), wood, bevel=0.01)
    for y in (-0.5, 0.5):
        cyl(f"beam{y}", 0.06, 0.06, 1.7, (0, y, 1.2), dark, segs=12, rot=(0, math.radians(90), 0))
    for i in range(14):
        cyl(f"warp{i}", 0.008, 0.008, 1.0, (-0.65 + i * 0.1, 0, 1.2), thread, segs=4, rot=(math.radians(90), 0, 0))
    box("cloth", (1.36, 0.5, 0.02), (0, -0.22, 1.21), thread, bevel=0.004)
    box("heddle", (1.5, 0.04, 0.3), (0, 0.15, 1.3), dark, bevel=0.01)
    box("bench", (1.2, 0.4, 0.06), (0, -0.9, 0.6), wood, bevel=0.012)
    for x in (-0.5, 0.5):
        box(f"benchleg{x}", (0.06, 0.35, 0.57), (x, -0.9, 0.29), wood, bevel=0.01)
    blob("shuttle", (0.12, 0.03, 0.025), (0.2, -0.32, 1.24), dark, subdiv=1)


def bamboo_fence():
    """Bamboo fence, 3 m (the game stretches it): canes with nodes, two dark cross rails, rope ties."""
    random.seed("bamboo")
    cane, node, rail, rope = material("Bamboo", "#a8b86a"), material("Node", "#8a9a50"), material("Rail", "#5a3a26"), material("Rope", "#c8a874")
    L = 3.0
    x = -L / 2
    i = 0
    while x <= L / 2 + 0.01:
        h = 1.6 + random.uniform(-0.05, 0.05)
        cyl(f"cane{i}", 0.065, 0.07, h, (x, 0, h / 2), cane, segs=8)
        cyl(f"cut{i}", 0.067, 0.04, 0.04, (x, 0, h + 0.02), node, segs=8)
        for z in (0.55, 1.05):
            cyl(f"node{i}_{z}", 0.075, 0.075, 0.025, (x, 0, z + random.uniform(-0.05, 0.05)), node, segs=8)
        x += 0.16
        i += 1
    for z in (0.4, 1.2):
        cyl(f"rail{z}", 0.04, 0.04, L + 0.2, (0, 0.1, z), rail, segs=8, rot=(0, math.radians(90), 0))
        for k2 in range(5):
            ring(f"tie{z}_{k2}", 0.06, 0, 0.012, rope, segs=8)
            ob = bpy.context.view_layer.objects.active
            ob.location, ob.rotation_euler = (-1.2 + k2 * 0.6, 0.06, z), (0, math.radians(90), 0)



# ---------------------------------------------------------------- landmarks

def cone_tower(prefix, x, y, h, r, wall, roof, trim, window, flag=None):
    """Round castle tower: wall, corbelled ring, a pointed roof with a finial, slit windows."""
    cyl(f"{prefix}wall", r, r * 1.05, h, (x, y, h / 2), wall, segs=16, bevel=0.02)
    cyl(f"{prefix}corbel", r * 1.18, r, 0.18, (x, y, h - 0.05), trim, segs=16, bevel=0.015)
    cyl(f"{prefix}roof", r * 1.3, 0.0, 1.25, (x, y, h + 0.6), roof, segs=16)
    blob(f"{prefix}finial", (0.06, 0.06, 0.06), (x, y, h + 1.27), trim, subdiv=1)
    for i, z in enumerate((h * 0.45, h * 0.75)):
        a = math.radians(-90 + (i * 30 - 15))
        box(f"{prefix}slit{i}", (0.1, 0.06, 0.28), (x + math.cos(a) * r, y + math.sin(a) * r, z), window, bevel=0.01, rot=(0, 0, a + math.pi / 2))
    if flag:
        cyl(f"{prefix}pole", 0.015, 0.015, 0.5, (x, y, h + 1.5), trim, segs=6)
        prism(f"{prefix}flag", [(0, 0), (0.35, 0.09), (0, 0.18)], 0.01, (x + 0.015, y, h + 1.55), flag, bevel=0)


def castle():
    """Fairy-tale castle: crenellated hall with an arched gate and lit windows, a tall keep, four round towers with flags."""
    wall, roof, trim, window = material("Wall", "#eeeae2"), material("Roof", "#4f6fa8"), material("Trim", "#cfc6b8"), material("Window", "#6f8fb8")
    gate, flag, gold = material("Gate", "#5a3a26"), material("Flag", "#e8483f"), material("Gold", "#e0b84a", 0.4, 0.4)
    box("hall", (3.2, 2.0, 1.8), (0, 0, 0.9), wall, bevel=0.02)
    x = -1.45
    while x <= 1.5:
        for y in (-1.0, 1.0):
            box(f"merlon{x:.2f}{y}", (0.2, 0.12, 0.22), (x, y * 0.98, 1.9), wall, bevel=0.015)
        x += 0.36
    box("parapet", (3.26, 2.06, 0.08), (0, 0, 1.79), trim, bevel=0.015)
    box("keep", (1.4, 1.4, 3.2), (0.2, 0.2, 1.6), wall, bevel=0.02)
    cyl("keeproof", 1.15, 0.0, 1.4, (0.2, 0.2, 3.9), roof, segs=4, rot=(0, 0, math.radians(45)))
    box("keepband", (1.48, 1.48, 0.1), (0.2, 0.2, 3.16), trim, bevel=0.015)
    for i in range(3):
        box(f"keepwin{i}", (0.22, 0.06, 0.36), (-0.25 + i * 0.45, -0.51, 2.6), window, bevel=0.02)
    # Gate: an arched opening with a wooden door and a stone frame.
    box("gateframe", (0.9, 0.08, 1.05), (0, -1.02, 0.52), trim, bevel=0.02)
    cyl("gatearchframe", 0.45, 0.45, 0.08, (0, -1.02, 1.05), trim, segs=16, rot=(math.radians(90), 0, 0))
    box("gate", (0.7, 0.06, 0.95), (0, -1.06, 0.48), gate, bevel=0.01)
    cyl("gatearch", 0.35, 0.35, 0.06, (0, -1.06, 0.95), gate, segs=16, rot=(math.radians(90), 0, 0))
    for i in range(5):
        x = -1.0 + i * 0.5
        if abs(x) < 0.4:
            continue
        box(f"win{i}", (0.25, 0.05, 0.4), (x, -1.01, 1.1), window, bevel=0.01)
        cyl(f"winarch{i}", 0.125, 0.125, 0.05, (x, -1.01, 1.3), window, segs=10, rot=(math.radians(90), 0, 0))
    for i, (tx, ty, h) in enumerate(((-1.6, -0.9, 2.6), (1.6, -0.9, 2.2), (-1.5, 0.9, 3.4), (1.4, 1.0, 2.8))):
        cone_tower(f"t{i}", tx, ty, h, 0.44, wall, roof, gold if i % 2 else trim, window, flag)


def pyramid():
    """Stepped sandstone pyramid with a gold capstone and an entrance, plus a little sphinx."""
    sand, sand2, gold, dark = material("Sand", "#d9aa62"), material("SandLight", "#e6bd78"), material("Gold", "#f0d58a", 0.35, 0.6), material("Dark", "#4a3424")
    blue = material("Nemes", "#3f6fa8")
    steps = 9
    for i in range(steps):
        w = 4.2 * (1 - i / steps)
        box(f"step{i}", (w, w, 3.0 / steps + 0.01), (0, 0, (i + 0.5) * 3.0 / steps), sand if i % 2 else sand2, bevel=0.03)
    cyl("cap", 0.55, 0.0, 0.5, (0, 0, 3.25), gold, segs=4, rot=(0, 0, math.radians(45)))
    box("doorway", (0.5, 0.4, 0.7), (0, -1.75, 0.95), dark, bevel=0.01)
    box("lintel", (0.8, 0.5, 0.14), (0, -1.75, 1.36), sand2, bevel=0.02)
    # Sphinx at the front right, facing -Y.
    sx, sy = 2.8, -2.0
    box("sphinxbody", (0.6, 1.5, 0.45), (sx, sy + 0.1, 0.25), sand, bevel=0.08, segments=3)
    for s in (-1, 1):
        box(f"paw{s}", (0.16, 0.5, 0.14), (sx + 0.2 * s, sy - 0.75, 0.07), sand, bevel=0.05, segments=3)
    box("chest", (0.5, 0.4, 0.55), (sx, sy - 0.45, 0.55), sand, bevel=0.08, segments=3)
    blob("head", (0.2, 0.2, 0.24), (sx, sy - 0.55, 0.98), sand2)
    prism("nemes", [(-0.3, 0), (0.3, 0), (0.18, 0.45), (-0.18, 0.45)], 0.25, (sx, sy - 0.5, 0.7), blue, rot=(0, 0, 0), bevel=0.02)
    box("nemesstripe", (0.62, 0.27, 0.04), (sx, sy - 0.5, 0.85), gold, bevel=0.005)


def temple():
    """Khmer-style temple: three terraces with stairs, five lotus-bud towers with stacked tiers and carved bands."""
    stone, light, dark, moss = material("Stone", "#a79c86"), material("StoneLight", "#bdb29a"), material("StoneDark", "#8a806c"), material("Moss", "#6f8a4a")
    for i in range(3):
        w = 3.6 - i * 0.9
        box(f"terrace{i}", (w, w, 0.5), (0, 0, 0.25 + i * 0.5), stone, bevel=0.03)
        box(f"cornice{i}", (w + 0.08, w + 0.08, 0.08), (0, 0, 0.5 + i * 0.5), light, bevel=0.015)
    for i in range(6):  # front stairs
        box(f"stair{i}", (0.7, 0.18, 0.25), (0, -1.8 + i * 0.22, 0.125 + i * 0.25), light, bevel=0.01)

    def tower(prefix, x, y, h):
        tiers = 5
        for t in range(tiers):
            r = 0.5 - t * 0.075
            z0 = 1.5 + t * h / tiers
            cyl(f"{prefix}tier{t}", r, r * 0.88, h / tiers, (x, y, z0 + h / tiers / 2), stone if t % 2 == 0 else light, segs=8,
                rot=(0, 0, math.radians(22.5)))
            ring(f"{prefix}band{t}", r * 0.95, z0 + h / tiers, 0.025, dark, segs=8)
        cyl(f"{prefix}bud", 0.16, 0.0, 0.55, (x, y, 1.5 + h + 0.27), light, segs=8)
        box(f"{prefix}niche", (0.22, 0.06, 0.34), (x, y - 0.48, 1.75), dark, bevel=0.01)

    tower("c", 0, 0, 2.6)
    for i, (x, y) in enumerate(((-1.1, -1.1), (1.1, -1.1), (-1.1, 1.1), (1.1, 1.1))):
        tower(f"t{i}", x, y, 1.6)
    random.seed("temple")
    for i in range(10):
        a = random.uniform(0, 2 * math.pi)
        blob(f"moss{i}", (0.18, 0.12, 0.05), (math.cos(a) * 1.7, math.sin(a) * 1.7, 0.47), moss, subdiv=1)


def train_car():
    """Star-rail style passenger car: lavender body, gold trim, a rounded blue roof, lit windows, bogies on a track."""
    body, trim, roof, window = material("Body", "#e8e4ef"), material("Trim", "#e0b84a", 0.4, 0.4), material("Roof", "#9fb0d8"), material("Window", "#ffe6a0")
    iron, wood, rail, door = material("Iron", "#333338", 0.5, 0.5), material("Sleeper", "#5a3a26"), material("Rail", "#777780", 0.4, 0.6), material("Door", "#c9c2d8")
    for y in (-0.55, 0.55):
        box(f"rail{y}", (7.0, 0.08, 0.06), (0, y, 0.08), rail, bevel=0.01)
    x = -3.2
    while x <= 3.25:
        box(f"sleeper{x:.1f}", (0.2, 1.5, 0.05), (x, 0, 0.025), wood, bevel=0.008)
        x += 0.6
    box("body", (4.2, 1.5, 1.4), (0, 0, 1.25), body, bevel=0.06, segments=3)
    box("skirt", (4.25, 1.55, 0.25), (0, 0, 0.55), trim, bevel=0.03)
    box("beltline", (4.24, 1.54, 0.06), (0, 0, 1.62), trim, bevel=0.01)
    bm = bmesh.new()  # rounded roof: a half cylinder along X
    rows = []
    for xx in (-2.15, 2.15):
        rows.append([bm.verts.new((xx, math.cos(math.pi * t / 12) * 0.8, 1.9 + math.sin(math.pi * t / 12) * 0.42)) for t in range(13)])
    for t in range(12):
        bm.faces.new((rows[0][t], rows[0][t + 1], rows[1][t + 1], rows[1][t]))
    bm.faces.new(rows[0])
    bm.faces.new(rows[1][::-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("roof", bm, [roof]), smooth=40)
    box("roofbase", (4.3, 1.64, 0.06), (0, 0, 1.93), trim, bevel=0.01)
    for i in range(5):
        for s in (-1, 1):
            x = -1.6 + i * 0.8
            if i == 2:
                box(f"door{s}", (0.5, 0.04, 1.0), (x, s * 0.76, 1.12), door, bevel=0.02)
                box(f"doorwin{s}", (0.3, 0.02, 0.35), (x, s * 0.78, 1.38), window, bevel=0.01)
                continue
            box(f"win{i}{s}", (0.55, 0.03, 0.45), (x, s * 0.76, 1.3), window, bevel=0.04, segments=3)
    for x in (-1.6, 1.6):
        box(f"bogie{x}", (1.0, 1.2, 0.2), (x, 0, 0.35), iron, bevel=0.02)
        for dx in (-0.3, 0.3):
            for s in (-1, 1):
                cyl(f"wheel{x}{dx}{s}", 0.22, 0.22, 0.08, (x + dx, s * 0.55, 0.3), iron, segs=16, rot=(math.radians(90), 0, 0), bevel=0.01)
    for s in (-1, 1):
        box(f"buffer{s}", (0.2, 1.0, 0.2), (s * 2.2, 0, 0.6), iron, bevel=0.03)


def turtle():
    """Giant sea turtle: a domed shell with hexagonal scutes and a rim, flippers, a head with eyes."""
    shell, scute, skin, eye, belly = material("Shell", "#4f8f5a"), material("Scute", "#6fae6a"), material("Skin", "#8fbf7a"), material("Eye", "#1a1a22"), material("Belly", "#e6d9a8")
    blob("shell", (1.3, 1.55, 0.6), (0, 0, 0.32), shell)
    blob("belly", (1.25, 1.5, 0.18), (0, 0, 0.22), belly)
    ring("rim", 1.0, 0.0, 0.07, scute, segs=24).scale = (1.27, 1.5, 1)
    bpy.context.view_layer.objects.active.location.z = 0.33
    random.seed("scutes")
    for i, (x, y) in enumerate(((0, 0), (0, 0.65), (0, -0.65), (0.62, 0.32), (-0.62, 0.32), (0.62, -0.32), (-0.62, -0.32))):
        z = 0.32 + 0.6 * math.sqrt(max(0.05, 1 - (x / 1.3) ** 2 - (y / 1.55) ** 2))
        cyl(f"scute{i}", 0.3, 0.28, 0.06, (x, y, z - 0.03), scute, segs=6, rot=(-y * 0.45, x * 0.5, 0), bevel=0.02)
    blob("neck", (0.25, 0.4, 0.2), (0, -1.45, 0.32), skin)
    blob("head", (0.38, 0.42, 0.32), (0, -1.75, 0.38), skin)
    for s in (-1, 1):
        blob(f"eye{s}", (0.05, 0.05, 0.06), (0.24 * s, -1.95, 0.48), eye, subdiv=1)
        blob(f"fflip{s}", (0.55, 0.22, 0.08), (1.25 * s, -0.75, 0.15), skin, rot=(0, 0.1 * s, -0.5 * s))
        blob(f"bflip{s}", (0.35, 0.2, 0.07), (1.0 * s, 1.1, 0.12), skin, rot=(0, 0, 0.6 * s))
    blob("tail", (0.1, 0.25, 0.07), (0, 1.6, 0.18), skin, subdiv=1)


def airplane():
    """Little biplane, centred on the fuselage, nose to -Y: two wings with struts, tail fin, wheels, a cowl (the propeller is code)."""
    red, yellow, dark, glass, white = material("Body", "#e8483f"), material("Wing", "#f4d35e"), material("Dark", "#333338"), material("Glass", "#9fd8ff"), material("White", "#ffffff")
    lathe("fuselage", [(0.0, -1.3), (0.3, -1.3), (0.36, -1.0), (0.36, -0.2), (0.3, 0.4), (0.16, 1.1), (0.05, 1.3), (0.0, 1.3)], [red], segs=16)
    ob = bpy.context.view_layer.objects.active
    ob.rotation_euler = (math.radians(-90), 0, 0)
    cyl("cowl", 0.36, 0.33, 0.2, (0, -1.22, 0), dark, segs=16, rot=(math.radians(90), 0, 0), bevel=0.01)
    blob("spinner", (0.1, 0.12, 0.1), (0, -1.36, 0), white, subdiv=1)
    for z in (-0.12, 0.52):
        box(f"wing{z}", (3.4, 0.7, 0.07), (0, -0.25, z), yellow, bevel=0.03, segments=3)
    for s in (-1, 1):
        for dy in (-0.45, -0.05):
            cyl(f"strut{s}{dy}", 0.02, 0.02, 0.62, (1.2 * s, dy, 0.2), dark, segs=6)
        box(f"stripe{s}", (0.25, 0.71, 0.075), (1.3 * s, -0.25, 0.52), red, bevel=0.005)
    for s in (-1, 1):
        cyl(f"cabane{s}", 0.02, 0.02, 0.32, (0.25 * s, -0.4, 0.36), dark, segs=6)
    box("tailplane", (1.2, 0.4, 0.05), (0, 1.15, 0.05), yellow, bevel=0.02)
    prism("fin", [(-0.2, 0), (0.25, 0), (0.2, 0.5), (0.0, 0.5)], 0.05, (0, 1.1, 0.05), red, rot=(0, 0, math.radians(90)), bevel=0.01)
    blob("cockpit", (0.2, 0.25, 0.12), (0, 0.15, 0.34), glass, subdiv=1)
    for s in (-1, 1):
        tube2(f"gear{s}", [(0.15 * s, -0.6, -0.25), (0.28 * s, -0.65, -0.42)], [0.02, 0.02], dark)
        cyl(f"tyre{s}", 0.12, 0.12, 0.07, (0.31 * s, -0.65, -0.45), dark, segs=16, rot=(0, math.radians(90), 0), bevel=0.02)


def eiffel():
    """Iron lattice tower: four splayed legs with arches, two platforms, a tapering lattice spire, a beacon."""
    iron, light, beacon = material("Iron", "#6b5a4a"), material("IronLight", "#8a7660"), material("Beacon", "#ffd58a")
    top = 2.4
    for sx in (-1, 1):
        for sy in (-1, 1):
            tube2(f"leg{sx}{sy}", [(sx * 1.05, sy * 1.05, 0.0), (sx * 0.8, sy * 0.8, 0.9), (sx * 0.6, sy * 0.6, top)], [0.1, 0.085, 0.07], iron)
            tube2(f"legin{sx}{sy}", [(sx * 0.82, sy * 1.05, 0.0), (sx * 0.65, sy * 0.85, 0.9), (sx * 0.5, sy * 0.6, top)], [0.04, 0.035, 0.03], light)
    for axis in (0, 1):  # arches between the legs
        for s in (-1, 1):
            pts = []
            for t in range(9):
                u = -1 + t / 4
                pts.append(((u * 0.9, s * 0.95, 0.35 + (1 - u * u) * 0.55)) if axis == 0 else (s * 0.95, u * 0.9, 0.35 + (1 - u * u) * 0.55))
            tube2(f"arch{axis}{s}", pts, [0.04] * 9, light)
    box("deck1", (1.5, 1.5, 0.14), (0, 0, top), iron, bevel=0.02)
    for i in range(4):
        a = i * math.pi / 2
        box(f"rail1_{i}", (1.5, 0.03, 0.12), (math.cos(a) * 0.74, math.sin(a) * 0.74, top + 0.13), light, bevel=0.005, rot=(0, 0, a + math.pi / 2))
    # Upper lattice spire: four corner members converging, with cross ties.
    for sx in (-1, 1):
        for sy in (-1, 1):
            tube2(f"spire{sx}{sy}", [(sx * 0.45, sy * 0.45, top), (sx * 0.25, sy * 0.25, 3.6), (sx * 0.08, sy * 0.08, 5.4)], [0.06, 0.05, 0.035], iron)
    for i, z in enumerate((2.8, 3.3, 3.9, 4.5, 5.0)):
        w = 0.45 - (z - top) / (5.4 - top) * 0.37
        ring(f"tie{i}", w * 1.35, z, 0.025, light, segs=4).rotation_euler = (0, 0, math.radians(45))
    box("deck2", (0.7, 0.7, 0.1), (0, 0, 3.9), iron, bevel=0.015)
    box("deck3", (0.32, 0.32, 0.12), (0, 0, 5.42), iron, bevel=0.015)
    cyl("mast", 0.03, 0.06, 0.9, (0, 0, 5.9), iron, segs=6)
    blob("beacon", (0.1, 0.1, 0.1), (0, 0, 6.38), beacon, subdiv=1)


def coral():
    """Coral cluster: branching staghorn, a brain coral, fan coral and tube sponges in reef colours."""
    random.seed("coral")
    pink, orange, purple, teal, rock = (material("Pink", "#ff7e8a"), material("Orange", "#ffb05a"), material("Purple", "#b58cff"),
                                         material("Teal", "#5fd3c8"), material("Rock", "#c8b89a"))
    blob("rock", (0.45, 0.4, 0.12), (0, 0, 0.05), rock)

    def branch(name, p, d, length, r, depth):
        end = (p[0] + d[0] * length, p[1] + d[1] * length, p[2] + d[2] * length)
        tube2(name, [p, ((p[0] + end[0]) / 2, (p[1] + end[1]) / 2, (p[2] + end[2]) / 2), end], [r, r * 0.85, r * 0.7], pink)
        if depth:
            for k2, side in enumerate((-1, 1)):
                nd = (d[0] + side * 0.5 + random.uniform(-0.2, 0.2), d[1] + random.uniform(-0.4, 0.4), d[2])
                n = math.sqrt(sum(c * c for c in nd))
                branch(f"{name}{k2}", end, tuple(c / n for c in nd), length * 0.7, r * 0.7, depth - 1)
        else:
            blob(f"{name}tip", (r * 0.9, r * 0.9, r * 0.9), end, pink, subdiv=1)

    branch("stag", (-0.15, 0.05, 0.1), (0.0, 0.0, 1.0), 0.25, 0.05, 3)
    blob("brain", (0.2, 0.2, 0.14), (0.25, -0.15, 0.12), orange)
    for i in range(5):
        ring(f"groove{i}", 0.06 + i * 0.03, 0.2 + 0.05 - i * 0.012, 0.008, material(f"Groove{i}", "#e8954a"), segs=12).location = (0.25, -0.15, 0)
    prism("fan", [(-0.15, 0), (0.15, 0), (0.18, 0.22), (0.07, 0.34), (-0.07, 0.34), (-0.18, 0.22)], 0.02, (0.1, 0.22, 0.08), purple,
          rot=(0, 0, 0.3), bevel=0.005)
    for i, (x, y, h) in enumerate(((-0.3, -0.25, 0.35), (-0.22, -0.32, 0.25), (-0.38, -0.15, 0.2))):
        cyl(f"tube{i}", 0.05, 0.06, h, (x, y, 0.05 + h / 2), teal, segs=10)
        cyl(f"tubeopen{i}", 0.035, 0.035, 0.01, (x, y, 0.05 + h + 0.001), material(f"TubeIn{i}", "#2f8f88"), segs=10)


def karst():
    """Limestone karst pillar, 3 m (the game stretches it): eroded tiers, ledges with shrubs, a leafy crown."""
    random.seed("karst")
    rock, rock2, leaf, leaf2 = material("Rock", "#8f9a92"), material("RockDark", "#7a857e"), material("Leaf", "#5f9a55"), material("LeafLight", "#7fb86a")
    h = 3.0
    bm = bmesh.new()
    n, rows_n = 10, 7
    rows = []
    for j in range(rows_n):
        t = j / (rows_n - 1)
        base = 0.8 - 0.3 * t
        rows.append([bm.verts.new((math.cos(2 * math.pi * i / n) * base * random.uniform(0.85, 1.1),
                                   math.sin(2 * math.pi * i / n) * base * random.uniform(0.85, 1.1), t * h)) for i in range(n)])
    for j in range(rows_n - 1):
        for i in range(n):
            bm.faces.new((rows[j][i], rows[j][(i + 1) % n], rows[j + 1][(i + 1) % n], rows[j + 1][i]))
    bm.faces.new(rows[-1])
    bm.faces.new(rows[0][::-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("pillar", bm, [rock]), smooth=50)
    for i in range(4):
        z = 0.5 + i * 0.6
        a = random.uniform(0, 2 * math.pi)
        r = 0.8 - 0.3 * z / h
        blob(f"ledge{i}", (0.25, 0.18, 0.06), (math.cos(a) * r, math.sin(a) * r, z), rock2, subdiv=1)
        blob(f"shrub{i}", (0.16, 0.14, 0.1), (math.cos(a) * r, math.sin(a) * r, z + 0.09), leaf2, subdiv=1)
    for i in range(6):
        a = i / 6 * 2 * math.pi
        blob(f"crown{i}", (0.38, 0.38, 0.26), (math.cos(a) * 0.35, math.sin(a) * 0.35, h + 0.05), leaf if i % 2 else leaf2)
    blob("crowntop", (0.45, 0.45, 0.32), (0, 0, h + 0.25), leaf)



# ---------------------------------------------------------------- mountains, machines and stages

def fuji():
    """Mount Fuji: concave lathed slopes with ridges, a snow cap with dripping edges, a flat crater rim."""
    random.seed("fuji")
    rock, rock2, snow = material("Rock", "#5a6f9a"), material("RockDark", "#4a5d86"), material("Snow", "#ffffff")
    n = 32
    prof = [(3.6, 0.0), (3.0, 0.35), (2.3, 0.9), (1.7, 1.55), (1.2, 2.3), (0.8, 3.05), (0.5, 3.65), (0.42, 3.8)]
    bm = bmesh.new()
    rows = [[bm.verts.new((math.cos(2 * math.pi * j / n) * r * (1 + (0.04 * math.sin(j * 1.7) if 0 < i < len(prof) - 1 else 0)),
                           math.sin(2 * math.pi * j / n) * r * (1 + (0.04 * math.sin(j * 1.7) if 0 < i < len(prof) - 1 else 0)), z))
             for j in range(n)] for i, (r, z) in enumerate(prof)]
    for i in range(len(rows) - 1):
        for j in range(n):
            bm.faces.new((rows[i][j], rows[i][(j + 1) % n], rows[i + 1][(j + 1) % n], rows[i + 1][j]))
    bm.faces.new(rows[0][::-1])
    bm.faces.new(rows[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("mountain", bm, [rock]), smooth=50)
    # Snow cap: a shell over the top, its lower edge dripping down the ridges.
    bm = bmesh.new()
    top = [bm.verts.new((math.cos(2 * math.pi * j / n) * 0.46, math.sin(2 * math.pi * j / n) * 0.46, 3.83)) for j in range(n)]
    mid = [bm.verts.new((math.cos(2 * math.pi * j / n) * 1.05, math.sin(2 * math.pi * j / n) * 1.05, 2.7)) for j in range(n)]
    low = []
    for j in range(n):
        drip = random.choice((0.0, 0.25, 0.5, 0.85)) if j % 2 == 0 else 0.1
        z = 2.35 - drip
        r = 0.8 + (3.8 - z) / 3.8 * 2.8 * 0.43 + 0.04
        low.append(bm.verts.new((math.cos(2 * math.pi * j / n) * r, math.sin(2 * math.pi * j / n) * r, z)))
    for a, b in ((top, mid), (mid, low)):
        for j in range(n):
            bm.faces.new((a[j], b[j], b[(j + 1) % n], a[(j + 1) % n]))
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.05)
    finish(mesh_object("snowcap", bm, [snow]), smooth=45)
    cyl("crater", 0.38, 0.3, 0.06, (0, 0, 3.83), rock2, segs=16)
    for i in range(10):  # rocky ridges down the slopes
        a = i / 10 * 2 * math.pi + 0.2
        tube2(f"ridge{i}", [(math.cos(a) * 3.2, math.sin(a) * 3.2, 0.2), (math.cos(a) * 2.2, math.sin(a) * 2.2, 1.0),
                            (math.cos(a) * 1.5, math.sin(a) * 1.5, 1.9)], [0.12, 0.09, 0.05], rock2)


def moon_base():
    """Moon landing: a planted flag, a six-wheeled rover with a dish antenna and solar panel, footprints."""
    white, blue, red, metal = material("White", "#f4f4f4"), material("Canton", "#3f5fa8"), material("Stripe", "#d9473f"), material("Metal", "#d0d0d8", 0.4, 0.6)
    gold, tyre, panel, dark = material("Gold", "#e0b84a", 0.3, 0.7), material("Tyre", "#55555c"), material("Panel", "#3f5fa8", 0.3, 0.4), material("Dark", "#2a2a30")
    cyl("pole", 0.03, 0.03, 2.0, (0, 0, 1.0), metal, segs=8)
    cyl("crossbar", 0.015, 0.015, 0.95, (0.47, 0, 1.97), metal, segs=6, rot=(0, math.radians(90), 0))
    box("flag", (0.9, 0.02, 0.55), (0.46, 0, 1.7), white, bevel=0.005)
    for i in range(3):
        box(f"stripe{i}", (0.9, 0.025, 0.06), (0.46, 0, 1.5 + i * 0.16), red, bevel=0)
    box("canton", (0.32, 0.03, 0.26), (0.18, 0, 1.83), blue, bevel=0)
    # Rover at (2, -0.5), turned.
    rover = []
    rover.append(box("chassis", (1.3, 0.8, 0.12), (0, 0, 0.5), metal, bevel=0.02))
    rover.append(box("box", (0.5, 0.5, 0.3), (-0.2, 0, 0.71), gold, bevel=0.03))
    rover.append(box("solar", (0.7, 0.75, 0.03), (0.3, 0, 0.75), panel, bevel=0.005, rot=(0, -0.15, 0)))
    rover.append(cyl("mast", 0.02, 0.02, 0.5, (0.4, 0.25, 0.95), metal, segs=6))
    rover.append(cyl("dish", 0.22, 0.06, 0.08, (0.4, 0.25, 1.24), white, segs=16, rot=(0.4, 0, 0)))
    rover.append(blob("camera", (0.06, 0.06, 0.06), (-0.6, -0.25, 0.64), dark, subdiv=1))
    for x in (-0.5, 0.0, 0.5):
        for y in (-0.48, 0.48):
            rover.append(cyl(f"wheel{x}{y}", 0.19, 0.19, 0.12, (x, y, 0.2), tyre, segs=16, rot=(math.radians(90), 0, 0), bevel=0.02))
            rover.append(cyl(f"hubcap{x}{y}", 0.08, 0.08, 0.13, (x, y, 0.2), metal, segs=10, rot=(math.radians(90), 0, 0)))
            rover.append(box(f"strut{x}{y}", (0.04, 0.2, 0.25), (x, y * 0.8, 0.36), metal, bevel=0.005))
    for ob in rover:
        loc = ob.location.copy()
        c, s = math.cos(-0.5), math.sin(-0.5)
        ob.location = (2 + loc.x * c - loc.y * s, -0.5 + loc.x * s + loc.y * c, loc.z)
        ob.rotation_euler.z += -0.5
    for i in range(6):  # bootprints
        box(f"print{i}", (0.1, 0.18, 0.01), (-0.5 + (i % 2) * 0.2, -0.4 - i * 0.3, 0.005), dark, bevel=0)


def mecha():
    """Chunky mech: armoured torso with a glowing core, a domed head with a visor and eyes, shoulder pads, arms, big feet."""
    armor, armor2, trim, glow, visor = (material("Armor", "#3b3a44"), material("ArmorLight", "#56556a"), material("Trim", "#e0b84a", 0.35, 0.6),
                                        material("Glow", "#7fd8ff"), material("Visor", "#c9976a"))
    box("torso", (2.2, 1.6, 2.0), (0, 0, 2.0), armor, bevel=0.15, segments=3)
    box("chestplate", (1.5, 0.2, 1.1), (0, -0.78, 2.25), armor2, bevel=0.08, segments=2)
    box("panel", (1.2, 0.1, 0.8), (0, -0.86, 2.1), trim, bevel=0.03)
    blob("core", (0.3, 0.12, 0.3), (0, -0.92, 2.1), glow)
    ring("corerim", 0.32, 0, 0.03, trim, segs=20)
    ob = bpy.context.view_layer.objects.active
    ob.location, ob.rotation_euler = (0, -0.9, 2.1), (math.radians(90), 0, 0)
    box("waist", (1.4, 1.1, 0.5), (0, 0, 0.9), armor2, bevel=0.08)
    blob("head", (1.0, 0.95, 0.85), (0, -0.2, 3.65), armor)
    box("visor", (0.95, 0.15, 0.35), (0, -1.05, 3.4), visor, bevel=0.06, segments=2)
    for s in (-1, 1):
        box(f"eye{s}", (0.24, 0.06, 0.12), (0.32 * s, -1.1, 3.8), glow, bevel=0.02)
        cyl(f"antenna{s}", 0.03, 0.01, 0.5, (0.55 * s, 0.0, 4.55), trim, segs=6, rot=(0, -0.3 * s, 0))
        blob(f"shoulder{s}", (0.5, 0.55, 0.4), (1.35 * s, -0.1, 3.0), armor2)
        box(f"shoulderstripe{s}", (0.1, 0.9, 0.12), (1.55 * s, -0.1, 3.15), trim, bevel=0.02, rot=(0, -0.5 * s, 0))
        cyl(f"arm{s}", 0.32, 0.28, 1.6, (1.5 * s, -0.25, 1.95), armor, segs=12, rot=(-0.25, 0.15 * s, 0), bevel=0.04)
        blob(f"fist{s}", (0.35, 0.35, 0.32), (1.55 * s, -0.45, 1.0), armor2)
        cyl(f"leg{s}", 0.28, 0.32, 0.7, (0.6 * s, 0, 0.55), armor2, segs=12)
        box(f"foot{s}", (0.8, 1.4, 0.45), (0.7 * s, -0.4, 0.23), armor, bevel=0.12, segments=3)
        box(f"toe{s}", (0.7, 0.2, 0.2), (0.7 * s, -1.08, 0.12), trim, bevel=0.05)
    for i in range(3):
        box(f"vent{i}", (0.5, 0.05, 0.06), (0, 0.8, 1.7 + i * 0.2), armor2, bevel=0.01)


def cave():
    """Rocky cave: a lumpy dome with a dark mouth facing -Y, boulders around it, stalactites, moss, a rug at the entrance."""
    random.seed("cave")
    rock, rock2, dark, moss, rug = material("Rock", "#7d7468"), material("RockDark", "#6a6258"), material("Dark", "#2a241e"), material("Moss", "#6f8a4a"), material("Rug", "#b8565e")
    blob("dome", (2.4, 1.9, 1.7), (0, 0.5, 0.2), rock, subdiv=1)
    for i in range(7):  # craggy lumps over the top
        a = random.uniform(0, 2 * math.pi)
        s = random.uniform(0.5, 0.9)
        blob(f"crag{i}", (s, s * 0.8, s * 0.7), (math.cos(a) * 1.2, 0.5 + math.sin(a) * 0.9, 1.3 + random.uniform(0, 0.3)), rock2 if i % 2 else rock,
             rot=(random.uniform(0, 1), random.uniform(0, 1), random.uniform(0, 3)), subdiv=1)
    blob("mouth", (0.95, 0.6, 1.05), (0, -1.1, 0.35), dark, subdiv=1)
    for i in range(9):
        a = math.pi * 0.15 + (i / 8) * math.pi * 0.7
        s = 0.7 + random.uniform(0, 0.45)
        blob(f"boulder{i}", (s * 0.8, s * 0.7, s * 0.65), (math.cos(a) * 2.3, math.sin(a) * 1.7 - 0.3, s * 0.35),
             rock2 if i % 2 else rock, rot=(random.uniform(0, 1), random.uniform(0, 1), random.uniform(0, 3)), subdiv=1)
    for i in range(5):
        a = random.uniform(0.3, math.pi - 0.3)
        blob(f"moss{i}", (0.4, 0.35, 0.12), (math.cos(a) * 1.4 + random.uniform(-0.3, 0.3), 0.6 + random.uniform(-0.4, 0.4), 1.45 + math.sin(a) * 0.4),
             moss, rot=(0, 0, random.uniform(0, 3)), subdiv=1)
    blob("rug", (1.2, 0.84, 0.015), (0, -1.9, 0.02), rug, subdiv=1)


def crystal():
    """Crystal cluster: one tall and several smaller hexagonal prisms with pointed tips on a rock base (tinted, glows)."""
    random.seed("crystal")
    gem, rock = material("Crystal", "#cfe8ff", 0.3), material("Rock", "#6f6f78")
    blob("base", (0.32, 0.28, 0.1), (0, 0, 0.04), rock, subdiv=1)

    def prism6(name, x, y, h, r, tilt, turn):
        bm = bmesh.new()
        lo = [bm.verts.new((math.cos(i * math.pi / 3) * r, math.sin(i * math.pi / 3) * r, 0)) for i in range(6)]
        hi = [bm.verts.new((math.cos(i * math.pi / 3) * r, math.sin(i * math.pi / 3) * r, h)) for i in range(6)]
        tip = bm.verts.new((0, 0, h + r * 1.6))
        bm.faces.new(lo[::-1])
        for i in range(6):
            bm.faces.new((lo[i], lo[(i + 1) % 6], hi[(i + 1) % 6], hi[i]))
            bm.faces.new((hi[i], hi[(i + 1) % 6], tip))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        ob = mesh_object(name, bm, [gem])
        ob.location, ob.rotation_euler = (x, y, 0.02), (tilt * math.cos(turn), tilt * math.sin(turn), random.uniform(0, 1))
        finish(ob, smooth=20)

    prism6("main", 0, 0, 0.95, 0.13, 0.05, 0)
    for i in range(5):
        a = i / 5 * 2 * math.pi + 0.4
        prism6(f"side{i}", math.cos(a) * 0.17, math.sin(a) * 0.17, random.uniform(0.25, 0.6), random.uniform(0.06, 0.1), 0.45, a + math.pi / 2)


def spotlight_stand():
    """Stage spotlight on a truss stand: a tripod base, a yoke and a barrel lamp aimed forward and down (the beam is code)."""
    metal, dark, lens = material("Metal", "#333338", 0.4, 0.6), material("Dark", "#222226"), material("Glow", "#fff4d0")
    for i in range(3):
        a = i / 3 * 2 * math.pi + math.pi / 2
        tube2(f"foot{i}", [(0, 0, 0.5), (math.cos(a) * 0.45, math.sin(a) * 0.45, 0.02)], [0.025, 0.025], metal)
    for i in range(3):  # triangular truss mast
        a = i / 3 * 2 * math.pi
        cyl(f"chord{i}", 0.018, 0.018, 2.0, (math.cos(a) * 0.07, math.sin(a) * 0.07, 1.35), metal, segs=6)
    for k2 in range(8):
        ring(f"truss{k2}", 0.075, 0.45 + k2 * 0.26, 0.01, metal, segs=3)
    tube2("yoke", [(-0.3, 0, 2.3), (-0.3, 0, 2.55), (0, 0, 2.6), (0.3, 0, 2.55), (0.3, 0, 2.3)], [0.025] * 5, dark)
    cyl("yokepost", 0.03, 0.03, 0.3, (0, 0, 2.47), dark, segs=8)
    aim = math.radians(45)
    cyl("barrel", 0.25, 0.3, 0.5, (0, -0.05, 2.45), dark, segs=16, rot=(aim + math.pi / 2, 0, 0), bevel=0.02)
    cyl("lens", 0.27, 0.27, 0.02, (0, -0.05 - 0.26 * math.cos(aim), 2.45 - 0.26 * math.sin(aim)), lens, segs=16, rot=(aim + math.pi / 2, 0, 0))


def podium():
    """Speaker's podium: a round red stage, a lectern with a microphone, five music stands around it facing in."""
    red, gold, dark, wood = material("Stage", "#b8322a"), material("Gold", "#e0b84a", 0.35, 0.6), material("Dark", "#222226"), material("Wood", "#6b4a33")
    cyl("stage", 0.6, 0.7, 0.4, (0, 0, 0.2), red, segs=24, bevel=0.03)
    ring("stagetrim", 0.66, 0.38, 0.02, gold, segs=24)
    prism("lectern", [(-0.25, 0), (0.25, 0), (0.3, 0.95), (-0.3, 0.95)], 0.3, (0, -0.3, 0.4), wood, bevel=0.02)
    box("lecterntop", (0.66, 0.4, 0.04), (0, -0.3, 1.38), wood, bevel=0.01, rot=(0.35, 0, 0))
    box("plaque", (0.22, 0.02, 0.22), (0, -0.46, 0.95), gold, bevel=0.01)
    tube2("micneck", [(0.15, -0.35, 1.38), (0.15, -0.3, 1.55), (0.1, -0.15, 1.62)], [0.008] * 3, dark)
    blob("mic", (0.03, 0.04, 0.03), (0.09, -0.12, 1.63), dark, subdiv=1)
    for i in range(5):
        a = -0.9 + i * 0.45
        px, py = math.sin(a) * 2.2, -math.cos(a) * 2.2
        ang = a + math.pi
        for j in range(3):
            b = j / 3 * 2 * math.pi
            tube2(f"tripod{i}{j}", [(px, py, 0.3), (px + math.cos(b) * 0.2, py + math.sin(b) * 0.2, 0.0)], [0.012, 0.012], dark)
        cyl(f"standpole{i}", 0.012, 0.012, 0.85, (px, py, 0.65), dark, segs=6)
        box(f"desk{i}", (0.42, 0.02, 0.3), (px, py, 1.1), dark, bevel=0.005, rot=(-0.4, 0, ang))
        box(f"sheet{i}", (0.3, 0.01, 0.22), (px - math.sin(ang) * -0.015, py + math.cos(ang) * -0.015, 1.1), material(f"Sheet{i}", "#f4efe6"), bevel=0,
            rot=(-0.4, 0, ang))


def banner_pole():
    """Banner pole: a tall pole with a spearhead finial, a crossbar the cloth hangs from (the cloth is separate, it sways)."""
    wood, gold = material("Wood", "#3a2a22"), material("Gold", "#e0b84a", 0.35, 0.6)
    cyl("pole", 0.04, 0.045, 3.0, (0, 0, 1.5), wood, segs=8)
    cyl("tip", 0.06, 0.0, 0.2, (0, 0, 3.1), gold, segs=4)
    blob("knob", (0.06, 0.06, 0.05), (0, 0, 3.0), gold, subdiv=1)
    cyl("crossbar", 0.02, 0.02, 0.85, (0.38, 0, 2.97), wood, segs=6, rot=(0, math.radians(90), 0))
    blob("barend", (0.03, 0.03, 0.03), (0.81, 0, 2.97), gold, subdiv=1)
    cyl("foot", 0.12, 0.16, 0.12, (0, 0, 0.06), wood, segs=10)


def banner_cloth():
    """Swallowtail banner cloth, centred on the origin, 0.7 x 1.1 m (tinted), with a gold emblem and trim."""
    cloth, gold = material("Cloth", "#b8322a"), material("Gold", "#e0b84a", 0.35, 0.6)
    prism("cloth", [(-0.35, 0.55), (0.35, 0.55), (0.35, -0.55), (0.0, -0.3), (-0.35, -0.55)], 0.03, (0, 0, 0), cloth, bevel=0.005)
    box("hem", (0.72, 0.04, 0.05), (0, 0, 0.53), gold, bevel=0.005)
    blob("emblem", (0.13, 0.025, 0.13), (0, -0.02, 0.15), gold, subdiv=1)
    for s in (-1, 1):
        prism(f"wing{s}", [(0, 0), (0.12 * s, 0.05), (0.1 * s, -0.05)], 0.02, (0.1 * s, -0.025, 0.15), gold, bevel=0)


def onsen_rim():
    """Hot spring, 2.4 m radius (the game stretches it): glowing water, a ring of stones, a bamboo spout, a wooden bucket (steam is code)."""
    random.seed("onsen")
    water, stones = material("Water", "#7fc9d9"), [material("Stone", "#8d8d95"), material("StoneDark", "#7a7a82"), material("StoneLight", "#a0a0a8")]
    bamboo, wood, rope = material("Bamboo", "#a8b86a"), material("Wood", "#a0703f"), material("Rope", "#c8a874")
    r = 2.4
    cyl("water", r, r, 0.1, (0, 0, 0.05), water, segs=40)
    n = round(r * 7)
    for i in range(n):
        a = i / n * 2 * math.pi
        s = 0.3 + random.uniform(0, 0.25)
        blob(f"stone{i}", (s * 1.15, s, s * 0.7), (math.cos(a) * r, math.sin(a) * r, s * 0.35), random.choice(stones),
             rot=(0, 0, a + random.uniform(-0.3, 0.3)), subdiv=1)
    a = math.radians(60)
    bx, by = math.cos(a) * (r + 0.2), math.sin(a) * (r + 0.2)
    cyl("spoutpost", 0.06, 0.06, 1.0, (bx, by, 0.5), bamboo, segs=8)
    tube2("spout", [(bx, by, 0.95), ((bx * 0.85), (by * 0.85), 0.9)], [0.04, 0.04], bamboo)
    a = math.radians(200)
    cx, cy = math.cos(a) * (r + 0.35), math.sin(a) * (r + 0.35)
    cyl("bucket", 0.18, 0.15, 0.25, (cx, cy, 0.13), wood, segs=14, bevel=0.01)
    for z in (0.06, 0.2):
        ring(f"hoop{z}", 0.17, z, 0.012, rope, segs=14).location = (cx, cy, 0)


def mast():
    """Ship mast: a tall tapered mast, two yards, a crow's nest with a rail, rope ladders (the sail is separate, it billows)."""
    wood, dark, rope, flag = material("WoodDark", "#5a3a26"), material("Wood", "#7a5436"), material("Rope", "#c8a874"), material("Flag", "#2d2d35")
    cyl("mast", 0.18, 0.12, 6.0, (0, 0, 3.0), wood, segs=12)
    for z, w in ((4.2, 3.0), (1.6, 2.6)):
        cyl(f"yard{z}", 0.07, 0.07, w, (0, -0.08, z), dark, segs=8, rot=(0, math.radians(90), 0))
    cyl("nest", 0.32, 0.28, 0.35, (0, 0, 5.75), dark, segs=14, bevel=0.02)
    ring("nestrail", 0.33, 5.95, 0.025, wood, segs=16)
    for s in (-1, 1):  # shrouds: rope ladders from the deck to the nest
        tube2(f"shroud{s}a", [(1.4 * s, 0.25, 0.0), (0.3 * s, 0.1, 5.6)], [0.015, 0.015], rope)
        tube2(f"shroud{s}b", [(1.7 * s, 0.25, 0.0), (0.4 * s, 0.1, 5.6)], [0.015, 0.015], rope)
        for k2 in range(10):
            t = (k2 + 0.5) / 10
            z = t * 5.6
            x1, x2 = (1.4 - 1.1 * t) * s, (1.7 - 1.3 * t) * s
            tube2(f"ratline{s}{k2}", [(x1, 0.25 - 0.15 * t, z), (x2, 0.25 - 0.15 * t, z)], [0.01, 0.01], rope)
    prism("pennant", [(0, 0.1), (0.6, 0.0), (0, -0.1)], 0.01, (0.02, 0, 6.15), flag, bevel=0)
    cyl("flagpole", 0.02, 0.02, 0.4, (0, 0, 6.15), dark, segs=6)


def mast_sail():
    """Square sail 2.8 x 2.6 m, centred on the origin, billowing toward -Y."""
    canvas, seam = material("Sail", "#f4ecd8", rough=0.95), material("Seam", "#d9cfb8")
    bm = bmesh.new()
    nx, nz = 8, 8
    grid = [[bm.verts.new((-1.4 + 2.8 * i / nx, -0.35 * math.sin(math.pi * i / nx) * math.sin(math.pi * j / nz), -1.3 + 2.6 * j / nz))
             for i in range(nx + 1)] for j in range(nz + 1)]
    for j in range(nz):
        for i in range(nx):
            bm.faces.new((grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]))
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.03)
    finish(mesh_object("sail", bm, [canvas]), smooth=50)
    for i in (2, 4, 6):
        pts = [(-1.4 + 2.8 * i / nx, -0.35 * math.sin(math.pi * i / nx) * math.sin(math.pi * j / nz) - 0.02, -1.3 + 2.6 * j / nz) for j in range(nz + 1)]
        tube2(f"seam{i}", pts, [0.012] * len(pts), seam)



# ---------------------------------------------------------------- stages and sets

def seat_yaw(i, x, y, z, yaw):
    """A seat marker turned by `yaw` (radians about Z; 0 faces -Y)."""
    e = seat(i, x, y, z)
    e.rotation_euler = (0, 0, yaw)
    return e


def throne():
    """Throne of swords on a stepped dais: stone steps, a dark iron seat with arms, a fan of blades behind (one seat)."""
    stone, stone2, iron, steel, red, gold = (material("Stone", "#6f6a66"), material("StoneLight", "#85807a"), material("Iron", "#4a4a52", 0.5, 0.5),
                                             material("Steel", "#c8ccd4", 0.3, 0.7), material("Cushion", "#8f2a24"), material("Gold", "#e0b84a", 0.35, 0.6))
    box("dais", (3.0, 2.2, 0.4), (0, 0, 0.2), stone, bevel=0.03)
    box("step", (2.2, 1.6, 0.3), (0, 0.2, 0.55), stone2, bevel=0.03)
    box("runner", (0.8, 1.2, 0.02), (0, -0.55, 0.41), red, bevel=0.005)
    box("seat", (1.2, 1.0, 0.6), (0, 0.3, 1.0), iron, bevel=0.05)
    box("cushion", (0.9, 0.8, 0.1), (0, 0.2, 1.33), red, bevel=0.04, segments=3)
    box("back", (1.2, 0.3, 2.4), (0, 0.75, 2.1), iron, bevel=0.05)
    for s in (-1, 1):
        box(f"arm{s}", (0.25, 1.0, 0.5), (0.6 * s, 0.3, 1.5), iron, bevel=0.04)
        blob(f"armknob{s}", (0.13, 0.13, 0.13), (0.6 * s, -0.22, 1.78), gold, subdiv=1)
    random.seed("swords")
    for i in range(15):
        a = -1.25 + (i / 14) * 2.5
        length = 1.2 + math.cos(a) * 0.9 + random.uniform(-0.1, 0.1)
        x, z = math.sin(a) * 0.75, 2.4 + math.cos(a) * 0.6
        rot = (random.uniform(-0.1, 0.1), a * 0.6, 0)
        box(f"blade{i}", (0.07, 0.02, length), (x, 0.85 + (i % 2) * 0.06, z), steel, bevel=0.005, rot=rot)
        # The hilt points down into the throne; a crossguard at the bottom of each blade.
        dx, dz = -math.sin(a * 0.6) * length / 2, -math.cos(a * 0.6) * length / 2
        box(f"guard{i}", (0.18, 0.04, 0.03), (x + dx, 0.85 + (i % 2) * 0.06, z + dz), iron, bevel=0.005, rot=rot)
    seat(0, 0, 0.1, 1.38)


def cafe_set():
    """Bistro set: a marble-top table with a cup and a little vase, two red stools facing it, a scalloped parasol (two seats)."""
    top, iron, red, cup, para, para2, vase, flower = (material("Marble", "#f4f4f4"), material("Iron", "#2d2d35", 0.5, 0.5), material("Cushion", "#c0392b"),
                                                     material("Cup", "#ffffff"), material("Parasol", "#e8b0b8"), material("ParasolStripe", "#fff4f4"),
                                                     material("Vase", "#7fc7a8"), material("Flower", "#ffd36e"))
    cyl("top", 0.4, 0.4, 0.05, (0, 0, 0.75), top, segs=24, bevel=0.012)
    lathe("pedestal", [(0.0, 0.0), (0.22, 0.0), (0.2, 0.03), (0.05, 0.08), (0.035, 0.4), (0.05, 0.7), (0.0, 0.73)], [iron], segs=12)
    for s in (-1, 1):
        cyl(f"stool{s}", 0.22, 0.22, 0.07, (0.65 * s, 0, 0.46), red, segs=16, bevel=0.025)
        for k2 in range(3):
            b = k2 / 3 * 2 * math.pi
            tube2(f"stoolleg{s}{k2}", [(0.65 * s + math.cos(b) * 0.1, math.sin(b) * 0.1, 0.43), (0.65 * s + math.cos(b) * 0.18, math.sin(b) * 0.18, 0.0)],
                  [0.015, 0.015], iron)
        ring(f"stoolring{s}", 0.14, 0.18, 0.01, iron, segs=12).location = (0.65 * s, 0, 0)
    cyl("cup", 0.045, 0.04, 0.08, (0.12, -0.08, 0.815), cup, segs=12)
    cyl("saucer", 0.08, 0.08, 0.01, (0.12, -0.08, 0.78), cup, segs=14)
    lathe("vase", [(0.0, 0.775), (0.04, 0.775), (0.05, 0.82), (0.02, 0.9), (0.03, 0.93), (0.0, 0.93)], [vase], segs=10)
    bpy.context.view_layer.objects.active.location = (-0.12, 0.08, 0)
    blob("flower", (0.04, 0.04, 0.04), (-0.12, 0.08, 0.97), flower, subdiv=1)
    cyl("parasolpole", 0.02, 0.02, 1.55, (0, 0, 1.52), iron, segs=6)
    bm = bmesh.new()  # scalloped parasol canopy in alternating panels
    n = 16
    tip = bm.verts.new((0, 0, 2.5))
    edge = [bm.verts.new((math.cos(2 * math.pi * j / n) * 1.1, math.sin(2 * math.pi * j / n) * 1.1, 2.1 + (0.0 if j % 2 else 0.05))) for j in range(n)]
    for j in range(n):
        bm.faces.new((tip, edge[j], edge[(j + 1) % n])).material_index = (j // 2) % 2
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.02)
    finish(mesh_object("canopy", bm, [para, para2]), smooth=20)
    blob("finial", (0.04, 0.04, 0.05), (0, 0, 2.55), iron, subdiv=1)
    seat_yaw(0, 0.65, 0, 0.495, -math.pi / 2)
    seat_yaw(1, -0.65, 0, 0.495, math.pi / 2)


def beach_set():
    """Beach corner: a striped umbrella, a towel to sit on, a surfboard in the sand, a bucket and spade (one seat)."""
    pole, um, um2, towel, stripe, board, board2, bucket = (material("Pole", "#f4f4f4"), material("Umbrella", "#ff7e5a"), material("UmbrellaStripe", "#fff4e6"),
                                                         material("Towel", "#5fb3e8"), material("TowelStripe", "#ffffff"), material("Board", "#ffd36e"),
                                                         material("BoardStripe", "#ff7e5a"), material("Bucket", "#5fd3c8"))
    cyl("pole", 0.03, 0.03, 2.05, (0, 0, 1.0), pole, segs=8)
    bm = bmesh.new()
    n = 16
    tip = bm.verts.new((0, 0, 2.25))
    edge = [bm.verts.new((math.cos(2 * math.pi * j / n) * 1.2, math.sin(2 * math.pi * j / n) * 1.2, 1.85)) for j in range(n)]
    for j in range(n):
        bm.faces.new((tip, edge[j], edge[(j + 1) % n])).material_index = (j // 2) % 2
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.02)
    finish(mesh_object("umbrella", bm, [um, um2]), smooth=20)
    blob("umbrellatop", (0.05, 0.05, 0.05), (0, 0, 2.28), pole, subdiv=1)
    box("towel", (0.8, 1.6, 0.02), (0.9, -0.3, 0.012), towel, bevel=0.004)
    for y in (-0.9, -0.75, 0.15, 0.3):
        box(f"towelstripe{y}", (0.8, 0.06, 0.022), (0.9, y, 0.013), stripe, bevel=0)
    blob("pillow", (0.25, 0.12, 0.06), (0.9, 0.35, 0.06), stripe, subdiv=1)
    bm = bmesh.new()  # surfboard: a flat rounded outline
    outline = [(math.sin(t / 12 * math.pi) * 0.13 * (1.2 if t < 6 else 1.0), -0.7 + 1.4 * t / 12) for t in range(13)]
    pts = outline + [(-x, y) for x, y in outline[::-1][1:-1]]
    front = [bm.verts.new((x, -0.025, y)) for x, y in pts]
    back = [bm.verts.new((x, 0.025, y)) for x, y in pts]
    bm.faces.new(front)
    bm.faces.new(back[::-1])
    for i in range(len(pts)):
        bm.faces.new((front[i], front[(i + 1) % len(pts)], back[(i + 1) % len(pts)], back[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = finish(mesh_object("surfboard", bm, [board]), bevel=0.01)
    ob.location, ob.rotation_euler = (-0.9, -0.2, 0.62), (-0.15, 0.1, 0)
    box("boardstripe", (0.03, 0.06, 1.2), (-0.9, -0.23, 0.62), board2, bevel=0.005, rot=(-0.15, 0.1, 0))
    cyl("bucket", 0.1, 0.08, 0.14, (0.25, -0.75, 0.07), bucket, segs=12, bevel=0.01)
    tube2("handle", [(0.15, -0.75, 0.14), (0.25, -0.75, 0.22), (0.35, -0.75, 0.14)], [0.006] * 3, pole)
    box("spade", (0.08, 0.02, 0.25), (0.42, -0.6, 0.1), board2, bevel=0.01, rot=(0.3, 0.4, 0.3))
    seat(0, 0.9, -0.3, 0.04)


def idol_stage():
    """Idol stage: a round deck with steps and a glowing accent ring (tinted), truss towers with a top beam, speakers, a mic stand (bulbs are code)."""
    deck, top, truss, speaker, cone, accent, dark = (material("Deck", "#2e2a3a"), material("DeckTop", "#3a3548"), material("Truss", "#b8bcc8", 0.3, 0.7),
                                                   material("Speaker", "#1a1a22"), material("Cone", "#55555c"), material("Accent", "#ff6fb0"), material("Dark", "#333338"))
    cyl("deck", 2.6, 2.8, 0.58, (0, 0, 0.29), deck, segs=32, bevel=0.03)
    cyl("decktop", 2.55, 2.55, 0.03, (0, 0, 0.595), top, segs=32)
    ring("accentring", 2.62, 0.6, 0.05, accent, segs=48)
    ring("accentlow", 2.75, 0.08, 0.035, accent, segs=48)
    for i in range(3):
        box(f"step{i}", (1.2, 0.3, 0.2 * (i + 1)), (0, -2.95 + i * 0.25, 0.1 * (i + 1)), deck, bevel=0.02)
    for s in (-1, 1):
        x, y = 2.3 * s, 1.2
        for cx in (-0.1, 0.1):  # square truss tower: 4 chords and zig-zag braces
            for cy in (-0.1, 0.1):
                cyl(f"chord{s}{cx}{cy}", 0.022, 0.022, 3.6, (x + cx, y + cy, 2.2), truss, segs=6)
        for k2 in range(6):
            z = 0.6 + k2 * 0.6
            for face in range(4):
                a = face * math.pi / 2
                px, py = math.cos(a) * 0.1, math.sin(a) * 0.1
                qx, qy = -math.sin(a) * 0.1, math.cos(a) * 0.1
                tube2(f"brace{s}{k2}{face}", [(x + px + qx, y + py + qy, z), (x + px - qx, y + py - qy, z + 0.6)], [0.01, 0.01], truss, res=1)
        box(f"cab{s}", (0.8, 0.6, 1.1), (1.9 * s, -0.7, 1.15), speaker, bevel=0.03)
        for z, r in ((1.35, 0.25), (0.9, 0.13)):
            cyl(f"cone{s}{z}", r, r * 0.6, 0.05, (1.9 * s, -1.0, z), cone, segs=16, rot=(math.radians(90), 0, 0))
    for cx in (-0.1, 0.1):
        for cz in (-0.1, 0.1):
            cyl(f"beam{cx}{cz}", 0.022, 0.022, 4.85, (0, 1.2 + cx, 4.0 + cz), truss, segs=6, rot=(0, math.radians(90), 0))
    for k2 in range(8):
        x = -2.2 + k2 * 0.55
        tube2(f"beambrace{k2}", [(x, 1.1, 3.9), (x + 0.55, 1.1, 4.1)], [0.01, 0.01], truss, res=1)
        tube2(f"beambraceb{k2}", [(x, 1.3, 4.1), (x + 0.55, 1.3, 3.9)], [0.01, 0.01], truss, res=1)
    cyl("micbase", 0.15, 0.18, 0.04, (0, -1.15, 0.62), dark, segs=12)
    cyl("micpole", 0.02, 0.02, 0.95, (0, -1.15, 1.08), dark, segs=6)
    tube2("micboom", [(0, -1.15, 1.52), (0, -1.12, 1.56), (0, -1.1, 1.58)], [0.015] * 3, dark)
    blob("mic", (0.06, 0.06, 0.08), (0, -1.1, 1.62), cone, subdiv=1)


def portal_base():
    """Summoning circle: a stone ring platform with glowing runes (tinted) and four rune pillars (the light ring and beam are code)."""
    random.seed("portal")
    stone, stone2, rune = material("Stone", "#6f6a7a"), material("StoneDark", "#5a5566"), material("Rune", "#9f7bff")
    n = 24
    for i in range(n):  # paving segments in a ring
        a0, a1 = i / n * 2 * math.pi, (i + 1) / n * 2 * math.pi
        bm = bmesh.new()
        pts = [(math.cos(a0) * 1.55, math.sin(a0) * 1.55), (math.cos(a1) * 1.55, math.sin(a1) * 1.55),
               (math.cos(a1) * 2.05, math.sin(a1) * 2.05), (math.cos(a0) * 2.05, math.sin(a0) * 2.05)]
        h = 0.08 + random.uniform(0, 0.04)
        lo = [bm.verts.new((x, y, 0)) for x, y in pts]
        hi = [bm.verts.new((x, y, h)) for x, y in pts]
        bm.faces.new(lo[::-1])
        bm.faces.new(hi)
        for k2 in range(4):
            bm.faces.new((lo[k2], lo[(k2 + 1) % 4], hi[(k2 + 1) % 4], hi[k2]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        finish(mesh_object(f"pave{i}", bm, [stone if i % 2 else stone2]), bevel=0.012)
        if i % 3 == 0:
            am = (a0 + a1) / 2
            box(f"rune{i}", (0.18, 0.05, 0.01), (math.cos(am) * 1.8, math.sin(am) * 1.8, h + 0.003), rune, bevel=0, rot=(0, 0, am))
            box(f"runeb{i}", (0.05, 0.14, 0.01), (math.cos(am) * 1.8, math.sin(am) * 1.8, h + 0.004), rune, bevel=0, rot=(0, 0, am + 0.5))
    for i in range(4):
        a = i * math.pi / 2 + math.pi / 4
        x, y = math.cos(a) * 2.3, math.sin(a) * 2.3
        box(f"pillar{i}", (0.28, 0.28, 0.9), (x, y, 0.45), stone2, bevel=0.03, rot=(0, 0, a))
        box(f"pillarcap{i}", (0.36, 0.36, 0.08), (x, y, 0.94), stone, bevel=0.02, rot=(0, 0, a))
        cyl(f"gem{i}", 0.09, 0.0, 0.25, (x, y, 1.1), rune, segs=6)
        cyl(f"gemb{i}", 0.0, 0.09, 0.12, (x, y, 0.92), rune, segs=6)
        box(f"pillarrune{i}", (0.1, 0.02, 0.3), (x - math.cos(a) * 0.15, y - math.sin(a) * 0.15, 0.5), rune, bevel=0, rot=(0, 0, a + math.pi / 2))


def hangar_pad():
    """Landing pad, 4.5 m radius (the game stretches it): panelled steel, hazard-striped rim, a big H, edge lights."""
    steel, steel2, yellow, black, white, light = (material("Steel", "#4a4d58", 0.5, 0.4), material("SteelDark", "#3e414b", 0.5, 0.4), material("Hazard", "#f2c230"),
                                                  material("HazardDark", "#1a1a1a"), material("Paint", "#e8e8ee"), material("Glow", "#7fd8ff"))
    r = 4.5
    cyl("pad", r, r + 0.05, 0.08, (0, 0, 0.04), steel, segs=48, bevel=0.015)
    for i in range(8):  # panel seams
        a = i / 8 * math.pi
        box(f"seam{i}", (2 * r * 0.92, 0.02, 0.005), (0, 0, 0.082), steel2, bevel=0, rot=(0, 0, a))
    ring("seamring", r * 0.55, 0.082, 0.01, steel2, segs=40)
    for i in range(24):
        a = i / 24 * 2 * math.pi
        box(f"hazard{i}", (0.5, 0.25, 0.012), (math.cos(a) * (r - 0.3), math.sin(a) * (r - 0.3), 0.086), yellow if i % 2 else black, bevel=0,
            rot=(0, 0, a + math.pi / 2))
    ring("paintring", r * 0.42, 0.086, 0.04, white, segs=40)
    for s in (-1, 1):
        box(f"Hpost{s}", (0.25, 1.4, 0.012), (0.45 * s, 0, 0.087), white, bevel=0)
    box("Hbar", (0.9, 0.25, 0.012), (0, 0, 0.087), white, bevel=0)
    for i in range(12):
        a = i / 12 * 2 * math.pi + math.pi / 12
        cyl(f"light{i}", 0.08, 0.06, 0.08, (math.cos(a) * (r + 0.02), math.sin(a) * (r + 0.02), 0.1), light, segs=10)


def crater():
    """Moon crater, 1 m radius (the game stretches it): a lumpy raised rim, a darker floor, scattered rocks."""
    random.seed("crater")
    rim, floor, rock = material("Rim", "#9a9aa2"), material("Floor", "#6f6f78"), material("Rock", "#85858e")
    n = 28
    bm = bmesh.new()
    rings = [(0.55, 0.03), (0.85, 0.06), (1.0, 0.18), (1.12, 0.14), (1.3, 0.0)]
    rows = []
    for r, z in rings:
        rows.append([bm.verts.new((math.cos(2 * math.pi * j / n) * r * random.uniform(0.96, 1.04), math.sin(2 * math.pi * j / n) * r * random.uniform(0.96, 1.04),
                                   z * random.uniform(0.8, 1.25))) for j in range(n)])
    for i in range(len(rows) - 1):
        for j in range(n):
            bm.faces.new((rows[i][j], rows[i][(j + 1) % n], rows[i + 1][(j + 1) % n], rows[i + 1][j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    finish(mesh_object("rim", bm, [rim]), smooth=50)
    cyl("floor", 0.6, 0.6, 0.03, (0, 0, 0.015), floor, segs=28)
    for i in range(5):
        a = random.uniform(0, 2 * math.pi)
        r = random.uniform(1.2, 1.5)
        s = random.uniform(0.06, 0.12)
        blob(f"rock{i}", (s, s * 0.8, s * 0.6), (math.cos(a) * r, math.sin(a) * r, s * 0.3), rock, subdiv=1)


PROPS = {"bench": bench, "log": log, "sofa": sofa, "chair": chair, "rocking_chair": rocking_chair, "haybale": haybale,
         "mammoth_bones": mammoth_bones, "stone_lantern": stone_lantern, "street_lamp": street_lamp, "torch": torch,
         "campfire": campfire, "tent": tent, "well": well, "signpost": signpost, "table": table, "crate": crate,
         "barrel": barrel, "tombstone": tombstone, "house": house, "hut": hut, "stall": stall, "fence": fence,
         "arch_bridge": arch_bridge, "pavilion": pavilion, "bookshelf": bookshelf, "fireplace": fireplace,
         "training_dummy": training_dummy, "wagon": wagon, "torii": torii, "coffee_table": coffee_table,
         "floor_lamp": floor_lamp, "bed": bed, "radio": radio, "counter": counter, "piano": piano, "crib": crib,
         "easel": easel, "telescope": telescope, "weapon_rack": weapon_rack, "desk": desk,
         "wall_segment": wall_segment, "broken_column": broken_column, "ship_wheel_stand": ship_wheel_stand,
         "ship_wheel": ship_wheel, "boat": boat, "tiki_hut": tiki_hut, "windmill": windmill, "windmill_sails": windmill_sails,
         "sundial": sundial, "garden_arch": garden_arch, "loom": loom, "bamboo_fence": bamboo_fence, "castle": castle,
         "pyramid": pyramid, "temple": temple, "train_car": train_car, "turtle": turtle, "airplane": airplane, "eiffel": eiffel,
         "coral": coral, "karst": karst, "fuji": fuji, "moon_base": moon_base,
         "mecha": mecha, "cave": cave, "crystal": crystal, "spotlight_stand": spotlight_stand, "podium": podium,
         "banner_pole": banner_pole, "banner_cloth": banner_cloth, "onsen_rim": onsen_rim, "mast": mast, "mast_sail": mast_sail,
         "throne": throne, "cafe_set": cafe_set, "beach_set": beach_set, "idol_stage": idol_stage, "portal_base": portal_base,
         "hangar_pad": hangar_pad, "crater": crater}

for name, build in PROPS.items():
    if ONLY and name not in ONLY:
        continue
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build()
    join_meshes(name)
    export(name)
    if PREVIEW:
        preview(name)
