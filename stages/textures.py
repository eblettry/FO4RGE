"""
forge stage "textures": PNG -> Fallout 4 DDS with texconv, then check every DDS.
    forge textures projects\\rib.toml [--force]

  *_d.png -> BC7_UNORM   (colour)
  *_n.png -> BC5_UNORM   (normal, DirectX green)
  *_s.png -> BC5_UNORM   (R = specular, G = gloss)
  anything else matching: BC7_UNORM
Full mip chains. Only PNGs newer than their DDS are converted (--force does all).
[[textures.adjust]] rows (textures = base, brightness, saturation, hue) change a _d PNG's colour
on a copy in the build's _work folder (Blender does it), so your PNGs are never touched.
Output: build\\Data\\Textures\\<dir>\\. Each DDS header is read back: format, size, mip count.
"""
import fnmatch, glob, math, os, struct, subprocess, sys

FORMATS = {"_d": "BC7_UNORM", "_n": "BC5_UNORM", "_s": "BC5_UNORM"}
DXGI = {"BC7_UNORM": 98, "BC7_UNORM_SRGB": 99, "BC5_UNORM": 83, "BC5_SNORM": 84,
        "BC3_UNORM": 77, "BC1_UNORM": 71}


LEGACY = {b"DXT1": 71, b"DXT3": 74, b"DXT5": 77, b"ATI1": 80, b"BC4U": 80, b"BC4S": 81,
          b"ATI2": 83, b"BC5U": 83, b"BC5S": 84}


def fmt_for(stem, rules):
    for suf, f in rules.items():
        if stem.endswith(suf):
            return f
    return "BC7_UNORM"


def dds_info(path):
    with open(path, "rb") as f:
        h = f.read(148)
    if len(h) < 128 or h[:4] != b"DDS ":
        return None
    height, width = struct.unpack_from("<II", h, 12)
    mips = struct.unpack_from("<I", h, 28)[0] or 1
    fourcc = h[84:88]
    if fourcc == b"DX10" and len(h) >= 132:
        dxgi = struct.unpack_from("<I", h, 128)[0]
    else:
        # texconv writes BC1-BC5 with the older FourCC header for compatibility
        dxgi = LEGACY.get(fourcc)
    return dict(w=width, h=height, mips=mips, fourcc=fourcc, dxgi=dxgi)


def adjust_colours(cfg, tools, pngs, force):
    """[[textures.adjust]]: returns {png: adjusted copy}, or None on failure"""
    import json
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from forgelib import proc
    want = {}
    for row in cfg["textures"].get("adjust", []):
        base = str(row.get("textures", "")).replace("/", "\\").split("\\")[-1].strip().lower()
        if not base:
            continue
        st = {"brightness": float(row.get("brightness", 1) or 1), "saturation": float(row.get("saturation", 1) or 1),
              "hue": float(row.get("hue", 0) or 0)}
        if st != {"brightness": 1.0, "saturation": 1.0, "hue": 0.0}:
            want[base + "_d"] = st
    work = os.path.join(cfg["_build"], "_work", "adjusted")
    os.makedirs(work, exist_ok=True)
    state_p = os.path.join(work, "state.json")
    try:
        old = json.load(open(state_p, encoding="utf-8"))
    except Exception:
        old = {}
    stems = {os.path.splitext(os.path.basename(p))[0].lower(): p for p in pngs}
    for k in want:
        if k not in stems:
            print(f"[textures] !! colour adjust: no {k}.png (Texture base '{k[:-2]}' doesn't match a PNG)")
    out, items = {}, []
    for k, st in want.items():
        if k not in stems:
            continue
        src = stems[k]
        dst = os.path.join(work, os.path.basename(src))
        out[src] = dst
        if force or old.get(k) != st or not os.path.isfile(dst) or os.path.getmtime(dst) < os.path.getmtime(src):
            items.append(dict(st, name=k, src=src, dst=dst))
    changed = {k for k in set(old) | set(want) if old.get(k) != want.get(k)}
    if items:
        blender = tools.get("blender", "")
        if not os.path.isfile(blender):
            print(f"[textures] !! colour adjust needs Blender (tools.toml): '{blender}'")
            return None
        jp = os.path.join(work, "adjust.json")
        with open(jp, "w", encoding="utf-8") as f:
            json.dump({"items": items}, f)
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "forgelib", "adjust_colour.py")
        rc = proc.stream([blender, "--background", "--python-exit-code", "1", "--python", script, "--", jp], only="[textures]")
        if rc != 0 or not any(l.startswith("FORGE-ADJUST OK") for l in getattr(proc.stream, "rest", [])):
            for line in getattr(proc.stream, "rest", [])[-25:]:
                print("   ", line)
            print("[textures] !! colour adjust failed (Blender's output above)")
            return None
    with open(state_p, "w", encoding="utf-8") as f:
        json.dump(want, f)
    adjust_colours.changed = changed            # these DDS are redone even if they look up to date
    return out


