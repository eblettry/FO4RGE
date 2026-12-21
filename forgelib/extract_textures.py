"""
Runs inside Blender for the textures stage when [textures] from_blend = true:
    blender --background <file.blend> --python extract_textures.py -- <job.json>

For every mesh part in the project it follows that material's nodes to its images and writes the
PNGs the textures stage converts:
  <base>_d.png  colour     <- Principled "Base Color" image (or its flat colour)
  <base>_n.png  normal     <- image behind a Normal Map node, green flipped (Blender/OpenGL ->
                              Fallout 4/DirectX); flat if none
  <base>_s.png  R specular, G gloss <- 1 - "Roughness" image (or value)
Sizes become powers of two (max 2048). Broken image paths are looked up by file name in the
search folders. A PNG newer than the .blend is left alone (it's yours, or already extracted).
"""
import bpy, json, math, os, re, sys

import numpy as np

job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
OUT, FORCE, SEARCH = job["out"], job.get("force", False), job.get("search", [])
MAXSIZE = int(job.get("max_size", 2048))
SPEC = float(job.get("specular", 0.3))
os.makedirs(OUT, exist_ok=True)
blend_time = os.path.getmtime(bpy.data.filepath)
IMG_EXT = (".dds", ".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".exr", ".hdr", ".webp")
problems, written, kept = [], 0, 0
_index = None


def log(*a):
    print("[textures]", *a, flush=True)


def file_index():
    """every image file under the search folders, by lower-case name and by stem"""
    global _index
    if _index is None:
        _index = {}
        for root in SEARCH:
            for dp, dn, fn in os.walk(root):
                dn[:] = [d for d in dn if not d.startswith(".")][:200]
                for f in fn:
                    if f.lower().endswith(IMG_EXT):
                        p = os.path.join(dp, f)
                        _index.setdefault(f.lower(), p)
                        _index.setdefault("stem:" + os.path.splitext(f)[0].lower(), p)
    return _index


# generic image names (Albedo.png, Normal.png...) and how texture sets name the same map
ROLES = {
    "colour": ("albedo", "alb", "basecolor", "base_color", "basecolour", "diffuse", "diff", "color",
               "colour", "col", "d"),
    "normal": ("normal", "nml", "nrm", "norm", "normalgl", "normaldx", "normal_directx", "normal_opengl", "n"),
    "rough": ("roughness", "rough", "rgh"),
    "metal": ("metallic", "metalness", "metal", "met"),
    "ao": ("ambientocclusion", "ambient_occlusion", "occlusion", "ao"),
    "height": ("height", "hgt", "displacement", "disp", "bump"),
    "alpha": ("opacity", "alpha", "mask"),
    "emit": ("emissive", "emission", "emit", "glow"),
}


def by_role(name):
    """a missing image with a generic name (Albedo.png): the one file in the search folders whose
    name ends the same way for that map (GarageDoorALB.png, Wood_BaseColor.png...), or None"""
    stem = re.sub(r"[^a-z0-9_]", "", os.path.splitext(name)[0].lower())
    role = next((k for k, al in ROLES.items() if stem in al), None)
    if role is None:
        return None
    found = {}
    for k, p in file_index().items():
        if not k.startswith("stem:"):
            continue
        st = k[5:]
        for al in sorted(ROLES[role], key=len, reverse=True):
            if st.endswith(al) and (len(al) >= 2 or st[:-1].endswith(("_", "-", " "))):
                found.setdefault(os.path.dirname(p), []).append(p)
                break
    # one per folder; the blend's own folder first
    for root in SEARCH:
        for d, ps in found.items():
            if os.path.normcase(d) == os.path.normcase(root) and len(set(ps)) == 1:
                return ps[0]
    for d, ps in sorted(found.items()):
        if len(set(ps)) == 1:
            return ps[0]
    return None


def sibling(img, role):
    """an image next to img's file, named as it but for the map (GarageDoorALB.png ->
    GarageDoorNML.png), loaded; or None. For texture sets whose other maps the blend doesn't use."""
    try:
        fp = bpy.path.abspath(img.filepath)
    except Exception:
        return None
    d, stem = os.path.dirname(fp), os.path.splitext(os.path.basename(fp))[0]
    if not os.path.isdir(d):
        return None
    low = stem.lower()
    al = next((a for a in sorted(ROLES["colour"], key=len, reverse=True)
               if low.endswith(a) and (len(a) >= 2 or low[:-1].endswith(("_", "-", " ")))), None)
    if al is None:
        return None
    pre = low[:-len(al)]
    for f in sorted(os.listdir(d)):
        st, ext = os.path.splitext(f.lower())
        if ext in IMG_EXT and st.startswith(pre) and st[len(pre):] in ROLES[role] and \
                (len(st[len(pre):]) >= 2 or pre.endswith(("_", "-", " "))):
            try:
                im = bpy.data.images.load(os.path.join(d, f), check_existing=True)
                im.colorspace_settings.name = "Non-Color"
                return im if loaded(im) else None
            except Exception:
                return None
    return None


def loaded(img):
    try:
        return img is not None and img.size[0] > 0 and len(img.pixels) > 0
    except Exception:
        return False


def resolve(img):
    """make sure the image has pixels; repair its path if the file isn't where it says"""
    if img is None:
        return None
    if loaded(img):
        return img
    raw = img.filepath.replace("\\", "/").rstrip("/")
    name = os.path.basename(raw)
    idx = file_index()
    hit = idx.get(name.lower()) or idx.get("stem:" + os.path.splitext(name)[0].lower()) or by_role(name)
    if hit:
        img.filepath = hit
        try:
            img.reload()
        except Exception:
            pass
        if loaded(img):
            log(f"found {name} at {hit}")
            return img
    problems.append(f"image '{name or img.name}' not found (blend says {img.filepath}); "
                    f"searched: {', '.join(SEARCH) or 'nothing'}")
    return None


def upstream(socket, want=("TEX_IMAGE",), depth=0, seen=None):
    """first node of a wanted type feeding this socket"""
    seen = seen if seen is not None else set()
    if socket is None or not socket.is_linked or depth > 10:
        return None
    for link in socket.links:
        n = link.from_node
        if n.name in seen:
            continue
        seen.add(n.name)
        if n.type in want:
            return n
        if n.type == "BUMP":            # height map, not a normal map
            continue
        for inp in n.inputs:
            r = upstream(inp, want, depth + 1, seen)
            if r is not None:
                return r
    return None


def principled(mat):
    if not mat or not mat.node_tree:
        return None
    out = next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) \
        or next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is not None:
        b = upstream(out.inputs.get("Surface"), ("BSDF_PRINCIPLED",))
        if b is not None:
            return b
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def pow2(n):
    return max(4, min(MAXSIZE, 2 ** int(round(math.log2(max(n, 1))))))


