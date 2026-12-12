"""
Run inside Blender: import a model file into an empty scene and save it as a .blend.
  blender --background --factory-startup --python-exit-code 1 --python import_model.py -- <model file> <out.blend>
Prints FORGE-IMPORT OK on success.
"""
import bpy, os, sys

src, dst = sys.argv[sys.argv.index("--") + 1:][:2]
ext = os.path.splitext(src)[1].lower()

def _dae(p):
    a = sys.argv                                             # this script's folder (no __file__ in some runs)
    here = os.path.dirname(os.path.abspath(a[a.index("--python") + 1])) if "--python" in a else \
        os.path.dirname(os.path.abspath(globals().get("__file__", ".")))
    sys.path.insert(0, here)
    import dae_import
    return {"FINISHED"} if dae_import.load(p) else {"CANCELLED"}


IMPORTERS = {
    ".dae": _dae,
    ".zae": _dae,
    ".glb": lambda p: bpy.ops.import_scene.gltf(filepath=p),
    ".gltf": lambda p: bpy.ops.import_scene.gltf(filepath=p),
    ".fbx": lambda p: bpy.ops.import_scene.fbx(filepath=p),
    ".obj": lambda p: bpy.ops.wm.obj_import(filepath=p),
    ".ply": lambda p: bpy.ops.wm.ply_import(filepath=p),
    ".stl": lambda p: bpy.ops.wm.stl_import(filepath=p),
    ".usd": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".usda": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".usdc": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".usdz": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".abc": lambda p: bpy.ops.wm.alembic_import(filepath=p),
}

if ext not in IMPORTERS:
    print(f"[import] !! Blender can't import {ext} files")
    sys.exit(1)

bpy.ops.wm.read_factory_settings(use_empty=True)
print(f"[import] importing {os.path.basename(src)}...", flush=True)
res = IMPORTERS[ext](src)
if "FINISHED" not in res:
    print(f"[import] !! the {ext} importer failed ({res})")
    sys.exit(1)

