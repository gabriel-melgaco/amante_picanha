"""Build Knife No. 7 from the ortho reference and export a GLB for the page.

Run:  blender -b -P tools/build_knife.py
      blender -b -P tools/build_knife.py -- --preview
"""
import base64
import math
import os
import sys

import bpy
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEX = os.path.join(ROOT, "assets", "tex")
GLB = os.path.join(ROOT, "assets", "knife-no7.glb")
JS = os.path.join(ROOT, "assets", "knife-no7.glb.js")

BLADE_L = 0.210
SPINE = [(0.0, 0.0005), (0.030, 0.0), (0.070, -0.003), (0.120, -0.008),
         (0.165, -0.014), (0.210, -0.022)]
EDGE = [(0.0, -0.0555), (0.008, -0.0545), (0.016, -0.0535), (0.070, -0.0545),
        (0.120, -0.0515), (0.165, -0.042), (0.195, -0.030), (0.210, -0.022)]
THICK = [(0.0, 0.0016), (0.060, 0.0014), (0.120, 0.0011), (0.170, 0.0007),
         (0.210, 0.00025)]
HANDLE_X = [0.0, -0.018, -0.036, -0.055, -0.072, -0.082, -0.092, -0.105,
            -0.120, -0.135, -0.143]
HANDLE_S = [1.0, 0.99, 0.975, 1.0, 1.03, 1.02, 1.0, 0.97, 0.94, 0.86, 0.60]
HANDLE_HY, HANDLE_HZ, HANDLE_CZ = 0.0112, 0.017, -0.026
JIMP = [0.014 + i * 0.004 for i in range(9)]


def interp(pts, x):
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            t = (x - x0) / (x1 - x0)
            t = t * t * (3 - 2 * t)
            return y0 + (y1 - y0) * t
    return pts[-1][1]


def blade_loop(x):
    top = interp(SPINE, x)
    for i, jx in enumerate(JIMP):
        if abs(x - jx) < 0.0015 and i % 2:
            top -= 0.0025
    bot = interp(EDGE, x)
    t = interp(THICK, x)
    h = top - bot
    pts = [(top, 0.0), (top - 0.0015, t), (top - 0.32 * h, t * 0.95),
           (bot + 0.10 * h, t * 0.45), (bot + 0.012 * h, t * 0.08),
           (bot, 0.0), (bot + 0.012 * h, -t * 0.08),
           (bot + 0.10 * h, -t * 0.45), (top - 0.32 * h, -t * 0.95),
           (top - 0.0015, -t)]
    return [(x, y, z) for (z, y) in pts]


def handle_loop(x, s, n=20, exp=0.769):
    ring = []
    for k in range(n):
        a = 2 * math.pi * k / n
        c, sn = math.cos(a), math.sin(a)
        y = HANDLE_HY * s * math.copysign(abs(c) ** exp, c)
        z = HANDLE_CZ + HANDLE_HZ * s * math.copysign(abs(sn) ** exp, sn)
        ring.append((x, y, z))
    return ring


def sphere(cx, cy, cz, rx, ry, rz, seg=20, rings=12):
    verts, faces = [(cx, cy, cz + rz)], []
    for i in range(1, rings):
        phi = math.pi * i / rings
        for k in range(seg):
            th = 2 * math.pi * k / seg
            verts.append((cx + rx * math.sin(phi) * math.cos(th),
                          cy + ry * math.sin(phi) * math.sin(th),
                          cz + rz * math.cos(phi)))
    verts.append((cx, cy, cz - rz))
    south = len(verts) - 1
    for k in range(seg):
        faces.append((0, 1 + (k + 1) % seg, 1 + k))
    for i in range(rings - 2):
        a, b = 1 + i * seg, 1 + (i + 1) * seg
        for k in range(seg):
            k2 = (k + 1) % seg
            faces.append((a + k, a + k2, b + k2, b + k))
    last = 1 + (rings - 2) * seg
    for k in range(seg):
        faces.append((south, last + k, last + (k + 1) % seg))
    return verts, faces


def cylinder_y(cx, cy, cz, r, half, n=20):
    verts, faces = [], []
    for k in range(n):
        a = 2 * math.pi * k / n
        verts.append((cx + r * math.cos(a), cy - half, cz + r * math.sin(a)))
    for k in range(n):
        a = 2 * math.pi * k / n
        verts.append((cx + r * math.cos(a), cy + half, cz + r * math.sin(a)))
    for k in range(n):
        k2 = (k + 1) % n
        faces.append((k, k2, n + k2, n + k))
    faces.append(tuple(range(n - 1, -1, -1)))
    faces.append(tuple(range(n, 2 * n)))
    return verts, faces