def pixels(img, w, h):
    """float RGBA array (h, w, 4) of img resized to w x h"""
    tmp = img.copy()
    if tuple(tmp.size) != (w, h):
        tmp.scale(w, h)
    a = np.empty(w * h * 4, dtype=np.float32)
    tmp.pixels.foreach_get(a)
    bpy.data.images.remove(tmp)
    return a.reshape(h, w, 4)


def save(arr, path):
    h, w = arr.shape[:2]
    im = bpy.data.images.new("forge_out", w, h, alpha=True)
    im.colorspace_settings.name = "Non-Color"         # write the values as they are
    im.pixels.foreach_set(np.ascontiguousarray(arr, dtype=np.float32).ravel())
    im.filepath_raw = path
    im.file_format = "PNG"
    im.save()
    bpy.data.images.remove(im)


def to_srgb(c):
    return [((x * 12.92) if x <= 0.0031308 else (1.055 * x ** (1 / 2.4) - 0.055)) for x in c[:3]]


# maps written as flat stand-ins (no image, or its file was missing): made again on every build,
# so an image found later (or a fix in FO4RGE) gets used even though the blend didn't change
FLAT_LIST = os.path.join(OUT, "forge_flat.json")
try:
    with open(FLAT_LIST) as _f:
        FLAT = set(json.load(_f))
except (OSError, ValueError):
    FLAT = set()


