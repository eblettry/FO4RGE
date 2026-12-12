"""
Collada (.dae / .zae) importer, run inside Blender (Blender 5 removed its own).
Reads meshes, the node tree (transforms, instanced nodes, skinned meshes in their bind pose),
materials with their colour, texture, transparency and bump/normal maps, and the file's
units and up axis. Animation, lights and cameras are ignored.

    import dae_import; dae_import.load(path)
"""
import bpy, os, re, zipfile, tempfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

IMG_EXT = (".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".dds", ".webp")


def log(msg):
    print(f"[import] {msg}", flush=True)


def strip_ns(root):
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]


def floats(text):
    return [float(x) for x in (text or "").split()]


def ints(text):
    return [int(x) for x in (text or "").split()]


def ref(url):
    return (url or "").lstrip("#")


class Dae:
    def __init__(self, path):
        self.path = path
        self.dir = os.path.dirname(os.path.abspath(path))
        root = ET.parse(path).getroot()
        strip_ns(root)
        self.root = root
        self.ids = {el.get("id"): el for el in root.iter() if el.get("id")}
        self.images = {}          # image id -> bpy image (or None)
        self.mats = {}            # material id -> bpy material
        self.meshes = {}          # (geometry id, binding) -> bpy mesh
        self.n_obj = 0
        self.missing = set()

    # ------------------------------------------------------------------ images
    def find_file(self, raw):
        p = unquote(raw.strip()).replace("\\", "/")
        p = re.sub(r"^file:/*", "", p)
        if re.match(r"^[A-Za-z]:/", p) is None and raw.strip().startswith("file:///"):
            p = "/" + p                                      # file:///home/... on Linux
        cands = [p] if os.path.isabs(p) else [os.path.join(self.dir, p)]
        cands.append(os.path.join(self.dir, os.path.basename(p)))
        for c in cands:
            if os.path.isfile(c):
                return c
        base = os.path.basename(p).lower()                   # anywhere near the model, by name
        stem = os.path.splitext(base)[0]
        for top in (self.dir, os.path.dirname(self.dir)):
            for d, _, files in os.walk(top):
                if d[len(top):].count(os.sep) > 3:
                    continue
                for f in files:
                    fl = f.lower()
                    if fl == base or (os.path.splitext(fl)[0] == stem and fl.endswith(IMG_EXT)):
                        return os.path.join(d, f)
        return None

    def image(self, image_id):
        if image_id in self.images:
            return self.images[image_id]
        el = self.ids.get(image_id)
        img = None
        if el is not None and el.tag == "image":
            init = el.find("init_from")
            raw = None
            if init is not None:
                r = init.find("ref")                          # Collada 1.5
                raw = r.text if r is not None else init.text
            if raw:
                f = self.find_file(raw)
                if f:
                    img = bpy.data.images.load(f, check_existing=True)
                else:
                    self.missing.add(os.path.basename(unquote(raw.strip()).replace("\\", "/")))
        self.images[image_id] = img
        return img

    def texture_image(self, tex_el, effect):
        """<texture texture="sampler sid or image id"> -> bpy image"""
        name = tex_el.get("texture")
        params = {p.get("sid"): p for p in effect.iter("newparam")}
        seen = 0
        while name in params and seen < 5:                    # sampler -> surface -> image
            p = params[name]
            seen += 1
            s = p.find("sampler2D")
            if s is not None:
                src = s.find("source")
                if src is not None:
                    name = src.text.strip()
                    continue
                inst = s.find("instance_image")               # Collada 1.5
                if inst is not None:
                    return self.image(ref(inst.get("url")))
            surf = p.find("surface")
            if surf is not None:
                init = surf.find("init_from")
                if init is not None and init.text:
                    name = init.text.strip()
                    break
            break
        return self.image(name)

    # --------------------------------------------------------------- materials
    def material(self, mat_id):
        if mat_id in self.mats:
            return self.mats[mat_id]
        mel = self.ids.get(mat_id)
        name = (mel.get("name") if mel is not None else None) or mat_id or "Material"
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        self.mats[mat_id] = m
        eff = None
        if mel is not None:
            ie = mel.find("instance_effect")
            if ie is not None:
                eff = self.ids.get(ref(ie.get("url")))
        if eff is None:
            return m
        nt = m.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            return m
        tech = None
        for t in eff.iter("technique"):
            for kind in ("phong", "blinn", "lambert", "constant"):
                if t.find(kind) is not None:
                    tech = t.find(kind)
                    break
            if tech is not None:
                break
        y = [300]

        def tex_node(img, non_color=False):
            n = nt.nodes.new("ShaderNodeTexImage")
            n.image = img
            n.location = (-600, y[0])
            y[0] -= 300
            if non_color:
                img.colorspace_settings.name = "Non-Color"
            return n

        def slot(name):
            return tech.find(name) if tech is not None else None

        diff_img = None
        d = slot("diffuse")
        if d is None:
            d = slot("emission") if tech is not None and tech.tag == "constant" else None
        if d is not None:
            t = d.find("texture")
            c = d.find("color")
            if t is not None:
                diff_img = self.texture_image(t, eff)
                if diff_img:
                    n = tex_node(diff_img)
                    nt.links.new(n.outputs["Color"], bsdf.inputs["Base Color"])
            if diff_img is None and c is not None:
                v = floats(c.text) + [1, 1, 1, 1]
                bsdf.inputs["Base Color"].default_value = v[:4]
                m.diffuse_color = v[:4]

        # transparency: <transparent> texture (often the diffuse's own alpha) or a colour/value
        tr = slot("transparent")
        tv = slot("transparency")
        if tr is not None and tr.find("texture") is not None:
            img = self.texture_image(tr.find("texture"), eff)
            if img is not None:
                n = tex_node(img) if img is not diff_img else next(
                    x for x in nt.nodes if x.type == "TEX_IMAGE" and x.image is img)
                nt.links.new(n.outputs["Alpha"] if img is diff_img or img.depth == 32 else n.outputs["Color"],
                             bsdf.inputs["Alpha"])
        elif tr is not None and tr.find("color") is not None and tv is not None and tv.find("float") is not None:
            c = floats(tr.find("color").text) + [1, 1, 1, 1]
            f = floats(tv.find("float").text)[0]
            opaque = (tr.get("opaque") or "A_ONE").upper()
            if opaque == "RGB_ZERO":
                a = 1 - f * (c[0] + c[1] + c[2]) / 3
            elif opaque == "RGB_ONE":
                a = f * (c[0] + c[1] + c[2]) / 3
            elif opaque == "A_ZERO":
                a = 1 - f * c[3]
            else:
                a = f * c[3]
            if 0.02 < a < 0.98:                           # many exporters write nonsense here: only clear cases
                bsdf.inputs["Alpha"].default_value = a

        # shininess -> roughness (rough guess: 0..128 phong exponent)
        sh = slot("shininess")
        if sh is not None and sh.find("float") is not None:
            s = floats(sh.find("float").text)[0]
            s = s / 128 if s > 1 else s
            bsdf.inputs["Roughness"].default_value = max(0.05, min(1.0, 1 - s ** 0.5))

        # bump / normal map: usually in <extra> (3ds Max, FCollada, OpenCOLLADA)
        for bump in list(eff.iter("bump")) + list(eff.iter("normal")):
            t = bump.find("texture")
            if t is None:
                continue
            img = self.texture_image(t, eff)
            if img is None:
                continue
            n = tex_node(img, non_color=True)
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nm.location = (-300, n.location[1])
            nt.links.new(n.outputs["Color"], nm.inputs["Color"])
            nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
            break
        return m

    # ------------------------------------------------------------------ meshes
    def mesh(self, geom_id, binding):
        key = (geom_id, tuple(sorted(binding.items())))
        if key in self.meshes:
            return self.meshes[key]
        g = self.ids.get(geom_id)
        me = None
        if g is not None and g.find("mesh") is not None:
            me = self.build_mesh(g, binding)
        self.meshes[key] = me
        return me

    def source(self, sid, cache):
        if sid in cache:
            return cache[sid]
        s = self.ids.get(sid)
        out = (None, 0)
        if s is not None:
            if s.tag == "vertices":                         # <vertices> wraps the POSITION source
                inp = next((i for i in s.findall("input") if i.get("semantic") == "POSITION"), None)
                out = self.source(ref(inp.get("source")), cache) if inp is not None else out
            else:
                fa = s.find("float_array")
                acc = s.find("technique_common/accessor")
                if fa is not None:
                    stride = int(acc.get("stride", 1)) if acc is not None else 1
                    out = (floats(fa.text), stride)
        cache[sid] = out
        return out

    def build_mesh(self, g, binding):
        mesh = g.find("mesh")
        cache = {}
        pos, pstride = None, 3
        vel = mesh.find("vertices")
        if vel is not None:
            for inp in vel.findall("input"):
                if inp.get("semantic") == "POSITION":
                    pos, pstride = self.source(ref(inp.get("source")), cache)
        if not pos:
            return None
        nverts = len(pos) // pstride
        coords = []
        for i in range(nverts):
            coords.extend(pos[i * pstride:i * pstride + 3])

        face_sizes, corner_v, corner_uv, face_mat = [], [], [], []
        uv_data = None
        mat_slots = []                                      # material ids in slot order
        for prim in mesh:
            if prim.tag not in ("triangles", "polylist", "polygons", "trifans", "tristrips"):
                continue
            inputs = prim.findall("input")
            if not inputs:
                continue
            stride = max(int(i.get("offset", 0)) for i in inputs) + 1
            voff = next((int(i.get("offset", 0)) for i in inputs if i.get("semantic") == "VERTEX"), None)
            if voff is None:
                continue
            uvs = sorted((int(i.get("set", 0)), i) for i in inputs if i.get("semantic") == "TEXCOORD")
            uvoff, uvsrc = None, None
            if uvs:
                uvoff = int(uvs[0][1].get("offset", 0))
                uvsrc = self.source(ref(uvs[0][1].get("source")), cache)
                if uvsrc[0] is None:
                    uvoff = None
            symbol = prim.get("material")
            if symbol:
                mid = binding.get(symbol, symbol)
            else:                                          # no symbol: the instance's only material
                mid = next(iter(binding.values()), None)
            if mid not in mat_slots:
                mat_slots.append(mid)
            mi = mat_slots.index(mid)

            polys = []                                     # list of index lists (stride-wide corners)
            if prim.tag == "triangles":
                p = ints(" ".join(x.text or "" for x in prim.findall("p")))
                n = len(p) // (stride * 3)
                polys = [p[k * stride * 3:(k + 1) * stride * 3] for k in range(n)]
            elif prim.tag == "polylist":
                vc = ints(prim.findtext("vcount"))
                p = ints(prim.findtext("p"))
                at = 0
                for c in vc:
                    polys.append(p[at:at + c * stride])
                    at += c * stride
            elif prim.tag == "polygons":
                for pe in prim.findall("p"):
                    polys.append(ints(pe.text))
                for ph in prim.findall("ph"):              # polygons with holes: outer ring only
                    pe = ph.find("p")
                    if pe is not None:
                        polys.append(ints(pe.text))
            else:                                          # trifans / tristrips -> triangles
                for pe in prim.findall("p"):
                    q = ints(pe.text)
                    cs = [q[k:k + stride] for k in range(0, len(q) - stride + 1, stride)]
                    for k in range(2, len(cs)):
                        if prim.tag == "trifans":
                            tri = [cs[0], cs[k - 1], cs[k]]
                        else:
                            tri = [cs[k - 2], cs[k - 1], cs[k]] if k % 2 == 0 else [cs[k - 1], cs[k - 2], cs[k]]
                        polys.append([x for c in tri for x in c])

            for poly in polys:
                corners = [poly[k:k + stride] for k in range(0, len(poly) - stride + 1, stride)]
                corners = [c for k, c in enumerate(corners) if k == 0 or c[voff] != corners[k - 1][voff]]
                if len(corners) > 3 and corners[-1][voff] == corners[0][voff]:
                    corners.pop()
                vids = [c[voff] for c in corners]
                if len(vids) < 3 or len(set(vids)) < 3 or max(vids) >= nverts:
                    continue
                if len(set(vids)) < len(vids):             # a vertex used twice (hole bridges): triangulate
                    pts = [Vector(coords[v * 3:v * 3 + 3]) for v in vids]
                    pieces = [[corners[a], corners[b], corners[c]] for a, b, c in tessellate_polygon([pts])]
                else:
                    pieces = [corners]
                for cs in pieces:
                    vids = [c[voff] for c in cs]
                    if len(set(vids)) < 3:
                        continue
                    face_sizes.append(len(vids))
                    corner_v.extend(vids)
                    face_mat.append(mi)
                    if uvoff is not None:
                        data, st = uvsrc
                        for c in cs:
                            k = c[uvoff] * st
                            corner_uv.extend(data[k:k + 2] if k + 1 < len(data) else (0.0, 0.0))
                        uv_data = True
                    else:
                        corner_uv.extend([0.0, 0.0] * len(vids))

        if not face_sizes:
            return None
        me = bpy.data.meshes.new(g.get("name") or g.get("id") or "mesh")
        me.vertices.add(nverts)
        me.vertices.foreach_set("co", coords)
        me.loops.add(len(corner_v))
        me.loops.foreach_set("vertex_index", corner_v)
        me.polygons.add(len(face_sizes))
        starts, at = [], 0
        for s in face_sizes:
            starts.append(at)
            at += s
        me.polygons.foreach_set("loop_start", starts)
        me.polygons.foreach_set("material_index", face_mat)
        if uv_data:
            uvl = me.uv_layers.new(name="UVMap")
            uvl.data.foreach_set("uv", corner_uv)
        for mid in mat_slots:
            me.materials.append(self.material(mid) if mid else None)
        me.validate(clean_customdata=False)
        me.update()
        return me

    # ------------------------------------------------------------------- nodes
    def node_matrix(self, node):
        m = Matrix.Identity(4)
        for t in node:
            v = floats(t.text) if t.text else []
            if t.tag == "matrix" and len(v) == 16:
                m = m @ Matrix([v[0:4], v[4:8], v[8:12], v[12:16]])
            elif t.tag == "translate" and len(v) == 3:
                m = m @ Matrix.Translation(v)
            elif t.tag == "rotate" and len(v) == 4 and any(v[:3]):
                m = m @ Matrix.Rotation(v[3] * 3.141592653589793 / 180, 4, Vector(v[:3]).normalized())
            elif t.tag == "scale" and len(v) == 3:
                m = m @ Matrix.Diagonal((v[0], v[1], v[2], 1))
        return m

    def binding(self, inst):
        b = {}
        for im in inst.iter("instance_material"):
            b[im.get("symbol")] = ref(im.get("target"))
        return b

    def place(self, me, matrix, name, coll):
        ob = bpy.data.objects.new(name or me.name, me)
        ob.matrix_world = matrix
        coll.objects.link(ob)
        self.n_obj += 1

    def walk(self, node, parent_m, coll, depth=0):
        if depth > 64:
            return
        m = parent_m @ self.node_matrix(node)
        name = node.get("name") or node.get("id")
        for inst in node.findall("instance_geometry"):
            me = self.mesh(ref(inst.get("url")), self.binding(inst))
            if me:
                self.place(me, m, name, coll)
        for inst in node.findall("instance_controller"):      # skinned / morphed: bind-pose mesh
            ctl = self.ids.get(ref(inst.get("url")))
            if ctl is None:
                continue
            sk = ctl.find("skin")
            mo = ctl.find("morph")
            src = sk if sk is not None else mo
            if src is None:
                continue
            gid = ref(src.get("source"))
            while gid in self.ids and self.ids[gid].tag == "controller":   # morph of a skin etc.
                inner = self.ids[gid].find("skin")
                if inner is None:
                    inner = self.ids[gid].find("morph")
                gid = ref(inner.get("source")) if inner is not None else ""
            me = self.mesh(gid, self.binding(inst))
            if me:
                bsm = floats(sk.findtext("bind_shape_matrix")) if sk is not None else []
                bm = Matrix([bsm[0:4], bsm[4:8], bsm[8:12], bsm[12:16]]) if len(bsm) == 16 else Matrix.Identity(4)
                self.place(me, m @ bm, name, coll)
        for inst in node.findall("instance_node"):
            target = self.ids.get(ref(inst.get("url")))
            if target is not None and target.tag == "node":
                self.walk(target, m, coll, depth + 1)
        for child in node.findall("node"):
            self.walk(child, m, coll, depth + 1)

    def axis_matrix(self):
        up = (self.root.findtext("asset/up_axis") or "Y_UP").strip().upper()
        unit = self.root.find("asset/unit")
        scale = float(unit.get("meter", 1)) if unit is not None and unit.get("meter") else 1.0
        if up == "Y_UP":
            rot = Matrix.Rotation(3.141592653589793 / 2, 4, "X")
        elif up == "X_UP":
            rot = Matrix(((0, -1, 0, 0), (0, 0, -1, 0), (1, 0, 0, 0), (0, 0, 0, 1)))
        else:
            rot = Matrix.Identity(4)
        return Matrix.Scale(scale, 4) @ rot, up, scale

    def run(self):
        coll = bpy.context.scene.collection
        top, up, scale = self.axis_matrix()
        scene = None
        isv = self.root.find("scene/instance_visual_scene")
        if isv is not None:
            scene = self.ids.get(ref(isv.get("url")))
        if scene is None:
            scene = self.root.find("library_visual_scenes/visual_scene")
        if scene is not None:
            for node in scene.findall("node"):
                self.walk(node, top, coll)
        if self.n_obj == 0:                                  # no usable scene: every geometry once
            for g in self.root.iter("geometry"):
                me = self.mesh(g.get("id"), {})
                if me:
                    self.place(me, top, g.get("name"), coll)
        log(f"Collada: {self.n_obj} object(s), {len(self.mats)} material(s), up axis {up}"
            + (f", unit {scale:g} m" if scale != 1 else ""))
        if self.n_obj == 0:
            log("!! the .dae has no meshes in it (only cameras, lights or animation?)")
        if self.missing:
            log("!! textures the .dae names but that aren't next to it: " + ", ".join(sorted(self.missing)[:10]))
        return self.n_obj


def load(path):
    """import a .dae (or a .zae zip holding one) into the current scene; returns the object count"""
    if path.lower().endswith(".zae") or zipfile.is_zipfile(path):
        tmp = tempfile.mkdtemp(prefix="fo4rge_zae_")
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():                           # no paths outside the temp folder
                if os.path.isabs(n) or ".." in n.replace("\\", "/").split("/"):
                    continue
                z.extract(n, tmp)
        dae = None
        man = os.path.join(tmp, "manifest.xml")
        if os.path.isfile(man):
            try:
                r = ET.parse(man).getroot()
                strip_ns(r)
                d = r.findtext("dae_root")
                if d:
                    dae = os.path.join(tmp, unquote(d.strip()))
            except ET.ParseError:
                pass
        if not dae or not os.path.isfile(dae):
            dae = next((os.path.join(d, f) for d, _, fs in os.walk(tmp) for f in fs
                        if f.lower().endswith(".dae")), None)
        if not dae:
            log("!! no .dae file inside the .zae")
            return 0
        path = dae
    return Dae(path).run()