V, F, MAT = [], [], []


def add(verts, faces, mat):
    off = len(V)
    V.extend(verts)
    F.extend(tuple(i + off for i in f) for f in faces)
    MAT.extend(mat if isinstance(mat, list) else [mat] * len(faces))


def loft(rings):
    verts = [v for r in rings for v in r]
    n = len(rings[0])
    faces = []
    for i in range(len(rings) - 1):
        a, b = i * n, (i + 1) * n
        for k in range(n):
            k2 = (k + 1) % n
            faces.append((a + k, a + k2, b + k2, b + k))
    return verts, faces


def build():
    xs = [0.0, 0.004] + JIMP + [0.055, 0.070, 0.090, 0.110, 0.130, 0.150,
                                0.170, 0.185, 0.198, 0.204, 0.208]
    xs = sorted(set(round(x, 4) for x in xs if x <= 0.208))
    rings = [blade_loop(x) for x in xs]
    verts, faces = loft(rings)
    n = len(rings[0])
    tip = len(verts)
    verts.append((BLADE_L, 0.0, interp(EDGE, BLADE_L)))
    for k in range(n):
        faces.append(((len(rings) - 1) * n + k, (len(rings) - 1) * n + (k + 1) % n, tip))
    faces.append(tuple(range(n - 1, -1, -1)))  # heel cap
    add(verts, faces, "steel")

    rings = [handle_loop(x, s) for x, s in zip(HANDLE_X, HANDLE_S)]
    verts, faces = loft(rings)
    n = len(rings[0])
    faces.append(tuple(range(n - 1, -1, -1)))  # front cap
    butt = len(verts)
    verts.append((-0.147, 0.0, HANDLE_CZ))
    last = (len(rings) - 1) * n
    for k in range(n):
        faces.append((last + k, last + (k + 1) % n, butt))
    mats = []
    for f in faces[:-n - 1]:
        cx = sum(verts[i][0] for i in f) / len(f)
        mats.append("spacer" if -0.096 < cx <= -0.076 else
                    "wood" if cx > -0.076 else "bone")
    mats += ["bone"] * (n + 1)
    add(verts, faces, mats)

    verts, faces = sphere(0.004, 0.0, -0.030, 0.0035, 0.0128, 0.019)
    add(verts, faces, "steel")
    verts, faces = cylinder_y(-0.024, 0.0, -0.026, 0.0025, 0.0117)
    add(verts, faces, "brass")


