"""
forge stage "materials": write every .bgsm for every skin from the project file.
    forge materials projects\\rib.toml

For each [[materials.set]] and each skin it writes build\\Data\\Materials\\<dir>\\<name><suffix>.bgsm.
Starting point per file: your existing .bgsm in templates_from (so hand-tuned settings such as the
glass alpha are kept), else Material Editor's defaults. Then forge sets what it owns: the texture
paths, shadows, and anything the set lists under [materials.set.bgsm]. Each file is read back
and checked, and missing .dds files are reported.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forgelib import bgsm, bgem

# project-file key -> BGSM field (for the [materials.set.bgsm] table)
EASY = {"alpha": "Alpha", "alpha_blend": "AlphaBlendMode", "alpha_test": "AlphaTest",
        "alpha_test_ref": "AlphaTestRef", "two_sided": "TwoSided", "specular": "SpecularEnabled",
        "specular_mult": "SpecularMult", "smoothness": "Smoothness", "cast_shadows": "CastShadows",
        "receive_shadows": "ReceiveShadows", "glowmap": "Glowmap", "decal": "Decal"}


def bs(p):
    p = p.strip().replace("/", "\\")
    while "\\\\" in p:
        p = p.replace("\\\\", "\\")
    return p


def run(cfg, pdir, tools):
    mc = cfg["materials"]
    data_dir = tools.get("data_dir", "")
    tdir = mc.get("templates_from", "")
    if tdir and not os.path.isabs(tdir):
        tdir = os.path.join(data_dir, "Materials", tdir)
    out_root = os.path.join(cfg["_build"], "Data", "Materials")
    skins = mc.get("skins", [{"suffix": "", "name": "default"}])
    problems, written = [], []

    def tex_exists(rel):
        for base in (os.path.join(cfg["_build"], "Data", "Textures"), os.path.join(data_dir, "Textures")):
            if os.path.isfile(os.path.join(base, *rel.replace("/", "\\").split("\\"))):
                return True
        return False

    # parts marked Glow in the Meshes table get <set>_glow.bgsm: the same textures, lit up in the
    # colour of the project's light (or white)
    def key(p):
        p = bs(p).lower()
        p = p[len("materials\\"):] if p.startswith("materials\\") else p
        return p[:-5] if p.endswith(".bgsm") else p
    glow_keys = {key(sh["material"]) for sh in cfg.get("nif", {}).get("shapes", []) if sh.get("glow")}
    glow_keep = {key(sh["material"]) for sh in cfg.get("nif", {}).get("shapes", []) if sh.get("glow") and sh.get("glow_keep")}
    glow_power = {}
    for sh in cfg.get("nif", {}).get("shapes", []):
        if sh.get("glow"):
            try:
                v = float(sh.get("glow_strength") or 0)
            except (TypeError, ValueError):
                v = 0
            glow_power[key(sh["material"])] = max(glow_power.get(key(sh["material"]), 0), v)
    glow_rgb = [1.0, 1.0, 1.0]
    # glass the Model step made an effect shader (forge_glass.json): it gets a .bgem as well
    try:
        import json
        with open(os.path.join(cfg["_build"], "_work", "forge_glass.json")) as f:
            glass_keys = {key(k) for k in json.load(f)}
    except (OSError, ValueError):
        glass_keys = set()
    # see-through kind of each texture, from the blend's textures (forge_alpha.json): glass is
    # blended; only a cut-out (leaves, fences) uses the alpha test the new-project wizard sets
    try:
        import json
        with open(os.path.join(pdir, cfg.get("textures", {}).get("source", ""), "forge_alpha.json")) as f:
            alpha_kind = json.load(f)
    except (OSError, ValueError):
        alpha_kind = {}
    for ob in cfg.get("plugin", {}).get("objects", []):
        if ob.get("type") == "light" and ob.get("light_colour"):
            try:
                from stages.plugin import light_colour
            except ImportError:
                from plugin import light_colour
            c = light_colour(ob.get("name", ""), ob["light_colour"])
            if c[0] >= 0:
                glow_rgb = [round(x / 255, 3) for x in c]
            break
    def vanilla_glow():
        """a glowing vanilla light-bulb material from the game's archive: its glow settings are
        known to work in game, so ours copy them (textures swapped for ours)"""
        import copy
        try:
            from forgelib import ba2
        except ImportError:
            return None
        arc = os.path.join(data_dir, "Fallout4 - Materials.ba2")
        if not data_dir or not os.path.isfile(arc):
            print("[materials] note: Fallout4 - Materials.ba2 not found; glow uses FO4RGE's own settings")
            return None
        try:
            a = ba2.BA2(arc)
        except Exception as e:
            print(f"[materials] note: can't read {arc}: {e}")
            return None
        words = {"fluorescent": 6, "tube": 4, "bulb": 5, "lightbulb": 3, "lamp": 2, "light": 1, "glow": 1}
        cands = []
        for n in a.names():
            if not n.endswith(".bgsm"):
                continue
            base = os.path.basename(n)
            sc = sum(v for w, v in words.items() if w in base)
            if sc and "decal" not in base and "fx" not in n.split("\\")[1:2]:
                cands.append((-sc, n))
        for _, n in sorted(cands)[:400]:
            try:
                m = bgsm.loads(a.read(n))
            except Exception:
                continue
            if m.get("EmitEnabled") and m.get("Glowmap") and m.get("AlphaBlendMode") in ("none", "unknown", None) \
                    and not m.get("GrayscaleToPaletteColor"):
                keys = ("EmitEnabled", "EmittanceColor", "EmittanceMult", "ExternalEmittance",
                        "Glowmap", "GlowTexture", "LumEmittance", "UseAdaptativeEmissive")
                print(f"[materials] glow settings copied from vanilla {n}: " +
                      ", ".join(f"{k}={m[k]}" for k in keys if k in m), flush=True)
                return n, copy.deepcopy(m)
        print("[materials] note: no glowing vanilla bulb material found; glow uses FO4RGE's own settings")
        return None

    sets = []
    vg = None
    for st in mc["set"]:
        sets.append(st)
        k = key(os.path.join(st.get("dir", ""), st["name"]))
        if k in glow_keys:
            g = dict(st, name=st["name"] + "_glow", bgsm=dict(st.get("bgsm", {})))
            g["glow_strength"] = glow_power.get(k) or st.get("glow_strength") or 20.0
            g["glow_keep"] = k in glow_keep
            if vg is None:
                vg = vanilla_glow() or False
            if vg:
                g["glow_tpl"] = vg
                g["bgsm"].setdefault("EmittanceColor", glow_rgb)
            g["bgsm"].setdefault("EmitEnabled", True) if not vg else None
            if vg:
                g["glow_tex"] = bs(st["textures"]) + "_g.dds"
                g["cast_shadows"] = False
                sets.append(g)
                glow_keys.discard(k)
                continue
            g["bgsm"].setdefault("EmittanceColor", glow_rgb)
            g["bgsm"].setdefault("EmittanceMult", float(g["glow_strength"]))
            # the game only lights up what a glow map marks: give the part a plain white one
            g["bgsm"].setdefault("Glowmap", True)
            g["glow_tex"] = bs(st["textures"]) + "_g.dds"
            g["cast_shadows"] = False
            sets.append(g)
            glow_keys.discard(k)
    def write_white_dds(path, size=4, rgb=(1.0, 1.0, 1.0)):
        """an uncompressed one-colour 4x4 DDS (white by default): lights up the whole part"""
        import struct
        hdr = struct.pack("<4sIIIIIII44sII4sIIIII", b"DDS ", 124, 0x1 | 0x2 | 0x4 | 0x1000,
                          size, size, size * 4, 0, 1, b"\0" * 44,
                          32, 0x41, b"\0\0\0\0", 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
        hdr += struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
        with open(path, "wb") as fh:
            px = bytes((int(rgb[2] * 255), int(rgb[1] * 255), int(rgb[0] * 255), 255))
            fh.write(hdr + px * (size * size))

    for k in sorted(glow_keys):
        problems.append(f"Glow on a part whose material {k}.bgsm isn't one of the material sets")
    # every part's material must be one this step writes (a game mesh's own materials come with the game)
    made = {key(os.path.join(st.get("dir", ""), st["name"])) for st in mc["set"]}
    for sh in cfg.get("nif", {}).get("shapes", []):
        if sh.get("game_material") or not sh.get("material"):
            continue
        k = key(sh["material"])
        if k not in made:
            mp = bs(sh["material"])
            mp = mp[len("materials\\"):] if mp.lower().startswith("materials\\") else mp
            mp = mp[:-5] if mp.lower().endswith(".bgsm") else mp
            d, _, nm = mp.rpartition("\\")
            problems.append(f"{sh['object']}'s material {sh['material']} isn't in the Materials table: add a row "
                            f"named {nm} in folder {d or '(none)'}, with the textures it uses")
            made.add(k)

    for st in sets:
        name, folder = st["name"], bs(st.get("dir", ""))
        for skin in skins:
            suf = skin.get("suffix", "")
            if suf and name not in (skin.get("sets") or [s["name"] for s in mc["set"]]):
                continue                                   # this skin doesn't swap this set
            fname = name + suf + ".bgsm"
            if name.endswith("_glow") and suf:
                continue                                   # skins keep the plain glow file
            tpl = os.path.join(tdir, name + ".bgsm") if tdir else ""
            if st.get("glow_tpl"):
                import copy
                m = copy.deepcopy(st["glow_tpl"][1])
                origin = "from vanilla " + os.path.basename(st["glow_tpl"][0])
                for t in ("GreyscaleTexture", "WrinklesTexture", "SpecularTexture", "LightingTexture",
                          "FlowTexture", "DistanceFieldAlphaTexture", "InnerLayerTexture",
                          "DisplacementTexture"):
                    if t in m:
                        m[t] = ""
                m["GrayscaleToPaletteColor"] = False
            elif tpl and os.path.isfile(tpl):
                m = bgsm.load(tpl)
                origin = "from your " + os.path.basename(tpl)
            else:
                m = bgsm.defaults()
                origin = "from defaults"
            # textures: <base>_d/_n/_s ; skins swap _d always, _n/_s only with own_maps
            base = bs(st["textures"])
            d_base = base + suf
            ns_base = base + suf if (suf and skin.get("own_maps", False)) else base
            # "Textures from" (e.g. rib_fittings=_pw): this skin uses another suffix's textures for a set,
            # so several skins can share one set of image files
            for pair in str(skin.get("textures_from", "") or "").replace(";", ",").split(","):
                k, _, v = pair.partition("=")
                if suf and k.strip() == name and v.strip():
                    d_base = ns_base = base + v.strip()
            m["DiffuseTexture"] = d_base + "_d.dds"
            m["NormalTexture"] = ns_base + "_n.dds"
            m["SmoothSpecTexture"] = ns_base + "_s.dds"
            if st.get("glow_tex") and st.get("glow_keep"):
                # screens and gauges: the colour texture is also the glow map, so they glow in their own colours
                m["GlowTexture"] = d_base + "_d.dds"
                m["EmittanceMult"] = float(st.get("glow_strength", 20.0))
                m["EmittanceColor"] = [1.0, 1.0, 1.0]
                m["Glowmap"] = True
                m["EmitEnabled"] = True
            elif st.get("glow_tex"):
                m["GlowTexture"] = st["glow_tex"]
                gp = os.path.join(cfg["_build"], "Data", "Textures", *st["glow_tex"].split("\\"))
                os.makedirs(os.path.dirname(gp), exist_ok=True)
                write_white_dds(gp)
                # the game tints the glow with the part's colour texture, so a dark tube stays dark:
                # glowing parts get a plain near-white colour texture in the light's colour instead
                m["DiffuseTexture"] = st["glow_tex"][:-6] + "_glow_d.dds"
                dp = os.path.join(cfg["_build"], "Data", "Textures", *m["DiffuseTexture"].split("\\"))
                write_white_dds(dp, rgb=[0.75 + 0.25 * c for c in glow_rgb])
                m["EmittanceMult"] = float(st.get("glow_strength", 20.0))
                # no shine: reflections of the dark surroundings showed as a dark band on the tube
                m["SpecularEnabled"] = False
                m["EnvironmentMapping"] = False
                m["ScreenSpaceReflections"] = False
                m["RimLighting"] = False
                m["ReceiveShadows"] = False
            # shadows on unless the set says otherwise (Material Editor defaults them off)
            m["CastShadows"] = bool(st.get("cast_shadows", mc.get("cast_shadows", True)))
            m["ReceiveShadows"] = bool(st.get("receive_shadows", mc.get("receive_shadows", True)))
            for k, v in st.get("bgsm", {}).items():
                field = EASY.get(k, k)
                if field not in m:
                    problems.append(f"{fname}: unknown setting '{k}'")
                    continue
                m[field] = v
            sb = st.get("bgsm", {})
            if alpha_kind.get(base.split("\\")[-1]) == "soft" and "alpha_blend" not in sb \
                    and "AlphaBlendMode" not in sb:
                m["AlphaBlendMode"] = "standard"           # as vanilla glass: blended, see-through
                m["AlphaTest"] = True
                m["AlphaTestRef"] = min(int(sb.get("alpha_test_ref", 8)), 8)   # only fully clear pixels cut
                m["ZBufferWrite"] = False                  # what's behind the glass still shows
                ga = (alpha_kind.get("_glass_alpha") or {}).get(base.split("\\")[-1])
                if ga is not None and "alpha" not in sb and "Alpha" not in sb:
                    # flat glass (the blend material's Alpha, no image): the opacity is here, the
                    # texture is solid, as the glass that shows in game; nothing to cut out
                    m["Alpha"] = float(ga)
                    m["AlphaTest"] = False
                if "cast_shadows" not in st:               # glass lets the light through: no shadow under it
                    m["CastShadows"] = False
                origin = (origin + ", glass").strip(", ")
            if str(m.get("AlphaBlendMode", "none")).lower() not in ("none", "unknown") \
                    and "two_sided" not in sb and "TwoSided" not in sb:
                # blended (glass): both sides drawn. It's seen from outside and from the cockpit,
                # and a model's glass faces often point inward: one-sided, it vanishes from outside
                m["TwoSided"] = True
            out = os.path.join(out_root, folder, fname)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            bgsm.save(out, m)
            back = bgsm.load(out)                          # verify
            for k in ("DiffuseTexture", "NormalTexture", "SmoothSpecTexture", "CastShadows"):
                if back[k] != m[k]:
                    problems.append(f"{fname}: {k} did not survive writing")
            for k in ("DiffuseTexture", "NormalTexture", "SmoothSpecTexture"):
                if not tex_exists(back[k]):
                    problems.append(f"{fname}: texture not found: Textures\\{back[k]}")
            written.append(out)
            if key(os.path.join(folder, name)) in glass_keys:
                g = bgem.defaults()
                g["BaseTexture"] = back["DiffuseTexture"]
                g["NormalTexture"] = back["NormalTexture"]
                g["Alpha"] = back["Alpha"]
                g["TwoSided"] = True
                g["NonOccluder"] = True
                # a faint reflection of the sky, as the vanilla glass (shinyglass is in Fallout4 - Textures)
                g["EnvironmentMapping"] = True
                g["EnvmapTexture"] = "shared\\cubemaps\\shinyglass_e.dds"
                g["EnvironmentMappingMaskScale"] = 0.6
                g["LightingInfluence"] = 0.75
                gout = out[:-5] + ".bgem"
                bgem.save(gout, g)
                bgem.load(gout)                        # verify
                written.append(gout)
                print(f"[materials] {os.path.join(folder, fname[:-5] + '.bgem'):28s} glass (effect shader)    "
                      f"        d={g['BaseTexture']}  alpha {g['Alpha']:.2f}", flush=True)
            extra = f"  alpha {back['AlphaBlendMode']} {back['Alpha']:.2f}" if back["AlphaBlendMode"] not in ("none", "unknown") else ""
            print(f"[materials] {os.path.join(folder, fname):28s} {origin:28s} shadows "
                  f"{'on ' if back['CastShadows'] else 'off'} d={back['DiffuseTexture']}{extra}", flush=True)

    for p in problems:
        print("[materials] !!", p)
    if problems:
        print(f"[materials] FAILED ({len(problems)} problem(s)); {len(written)} file(s) written")
        return 1
    print(f"[materials] PASS {len(written)} file(s) in {out_root}")
    return 0


if __name__ == "__main__":
    import tomllib
    with open(sys.argv[1], "rb") as f:
        c = tomllib.load(f)
    sys.exit(run(c, os.path.dirname(os.path.abspath(sys.argv[1])), {}))