_STAND = {}


def _stand_in(path):
    """a 64x64 colour map: a flat stand-in from a build before the list above was kept (and the
    normal and gloss maps of its set): made again"""
    import struct
    m = re.match(r"^(.*)_[dns]\.png$", path, re.I)
    if not m:
        return False
    if m.group(1) in _STAND:                    # decided once per set, before any map is rewritten
        return _STAND[m.group(1)]
    _STAND[m.group(1)] = False
    try:
        with open(m.group(1) + "_d.png", "rb") as f:
            head = f.read(24)
        _STAND[m.group(1)] = head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:24]) == (64, 64)
        return _STAND[m.group(1)]
    except OSError:
        return False


def fresh(path):
    return not FORCE and os.path.basename(path) not in FLAT and os.path.isfile(path) \
        and os.path.getmtime(path) >= blend_time and not _stand_in(path)


CHANNELS = {"red": 0, "r": 0, "green": 1, "g": 1, "blue": 2, "b": 2, "alpha": 3, "a": 3}


def map_channel(sock, depth=0):
    """(image node, channel, inverted) feeding a grey input such as Roughness or Metallic. glTF
    models pack them in one image (R = occlusion, G = roughness, B = metallic) split by a Separate
    Color node; Unity's smoothness is roughness upside down (an Invert node)"""
    if sock is None or not sock.is_linked or depth > 10:
        return None, 0, False
    link = sock.links[0]
    n, out = link.from_node, link.from_socket.name.lower()
    if n.type == "TEX_IMAGE":
        return n, 3 if out == "alpha" else 0, False
    if n.type in ("SEPARATE_COLOR", "SEPRGB", "SEPARATE_RGB"):
        img, _, inv = map_channel(n.inputs[0], depth + 1)
        return img, CHANNELS.get(out, 0), inv
    flip = (n.type == "INVERT" and not n.inputs[0].is_linked and n.inputs[0].default_value > 0.5) or \
           (n.type == "MATH" and n.operation == "SUBTRACT" and not n.inputs[0].is_linked
            and abs(n.inputs[0].default_value - 1.0) < 1e-3)
    for inp in n.inputs:                       # math, invert, reroute...: follow the first linked input
        if inp.is_linked:
            img, ch, inv = map_channel(inp, depth + 1)
            return img, ch, inv != flip
    return None, 0, False


def grey_map(b, name, w, h):
    """float (h, w) array of a Principled grey input's image channel, or None"""
    sock = b.inputs.get(name) if b else None
    node, ch, inv = map_channel(sock)
    img = resolve(node.image) if node is not None and node.image else None
    if img is None:
        return None
    v = pixels(img, w, h)[..., ch]
    return 1.0 - v if inv else v


def spec_channel(b, w, h):
    """the _s red channel (how shiny): from a Specular map when there is one (Blender's
    default level 0.5 -> FO4RGE's usual 0.3), else the flat SPEC value; metal parts
    (Metallic map or value) go up towards 0.9, like vanilla metal"""
    sp = grey_map(b, "Specular IOR Level", w, h)
    spec = SPEC if sp is None else np.clip(sp * (SPEC / 0.5), 0.0, 1.0)
    met = grey_map(b, "Metallic", w, h)
    if met is None:
        m_in = b.inputs.get("Metallic") if b else None
        met = float(m_in.default_value) if m_in is not None and not m_in.is_linked else 0.0
    return np.clip(spec + (0.9 - spec) * np.clip(met, 0.0, 1.0), 0.0, 1.0)