# ---------------------------------------------------------------- loose textures
# FBX/OBJ downloads often have the textures as separate files that the material doesn't use.
# Find them by name next to the model (and in ../textures, Sketchfab style) and wire them in.
IMG_EXT = (".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".webp")
ROLES = [   # (role, words in the file name); first match wins, so combined maps come first
    ("metal_smooth", ("metallicsmoothness", "metalsmooth", "metallic_smoothness")),
    ("orm", ("occlusionroughnessmetallic", "_orm", "-orm", " orm", "_arm.", "_arm_")),
    ("normal", ("normal", "nrm", "_nor", "-nor", "_n.", "_n_", "-n.")),
    ("rough", ("roughness", "rough", "_rgh")),
    ("smooth", ("smoothness", "gloss", "glossiness")),
    ("metal", ("metallic", "metalness", "_metal", "-metal", "_mtl")),
    ("color", ("albedo", "basecolor", "base_color", "base color", "diffuse", "_diff", "_col", "color",
               "_d.", "_d_", "-d.")),
    ("skip", ("_ao", "-ao", "ambientocclusion", "occlusion", "height", "displacement", "_disp", "bump",
              "emission", "emissive", "opacity", "specular", "cavity", "curvature", "mask", "ground")),
]


def norm(x):
    return "".join(ch for ch in x.lower() if ch.isalnum())


def role_of(fname):
    low = fname.lower()
    for role, words in ROLES:
        if any(w in low for w in words):
            return role
    return None


def loose_images(model_path):
    """image files near the model: its folder and subfolders, then the parent's"""
    here = os.path.dirname(os.path.abspath(model_path))
    seen, out = set(), []
    for top, depth in ((here, 3), (os.path.dirname(here), 2)):
        base = top.rstrip(os.sep).count(os.sep)
        for root, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            if root.count(os.sep) - base >= depth:
                dirs[:] = []
            for f in sorted(files):
                if f.lower().endswith(IMG_EXT) and f.lower() not in seen:
                    seen.add(f.lower())
                    out.append(os.path.join(root, f))
    return out


def has_images(mat):
    return mat.node_tree is not None and any(n.type == "TEX_IMAGE" and n.image for n in mat.node_tree.nodes)


def link_loose_textures(model_path):
    bare = [o for o in bpy.data.objects if o.type == "MESH" and not any(sl.material for sl in o.material_slots)]
    if bare and loose_images(model_path):         # parts with no material at all: give them one
        m = bpy.data.materials.new(os.path.splitext(os.path.basename(model_path))[0] or "Material")
        m.use_nodes = True
        for o in bare:
            if o.material_slots:
                for sl in o.material_slots:
                    sl.material = m
            else:
                o.data.materials.append(m)
        print(f"[import] {len(bare)} part(s) had no material: gave them '{m.name}'", flush=True)
    mats = [m for m in bpy.data.materials if m.users and m.node_tree and not has_images(m)]
    if not mats:
        return
    files = loose_images(model_path)
    if not files:
        return
    owners = {}                                   # material -> names of the objects using it
    for o in bpy.data.objects:
        if o.type == "MESH":
            for sl in o.material_slots:
                if sl.material:
                    owners.setdefault(sl.material.name, set()).update({norm(o.name), norm(o.data.name)})
    model_key = norm(os.path.splitext(os.path.basename(model_path))[0])
    # short material names (01, 02, A...) count when they start the file name: 02_BaseColor.png
    short = {m.name: norm(m.name) for m in mats if 1 <= len(norm(m.name)) < 3}
    used, left = set(), []
    for m in mats:
        keys = [k for k in [norm(m.name)] + sorted(owners.get(m.name, ())) if len(k) >= 3]
        def score(f, keys=keys, sk=short.get(m.name)):
            stem = norm(os.path.splitext(os.path.basename(f))[0])
            return sum(len(k) for k in keys if k in stem) + (3 if sk and stem.startswith(sk) and
                                                                 not stem[len(sk):len(sk) + 1].isdigit() else 0)
        found = {}
        for f in files:
            role = role_of(os.path.basename(f))
            if role in (None, "skip"):
                continue
            sc = score(f)
            if sc == 0 and len(mats) > 1:         # several materials: names must match
                continue
            if sc == 0 and model_key and model_key not in norm(os.path.basename(f)) and len(files) > 8:
                continue                          # a big folder of unrelated images
            if role not in found or sc > found[role][0]:
                found[role] = (sc, f)
        if not found:
            left.append(m)
            continue
        used.update(f for sc, f in found.values())
        wire(m, {r: f for r, (sc, f) in found.items()})
    # one material left with nothing found: the set whose names start with no other material's name
    # (BaseColor.png, Normal.png... next to 02_BaseColor.png) is its
    if len(left) == 1 and len(mats) > 1:
        others = [k for nm, k in short.items() if nm != left[0].name] + \
                 [norm(m.name) for m in mats if m is not left[0] and len(norm(m.name)) >= 3]
        found = {}
        for f in files:
            if f in used:
                continue
            stem = norm(os.path.splitext(os.path.basename(f))[0])
            if any(stem.startswith(k) for k in others):
                continue
            role = role_of(os.path.basename(f))
            if role in (None, "skip"):
                continue
            if role not in found or len(stem) < len(found[role][1]):
                found[role] = (f, stem)
        if found:
            wire(left[0], {r: f for r, (f, st) in found.items()})


def wire(m, maps):
    nt = m.node_tree
    b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if b is None:
        return
    def tex(path, data, y):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(path, check_existing=True)
        if data:
            n.image.colorspace_settings.name = "Non-Color"
        n.location = (b.location.x - 600, b.location.y + y)
        return n
    done = []
    if "color" in maps:
        t = tex(maps["color"], False, 300)
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
        done.append("colour")
    if "normal" in maps:
        nm = next((n for n in nt.nodes if n.type == "NORMAL_MAP"), None) or nt.nodes.new("ShaderNodeNormalMap")
        t = tex(maps["normal"], True, -300)
        nt.links.new(t.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
        done.append("normal")
    if "orm" in maps:                             # R occlusion, G roughness, B metallic
        t = tex(maps["orm"], True, 0)
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(t.outputs["Color"], sep.inputs[0])
        nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
        nt.links.new(sep.outputs["Blue"], b.inputs["Metallic"])
        done.append("roughness/metallic")
    elif "metal_smooth" in maps:                  # Unity: R metallic, A smoothness
        t = tex(maps["metal_smooth"], True, 0)
        t.image.alpha_mode = "CHANNEL_PACKED"
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(t.outputs["Color"], sep.inputs[0])
        nt.links.new(sep.outputs["Red"], b.inputs["Metallic"])
        inv = nt.nodes.new("ShaderNodeInvert")
        nt.links.new(t.outputs["Alpha"], inv.inputs["Color"])
        nt.links.new(inv.outputs["Color"], b.inputs["Roughness"])
        done.append("metallic/smoothness")
    else:
        if "rough" in maps:
            t = tex(maps["rough"], True, 0)
            nt.links.new(t.outputs["Color"], b.inputs["Roughness"])
            done.append("roughness")
        elif "smooth" in maps:
            t = tex(maps["smooth"], True, 0)
            inv = nt.nodes.new("ShaderNodeInvert")
            nt.links.new(t.outputs["Color"], inv.inputs["Color"])
            nt.links.new(inv.outputs["Color"], b.inputs["Roughness"])
            done.append("smoothness")
        if "metal" in maps:
            t = tex(maps["metal"], True, 150)
            nt.links.new(t.outputs["Color"], b.inputs["Metallic"])
            done.append("metallic")
    names = ", ".join(os.path.basename(f) for f in maps.values())
    print(f"[import] material {m.name}: found loose textures ({', '.join(done)}): {names}", flush=True)


# instanced collections (repeated bolts, wheels...) -> real objects the export can see
inst = [o for o in bpy.data.objects if o.instance_type == "COLLECTION" and o.instance_collection]
if inst:
    bpy.ops.object.select_all(action="DESELECT")
    for o in inst:
        o.select_set(True)
    bpy.context.view_layer.objects.active = inst[0]
    bpy.ops.object.duplicates_make_real(use_base_parent=True, use_hierarchy=True)
    print(f"[import] {len(inst)} collection instance(s) made real", flush=True)

link_loose_textures(src)

meshes = [o for o in bpy.data.objects if o.type == "MESH"]
faces = sum(len(o.data.polygons) for o in meshes)
if not meshes:
    print("[import] !! the file has no meshes")
    sys.exit(1)
# stand it on the floor, centred: many downloads have their origin somewhere odd (the top of a
# canopy, a corner), which would put the model underground or off to the side in the game
import numpy as np
from mathutils import Matrix, Vector
pts = []
bpy.context.view_layer.update()
for o in meshes:
    n = len(o.data.vertices)
    if n:
        co = np.empty(n * 3, dtype=np.float64)
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = np.array(o.matrix_world)
        w = co @ mw[:3, :3].T + mw[:3, 3]
        pts.append((w.min(0), w.max(0)))
if pts:
    lo = np.min([p[0] for p in pts], axis=0)
    hi = np.max([p[1] for p in pts], axis=0)
    move = Vector((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]))
    size = max(hi - lo)
    if size > 0 and move.length > 0.005 * size:
        for o in bpy.data.objects:
            if o.parent is None:
                o.matrix_world = Matrix.Translation(move) @ o.matrix_world
        print(f"[import] moved the model to stand on the floor, centred (by {move.x:.3g}, {move.y:.3g}, "
              f"{move.z:.3g})", flush=True)
try:
    bpy.ops.file.pack_all()              # keep the textures inside the .blend: it gets copied around
except Exception as e:
    print(f"[import] note: couldn't pack the textures into the .blend ({e})", flush=True)
bpy.ops.wm.save_as_mainfile(filepath=dst, compress=True)
print(f"[import] {len(meshes)} mesh(es), {faces} faces -> {os.path.basename(dst).replace('.tmp.blend', '')}", flush=True)
print("FORGE-IMPORT OK", flush=True)
