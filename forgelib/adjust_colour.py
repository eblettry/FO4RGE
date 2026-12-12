"""
Run by the textures stage inside Blender (no .blend needed):
  blender --background --python-exit-code 1 --python adjust_colour.py -- job.json
job.json: {"items": [{"src": "a_d.png", "dst": "work/a_d.png",
                      "brightness": 1.0, "saturation": 1.0, "hue": 0.0}]}
brightness / saturation: multipliers (1 = as is); hue: degrees around the colour wheel
(+ turns red -> orange -> yellow -> green). Alpha is kept as it is.
"""
import bpy, json, sys
import numpy as np

job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))


def load(path):
    im = bpy.data.images.load(path, check_existing=False)
    im.colorspace_settings.name = "Non-Color"           # the values as they are in the file
    w, h = im.size
    a = np.empty(w * h * 4, dtype=np.float32)
    im.pixels.foreach_get(a)
    bpy.data.images.remove(im)
    return a.reshape(h, w, 4)


def save(arr, path):
    h, w = arr.shape[:2]
    im = bpy.data.images.new("forge_adj", w, h, alpha=True)
    im.colorspace_settings.name = "Non-Color"
    im.pixels.foreach_set(np.ascontiguousarray(arr, dtype=np.float32).ravel())
    im.filepath_raw = path
    im.file_format = "PNG"
    im.save()
    bpy.data.images.remove(im)


def rgb_to_hsv(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    s = np.where(mx > 0, d / np.maximum(mx, 1e-8), 0)
    dd = np.maximum(d, 1e-8)
    h = np.where(mx == r, ((g - b) / dd) % 6, np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4))
    h = np.where(d > 0, h / 6, 0)
    return h, s, mx


def hsv_to_rgb(h, s, v):
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    choices = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]
    out = np.zeros(h.shape + (3,), dtype=np.float32)
    for k, (r, g, b) in enumerate(choices):
        m = i == k
        out[m, 0], out[m, 1], out[m, 2] = r[m], g[m], b[m]
    return out


def mean_hex(a):
    c = np.clip(a[..., :3].reshape(-1, 3).mean(0), 0, 1)
    return "#" + "".join(f"{int(round(x * 255)):02x}" for x in c)


ok = True
for it in job["items"]:
    try:
        a = load(it["src"])
        before = mean_hex(a)
        br, sa, hu = float(it.get("brightness", 1)), float(it.get("saturation", 1)), float(it.get("hue", 0))
        rgb = np.clip(a[..., :3], 0, 1)
        h, s, v = rgb_to_hsv(rgb)
        h = (h + hu / 360.0) % 1.0
        s = np.clip(s * sa, 0, 1)
        v = np.clip(v * br, 0, 1)
        a[..., :3] = hsv_to_rgb(h, s, v)
        save(a, it["dst"])
        print(f"[textures] colour adjust {it['name']}: brightness x{br:g}, saturation x{sa:g}, "
              f"hue {hu:+g} deg  ({before} -> {mean_hex(a)})", flush=True)
    except Exception as e:
        ok = False
        print(f"[textures] !! colour adjust {it.get('name')}: {e}", flush=True)
print("FORGE-ADJUST OK" if ok else "FORGE-ADJUST FAILED", flush=True)