def socket_colour(sock, depth=0):
    """the plain colour a socket ends up with (linear RGBA), following RGB, Mix and similar
    nodes; None when it depends on something that isn't a plain colour"""
    if sock is None or depth > 12:
        return None
    if not sock.is_linked:
        v = getattr(sock, "default_value", None)
        try:
            v = list(v)
        except TypeError:
            return [float(v)] * 3 + [1.0] if v is not None else None
        return (v + [1.0])[:4] if len(v) >= 3 else None
    n = sock.links[0].from_node
    if n.type == "RGB":
        return list(n.outputs[0].default_value)
    if n.type == "RGBTOBW":                                    # greyscale of its input
        c = socket_colour(n.inputs[0], depth + 1)
        if c is None:
            return None
        v = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        return [v, v, v, 1.0]
    if n.type == "VALTORGB":                                   # colour ramp: its typical colour
        fac = n.inputs[0]
        if fac.is_linked:
            # driven by noise/textures: these mostly give 0.35-0.65, so average that span
            pts = [0.35 + 0.05 * i for i in range(7)]
        else:
            pts = [float(fac.default_value)]
        cs = [list(n.color_ramp.evaluate(t)) for t in pts]
        return [sum(c[i] for c in cs) / len(cs) for i in range(4)]
    if n.type in ("MIX", "MIX_RGB"):
        fac = n.inputs[0]
        f = float(fac.default_value) if not fac.is_linked else 0.5
        cols = [i for i in n.inputs if i.type == "RGBA" and i.enabled]
        a, b = (socket_colour(cols[0], depth + 1), socket_colour(cols[1], depth + 1)) if len(cols) >= 2 else (None, None)
        if a is None or b is None:
            return a or b
        if getattr(n, "blend_type", "MIX") == "MULTIPLY":
            return [a[i] * (1 - f + f * b[i]) for i in range(3)] + [1.0]
        return [a[i] * (1 - f) + b[i] * f for i in range(3)] + [1.0]
    if n.type in ("HUE_SAT", "BRIGHTCONTRAST", "GAMMA", "INVERT", "CURVE_RGB", "REROUTE", "SEPARATE_COLOR"):
        inp = n.inputs.get("Color") or n.inputs.get("Image") or n.inputs[0]
        return socket_colour(inp, depth + 1)
    return None


def shader_colour(mat):
    """the plain colour of a material whose shader isn't a textured Principled BSDF: follows the
    output through Mix/Add shaders to Principled, Diffuse, Glossy, Emission... colour inputs"""
    if mat is None or mat.node_tree is None:
        return None
    out = next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) \
        or next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        return None

    def walk(sock, depth=0):
        if sock is None or not sock.is_linked or depth > 10:
            return None
        n = sock.links[0].from_node
        if n.type in ("MIX_SHADER", "ADD_SHADER"):
            for i in n.inputs:
                if i.type == "SHADER":
                    c = walk(i, depth + 1)
                    if c is not None:
                        return c
            return None
        for name in ("Base Color", "Color"):
            if name in n.inputs:
                return socket_colour(n.inputs[name])
        return None
    return walk(out.inputs.get("Surface"))


def normal_kind(a):
    """'normal' for a real (bluish) normal map; else 'grey bump' or 'colour', which Maya files
    often wire into the Normal Map node (their bump textures)"""
    r, g, b = a[..., 0].mean(), a[..., 1].mean(), a[..., 2].mean()
    grey = float(np.abs(a[..., 0] - a[..., 1]).mean() + np.abs(a[..., 1] - a[..., 2]).mean()) < 0.03
    if grey:
        return "grey bump"
    if b > 0.65 and abs(r - 0.5) < 0.15 and abs(g - 0.5) < 0.15:
        return "normal"
    return "colour"


def height_to_normal(a, strength=None):
    """tangent-space normal map (OpenGL, 0..1) from the brightness of a height/bump image"""
    h, w = a.shape[:2]
    hgt = (0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]).astype(np.float32)
    k = strength if strength is not None else max(w, h) / 128.0
    # wrap at the edges: the texture tiles. rows run bottom-up (Blender), so axis 0 is +v
    dx = (np.roll(hgt, -1, axis=1) - np.roll(hgt, 1, axis=1)) * 0.5 * k
    dy = (np.roll(hgt, -1, axis=0) - np.roll(hgt, 1, axis=0)) * 0.5 * k
    nz = 1.0 / np.sqrt(dx * dx + dy * dy + 1.0)
    out = np.empty((h, w, 4), dtype=np.float32)
    out[..., 0] = -dx * nz * 0.5 + 0.5
    out[..., 1] = -dy * nz * 0.5 + 0.5
    out[..., 2] = nz * 0.5 + 0.5
    out[..., 3] = 1.0
    return out