def extract_from_blend(cfg, pdir, tools, src, force):
    """[textures] from_blend = true: Blender writes the PNGs from the blend's own materials"""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from forgelib import proc
    import json
    tc, nif = cfg["textures"], cfg.get("nif", {})
    blender = tools.get("blender", "")
    blend = os.path.join(pdir, nif.get("blend", ""))
    if not os.path.isfile(blender):
        print(f"[textures] !! from_blend needs Blender (tools.toml): '{blender}'")
        return 1
    parts = []
    for sh in nif.get("shapes", []):
        base = sh.get("textures", "").replace("/", "\\").split("\\")[-1]
        if base and base not in [x["base"] for x in parts]:     # shared material: once
            parts.append({"object": sh["object"], "slot": int(sh.get("material_slot", 0)), "base": base})
    search = [p if os.path.isabs(p) else os.path.join(pdir, p) for p in tc.get("search", [])]
    search.append(os.path.dirname(blend))
    work = os.path.join(cfg["_build"], "_work")
    os.makedirs(work, exist_ok=True)
    jp = os.path.join(work, "extract.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump({"out": src, "force": force, "search": search, "parts": parts,
                   "max_size": tc.get("max_size", 2048)}, f)
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "forgelib", "extract_textures.py")
    print(f"[textures] reading the textures inside {os.path.basename(blend)} with Blender...", flush=True)
    rc = proc.stream([blender, "--background", blend, "--python-exit-code", "1", "--python", script, "--", jp], only="[textures]")
    ok = rc == 0 and any(l.startswith("FORGE-EXTRACT OK") for l in getattr(proc.stream, "rest", []))
    if not ok:
        for line in getattr(proc.stream, "rest", [])[-25:]:
            print("   ", line)
        print("[textures] !! taking textures from the blend failed (Blender's output above)")
        return 1
    return 0


def run(cfg, pdir, tools, force=False):
    tc = cfg["textures"]
    shapes = cfg.get("nif", {}).get("shapes", [])
    if shapes and all(sh.get("game_material") for sh in shapes) and not cfg.get("materials", {}).get("set"):
        print("[textures] PASS nothing to make: every shape keeps its game mesh's own material and textures")
        return 0
    if tc.get("from_blend"):
        os.makedirs(os.path.join(pdir, tc["source"]), exist_ok=True)
        rc = extract_from_blend(cfg, pdir, tools, os.path.join(pdir, tc["source"]), force)
        if rc:
            return rc
    texconv = tools.get("texconv", "")
    if not texconv or not os.path.isfile(texconv):
        print(f"[textures] !! texconv not found: '{texconv}' (set texconv in tools.toml)")
        return 1
    src = os.path.join(pdir, tc["source"])
    out = os.path.join(cfg["_build"], "Data", "Textures", *tc.get("dir", "").replace("/", "\\").split("\\"))
    rules = dict(FORMATS, **tc.get("formats", {}))
    pattern = tc.get("include", "*")
    if not os.path.isdir(src):
        os.makedirs(src, exist_ok=True)
        print(f"[textures] created {src}")
        print(f"[textures] !! it was missing: put your baked PNGs ({pattern}.png) in it and run again")
        return 1
    pngs = sorted(p for p in glob.glob(os.path.join(src, "*.png"))
                  if fnmatch.fnmatch(os.path.basename(p).lower(), pattern.lower()))
    if not pngs:
        print(f"[textures] !! no PNGs matching '{pattern}' in {src}")
        return 1
    os.makedirs(out, exist_ok=True)
    adjusted = adjust_colours(cfg, tools, pngs, force)
    if adjusted is None:
        return 1
    redo = getattr(adjust_colours, "changed", set())
    problems, converted, skipped = [], 0, 0
    for png in pngs:
        stem = os.path.splitext(os.path.basename(png))[0]
        fmt = fmt_for(stem, rules)
        dds = os.path.join(out, stem + ".dds")
        png = adjusted.get(png, png)
        if (not force and stem.lower() not in redo and os.path.isfile(dds)
                and os.path.getmtime(dds) >= os.path.getmtime(png)):
            skipped += 1
        else:
            cmd = [texconv, "-nologo", "-y", "-m", "0", "-f", fmt, "-o", out, png]
            r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            if r.returncode != 0 or not os.path.isfile(dds):
                problems.append(f"{stem}: texconv failed\n{(r.stdout + r.stderr).strip()}")
                continue
            converted += 1
        info = dds_info(dds)
        if info is None:
            problems.append(f"{stem}.dds: not a DDS file")
            continue
        want = DXGI.get(fmt)
        if info["dxgi"] != want:
            problems.append(f"{stem}.dds: format {info['dxgi']}, expected {fmt} ({want})")
        full = int(math.log2(max(info["w"], info["h"]))) + 1
        if info["mips"] != full:
            problems.append(f"{stem}.dds: {info['mips']} mips, expected {full}")
        if info["w"] & (info["w"] - 1) or info["h"] & (info["h"] - 1):
            problems.append(f"{stem}.dds: {info['w']}x{info['h']} is not a power of two")
        print(f"[textures] {stem + '.dds':28s} {fmt:10s} {info['w']}x{info['h']}  {info['mips']} mips", flush=True)
    for p in problems:
        print("[textures] !!", p)
    if problems:
        print(f"[textures] FAILED ({len(problems)} problem(s))")
        return 1
    print(f"[textures] PASS {len(pngs)} DDS ({converted} converted, {skipped} up to date) in {out}")
    return 0