def make_material(name, base, rough, metal, albedo=None, rough_map=None,
                  normal=None, nstr=0.2):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (*base, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if albedo:
        img = bpy.data.images.load(os.path.join(TEX, albedo))
        img.colorspace_settings.name = "sRGB"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if rough_map:
        img = bpy.data.images.load(os.path.join(TEX, rough_map))
        img.colorspace_settings.name = "Non-Color"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])
    if normal:
        img = bpy.data.images.load(os.path.join(TEX, normal))
        img.colorspace_settings.name = "Non-Color"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = nstr
        nt.links.new(tex.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def make_object():
    mesh = bpy.data.meshes.new("KnifeNo7")
    mesh.from_pydata(V, [], F)
    mesh.validate()
    mesh.update()
    obj = bpy.data.objects.new("KnifeNo7", mesh)
    bpy.context.collection.objects.link(obj)

    mats = {
        "steel": make_material("Steel", (0.62, 0.64, 0.66), 0.4, 1.0,
                               rough_map="steel_rough.png",
                               normal="steel_normal.png", nstr=0.2),
        "wood": make_material("Wood", (0.5, 0.3, 0.15), 0.45, 0.0,
                              albedo="wood_albedo.png",
                              normal="wood_normal.png", nstr=0.15),
        "bone": make_material("Bone", (0.8, 0.75, 0.65), 0.5, 0.0,
                              albedo="bone_albedo.png"),
        "spacer": make_material("Spacer", (0.05, 0.05, 0.05), 0.35, 0.2,
                                albedo="spacer_albedo.png"),
        "brass": make_material("Brass", (0.69, 0.55, 0.34), 0.3, 1.0),
    }
    order = ["steel", "wood", "bone", "spacer", "brass"]
    for k in order:
        mesh.materials.append(mats[k])
    idx = {k: i for i, k in enumerate(order)}
    for p, m in zip(mesh.polygons, MAT):
        p.material_index = idx[m]
        p.use_smooth = True
    mesh.use_auto_smooth = True
    mesh.auto_smooth_angle = math.radians(30)

    uv = mesh.uv_layers.new(name="UVMap")
    for p in mesh.polygons:
        mat = MAT[p.index]
        for li in p.loop_indices:
            v = mesh.vertices[mesh.loops[li].vertex_index].co
            if mat == "steel":
                u, w = v.x / BLADE_L, (v.z + 0.062) / 0.064
            elif mat in ("wood", "bone", "spacer"):
                u = (v.x + 0.146) / 0.146
                w = (math.atan2(v.z - HANDLE_CZ, v.y) / (2 * math.pi)) % 1.0
            else:
                u, w = v.x * 8, v.z * 8
            uv.data[li].uv = (u, w)
    return obj


def export(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    kwargs = dict(filepath=GLB, export_format="GLB", use_selection=True,
                  export_apply=True, export_yup=True)
    try:
        bpy.ops.export_scene.gltf(**kwargs, export_image_format="JPEG")
    except TypeError:
        bpy.ops.export_scene.gltf(**kwargs)
    data = base64.b64encode(open(GLB, "rb").read()).decode()
    with open(JS, "w") as f:
        f.write('window.KNIFE_GLB="%s";\n' % data)
    print("glb", os.path.getsize(GLB), "js", os.path.getsize(JS))


def preview():
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y = 900, 700
    scene.render.film_transparent = False

    world = bpy.data.worlds.new("W")
    world.use_nodes = True
    scene.world = world
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.03, 0.03, 0.035, 1)

    def light(loc, energy, size, color=(1, 1, 1)):
        d = bpy.data.lights.new("L", "AREA")
        d.energy, d.size, d.color = energy, size, color
        o = bpy.data.objects.new("L", d)
        scene.collection.objects.link(o)
        o.location = loc
        o.rotation_euler = (Vector((0.03, 0, -0.02)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()

    light((0.16, -0.30, 0.24), 6, 0.30)
    light((-0.20, 0.22, 0.10), 4, 0.25, (0.75, 0.85, 1.0))
    light((0.05, -0.10, -0.30), 1.5, 0.20, (1.0, 0.85, 0.7))

    cam_data = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 0.42
    cam.location = (0.032, -0.6, -0.02)
    cam.rotation_euler = (math.pi / 2, 0, 0)
    scene.render.filepath = os.path.join(ROOT, "assets", "preview-side.png")
    bpy.ops.render.render(write_still=True)

    cam_data.type = "PERSP"
    cam_data.lens = 70
    cam.location = (0.17, -0.30, 0.09)
    cam.rotation_euler = (Vector((0.03, 0, -0.02)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = os.path.join(ROOT, "assets", "preview-34.png")
    bpy.ops.render.render(write_still=True)


def check():
    size = os.path.getsize(GLB)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=GLB)
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert objs, "no mesh imported"
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    tris = 0
    mats = set()
    for o in objs:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo = Vector((min(lo.x, w.x), min(lo.y, w.y), min(lo.z, w.z)))
            hi = Vector((max(hi.x, w.x), max(hi.y, w.y), max(hi.z, w.z)))
        o.data.calc_loop_triangles()
        tris += len(o.data.loop_triangles)
        mats.update(m.name.split(".0")[0] for m in o.data.materials if m)
    dx, dz = hi.x - lo.x, hi.z - lo.z
    imgs = [i.name for i in bpy.data.images if i.source == "FILE"]
    print(f"bounds {dx:.4f} x {hi.y - lo.y:.4f} x {dz:.4f} m, tris {tris}, "
          f"mats {sorted(mats)}, images {len(imgs)}, glb {size} bytes")
    assert abs(dx - 0.356) < 0.004, f"x {dx}"
    assert abs(dz - 0.062) < 0.012, f"z {dz}"
    assert len(mats) == 5, mats
    assert len(imgs) == 6, imgs
    assert tris < 60000, tris
    assert size < 4_000_000, size
    print("build ok")


if __name__ == "__main__":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build()
    obj = make_object()
    export(obj)
    if "--preview" in sys.argv:
        preview()
    check()