def flat(w, h, rgba):
    a = np.empty((h, w, 4), dtype=np.float32)
    a[:] = rgba
    return a


ALPHA_KINDS = os.path.join(OUT, "forge_alpha.json")


def alpha_kinds():
    try:
        with open(ALPHA_KINDS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def glass_done(base, opacity):
    """glass made at this FO4RGE's opacity (older glass is made again); the opacity is
    kept for the materials stage, which puts it in the bgsm's Alpha"""
    kinds = alpha_kinds()
    kinds["_glass_v3"] = sorted(set(kinds.get("_glass_v3", [])) | {base})
    kinds.setdefault("_glass_alpha", {})[base] = round(float(opacity), 3)
    with open(ALPHA_KINDS, "w") as f:
        json.dump(kinds, f, indent=1)


def record_alpha(base, a):
    """partly see-through (glass: 'soft') or cut out (leaves, fences: 'cutout')? Saved for the
    materials stage, which blends the first and cuts the second (a cut-out deletes glass)"""
    mid, clear = float(((a > 0.1) & (a < 0.9)).mean()), float((a <= 0.1).mean())
    kind = "soft" if mid >= 0.01 and mid >= clear else "cutout"
    kinds = alpha_kinds()
    kinds[base] = kind
    with open(ALPHA_KINDS, "w") as f:
        json.dump(kinds, f, indent=1)
    return kind


def hidden_faces(o, slot, alpha):
    """how much of the part (by area) has a fully clear texture under it: faces the game won't draw at
    all once its material cuts out clear pixels. Holes in a fence or a leaf card are partial; a whole
    face clear is nearly always an alpha channel that holds a mask, not see-through"""
    me = o.data
    uv = me.uv_layers.active
    if uv is None:
        return 0.0
    h, w = alpha.shape
    tot = hid = 0.0
    for p in me.polygons:
        if len(o.material_slots) > 1 and p.material_index != slot:
            continue
        pts = [uv.data[i].uv for i in p.loop_indices]
        cu, cv = sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)
        pts = [(cu + (q[0] - cu) * 0.8, cv + (q[1] - cv) * 0.8) for q in pts] + [(cu, cv)]
        clear = all(alpha[min(h - 1, max(0, int((v % 1.0) * h))), min(w - 1, max(0, int((u % 1.0) * w)))] < 0.5
                    for u, v in pts)
        tot += p.area
        hid += p.area if clear else 0.0
    return hid / tot if tot else 0.0


def warn_hidden(o, slot, base, alpha):
    f = hidden_faces(o, slot, alpha)
    if f >= 0.02:
        log(f"!! {base}: {f * 100:.0f}% of {o.name}'s surface has a fully clear texture and won't show in "
            f"game if its material cuts out (Cut out in Materials > Material sets). The model's alpha "
            f"channel is probably a mask, not see-through: untick Cut out for this set")


for part in job["parts"]:
    o = bpy.data.objects.get(part["object"])
    base = part["base"]
    if o is None or o.type != "MESH":
        problems.append(f"object '{part['object']}' not in the blend")
        continue
    slot = part.get("slot", 0)
    mat = o.material_slots[slot].material if slot < len(o.material_slots) else None
    paths = {k: os.path.join(OUT, f"{base}_{k}.png") for k in "dns"}
    _bb = principled(mat)
    _glass = _bb is not None and _bb.inputs.get("Alpha") is not None and not _bb.inputs["Alpha"].is_linked \
        and _bb.inputs["Alpha"].default_value < 0.95 and (base not in alpha_kinds() or base not in alpha_kinds().get("_glass_v3", []))
    if all(fresh(p) for p in paths.values()) and not _glass:     # (glass an older FO4RGE made solid: redone)
        kept += 3
        bb = principled(mat)
        if bb is not None and bb.inputs.get("Alpha") is not None and bb.inputs["Alpha"].is_linked \
                and base not in alpha_kinds():         # made by an older FO4RGE: classify it now
            im = bpy.data.images.load(paths["d"])
            record_alpha(base, pixels(im, 256, 256)[..., 3])
            bpy.data.images.remove(im)
        if bb is not None and bb.inputs.get("Alpha") is not None and bb.inputs["Alpha"].is_linked:
            im = bpy.data.images.load(paths["d"])
            warn_hidden(o, slot, base, pixels(im, 512, 512)[..., 3])
            bpy.data.images.remove(im)
        continue
    b = principled(mat)
    # ---- colour
    col_node = upstream(b.inputs.get("Base Color")) if b else None
    if col_node is None and mat and mat.node_tree:   # not Principled: any colour image
        col_node = next((n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image
                         and n.image.colorspace_settings.name != "Non-Color"), None)
    col_img = resolve(col_node.image) if col_node is not None else None
    if col_img is not None:
        w, h = pow2(col_img.size[0]), pow2(col_img.size[1])
        if max(col_img.size[0], col_img.size[1]) > MAXSIZE:
            print(f"[textures] {base}: {col_img.name} is {col_img.size[0]}x{col_img.size[1]}, made {w}x{h} "
                  f"(Largest size in Textures is {MAXSIZE}; set it to {max(col_img.size[0], col_img.size[1])} "
                  "to keep the full detail)", flush=True)
    else:
        w = h = 64
    src = f"{col_img.name} {col_img.size[0]}x{col_img.size[1]}" if col_img else None
    if not fresh(paths["d"]):
        if col_img is not None:
            d = pixels(col_img, w, h)
            # float/16-bit images come out of Blender in linear values: back to normal (sRGB)
            # colour, or the texture turns dark and oversaturated (skin goes yellow/orange)
            if col_img.is_float and col_img.colorspace_settings.name not in ("Non-Color", "Raw"):
                c = np.clip(d[..., :3], 0.0, 1.0)
                d[..., :3] = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)
                src += ", float image converted to sRGB"
        else:
            c = shader_colour(mat)
            if c is None:
                c = list(b.inputs["Base Color"].default_value) if b else \
                    list(mat.diffuse_color if mat else (0.8, 0.8, 0.8, 1))
            d = flat(w, h, to_srgb(c) + [1.0])
            FLAT.add(os.path.basename(paths["d"]))
            src = "flat colour (no image) " + "#%02x%02x%02x" % tuple(int(round(x * 255)) for x in to_srgb(c))
        # see-through parts: the game reads them from the colour texture's alpha channel, but
        # Blender files often keep them in a separate image (hair_alpha.png...) wired to Alpha
        a_in = b.inputs.get("Alpha") if b else None
        if a_in is not None and a_in.is_linked:
            link = a_in.links[0]
            a_node = link.from_node if link.from_node.type == "TEX_IMAGE" else upstream(a_in)
            use_alpha_ch = link.from_node.type == "TEX_IMAGE" and link.from_socket.name == "Alpha"
            if a_node is not None and not (a_node == col_node and use_alpha_ch):
                a_img = resolve(a_node.image) if a_node.image else None
                if a_img is not None:
                    ap = pixels(a_img, w, h)
                    d[..., 3] = ap[..., 3] if use_alpha_ch else ap[..., 0]
                    src = (src or "") + f"; see-through from {a_img.name} ({'alpha' if use_alpha_ch else 'grey'})"
                    kind = record_alpha(base, d[..., 3])
                    src += f", {'partly see-through: blended' if kind == 'soft' else 'cut out'}"
        elif a_in is not None and a_in.default_value < 0.95:
            # see-through all over by the material's Alpha, no image (glass, a canopy): blended
            # (at least 27% opaque: fainter glass reads as no glass at all in the game's light)
            # The opacity goes in the material (bgsm Alpha), the texture stays solid: the way
            # the RIB glass works in game (a see-through texture came out invisible)
            av = max(0.27, float(a_in.default_value))
            d[..., 3] = 1.0
            kinds = alpha_kinds(); kinds[base] = "soft"
            with open(ALPHA_KINDS, "w") as f:
                json.dump(kinds, f, indent=1)
            glass_done(base, av)
            src = (src or "") + f"; see-through all over ({av:.0%} opaque, the material's Alpha): glass, blended"
        if a_in is not None and a_in.is_linked:
            warn_hidden(o, slot, base, d[..., 3])
        if col_img is not None:
            FLAT.discard(os.path.basename(paths["d"]))
        save(d, paths["d"]); written += 1
    # ---- normal (DirectX: green flipped)
    nsrc = "flat"
    if not fresh(paths["n"]):
        nm = upstream(b.inputs.get("Normal"), ("NORMAL_MAP",)) if b else None
        n_img = None
        if nm is not None:
            tn = upstream(nm.inputs.get("Color"))
            n_img = resolve(tn.image) if tn is not None else None
        found_n = False
        if n_img is None and nm is None and col_img is not None:
            n_img = sibling(col_img, "normal")      # the set's normal map, not wired in the blend
            found_n = n_img is not None
        if n_img is not None:
            n = pixels(n_img, pow2(n_img.size[0]), pow2(n_img.size[1]))
            kind = normal_kind(n)
            if kind != "normal":
                n = height_to_normal(n)
            n[..., 1] = 1.0 - n[..., 1]
            n[..., 3] = 1.0
            nsrc = (f"{n_img.name}" + (" (found next to the colour map; the blend doesn't use it)" if found_n else "")
                    + ", green flipped") if kind == "normal" else \
                f"{n_img.name} is a {kind} image, not a normal map: made a normal map from its brightness"
        else:
            n = flat(w, h, [0.5, 0.5, 1.0, 1.0])
            FLAT.add(os.path.basename(paths["n"]))
        if n_img is not None:
            FLAT.discard(os.path.basename(paths["n"]))
        save(n, paths["n"]); written += 1
    # ---- specular/gloss
    if not fresh(paths["s"]):
        r_in = b.inputs.get("Roughness") if b else None
        r_node, r_ch, r_inv = map_channel(r_in)
        r_img = resolve(r_node.image) if r_node is not None and r_node.image else None
        if r_img is not None:
            r = pixels(r_img, pow2(r_img.size[0]), pow2(r_img.size[1]))
            s = np.zeros_like(r)
            s[..., 0] = spec_channel(b, r.shape[1], r.shape[0])
            s[..., 1] = r[..., r_ch] if r_inv else 1.0 - r[..., r_ch]      # gloss = 1 - roughness
            s[..., 3] = 1.0
            if r_ch:
                print(f"[textures] {base}: roughness from the {'RGBA'[r_ch]} channel of {r_img.name}", flush=True)
        else:
            rough = float(r_in.default_value) if r_in is not None else 0.6
            s = flat(w, h, [SPEC, 1.0 - rough, 0.0, 1.0])
            s[..., 0] = spec_channel(b, w, h)
        save(s, paths["s"]); written += 1
    log(f"{base}: colour {src or 'kept'}; normal {nsrc}")
    # what Blender adds on top of the image that the game won't see
    if b is not None and col_node is not None:
        bc = b.inputs.get("Base Color")
        between = bc.links[0].from_node if bc is not None and bc.is_linked else None
        if between is not None and between != col_node:
            log(f"note: {base}: in Blender the colour image passes through a "
                f"'{between.label or between.name}' node ({between.type.lower()}), which may tint it; "
                "the game shows the plain image")
    if b is not None:
        sss = b.inputs.get("Subsurface Weight") or b.inputs.get("Subsurface")
        if sss is not None and not sss.is_linked and float(sss.default_value) > 0.05:
            log(f"note: {base}: uses subsurface scattering ({float(sss.default_value):.2f}), which makes "
                "skin look warmer/pinker in Blender than the game will")

errors = [p for p in problems if "not in the blend" in p]
for p in problems:
    log("!!" if p in errors else "note:", p + ("" if p in errors else " -> used a flat default"))
try:
    with open(FLAT_LIST, "w") as _f:
        json.dump(sorted(FLAT), _f)
except OSError:
    pass
log(f"from blend: {written} PNG(s) written, {kept} up to date")
print("FORGE-EXTRACT " + ("FAIL" if errors else "OK"), flush=True)
