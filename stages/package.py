"""
forge stage "package": check build\\Data is complete, then zip it for release.
    forge package projects\\rib.toml

Checks, before zipping:
  - the plugin and its RobCo Patcher ini are there
  - every mesh the plugin uses (objects, tab icon) is there
  - every material the meshes and material swaps use is there
  - every texture those materials use is there (or is a base-game file)
  - no path has stray spaces, nothing outside Data's normal folders
  - files nothing refers to (leftovers from earlier builds) are listed and left out of the zip;
    [package] include_unreferenced = true packs them anyway
Output: build\\release\\<Mod Name> <version>.zip, laid out like Data\\ (mod managers install it
as is), plus a text file with the requirements for your mod page.
"""
import os, re, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from forgelib import bgsm, bgem

KNOWN_TOP = {"meshes", "materials", "textures", "f4se", "sound", "scripts", "interface",
             "strings", "vis", "lodsettings", "music", "video", "programs", "tools"}
TEX_FIELDS = ("DiffuseTexture", "NormalTexture", "SmoothSpecTexture", "GreyscaleTexture",
              "EnvmapTexture", "GlowTexture", "InnerLayerTexture", "WrinklesTexture",
              "DisplacementTexture", "SpecularTexture", "LightingTexture", "FlowTexture",
              "DistanceFieldAlphaTexture")


def path(*parts):
    """Data-relative path with backslashes, as written"""
    p = "\\".join(x.replace("/", "\\").strip("\\") for x in parts if x)
    return p[5:] if p.lower().startswith("data\\") else p


def key(*parts):
    """the same, case-insensitive (Windows and the game ignore case)"""
    return path(*parts).lower()


def collect(cfg, pdir, tools, own_plugin=True):
    """the files of build\\Data the project uses: (data dir, {key: path}, used keys, problems, notes),
    or None when it isn't built. own_plugin=False: a project added to another's plugin (its plugin
    is the other project's, packed by that one)"""
    data = os.path.join(cfg["_build"], "Data")
    game = tools.get("data_dir", "")
    pk = cfg.get("package", {})
    mod = cfg.get("mod", {})
    problems, notes = [], []
    if not os.path.isdir(data):
        return None

    files = {}                                   # key -> real path
    for root, _, names in os.walk(data):
        for n in names:
            full = os.path.join(root, n)
            files[key(os.path.relpath(full, data))] = full
    used = set()

    def need(p, what):
        k = p.lower()
        if k in files:
            used.add(k)
        else:
            problems.append(f"missing {what}: Data\\{p}")

    # plugin + ini
    pc = cfg.get("plugin")
    if pc:
        from stages import plugin as _plugin
        pc, _target = _plugin.merge_target(cfg, pdir)
        if own_plugin:
            need(path(pc["file"]), "plugin")
        if _target and own_plugin:
            notes.append(f"this project is added to {pc['file']}, which holds other objects too; this zip "
                         "has only this project's files (fine for testing). If one of your FO4RGE projects "
                         "builds that plugin, package that one: its release takes this project's files in "
                         "with it. Otherwise release this as an update of that mod")
        # a RobCo Patcher ini puts our own tab into a menu; placed straight into a vanilla
        # category (Submenu), the recipe needs no tab and no ini
        if _plugin.effective_place(pc).get("kind") != "category":
            need(path("F4SE\\Plugins\\RobCo_Patcher\\Formlist", _plugin.ini_name(dict(cfg, plugin=pc))),
                 "RobCo Patcher ini")
        if _plugin.absorb_list(pc):
            need(path("F4SE\\Plugins\\RobCo_Patcher\\Formlist", _plugin.hub_ini_name(pc)),
                 "menu hub ini (Absorb menus from; build the Plugin step)")
        # boats: Fusion Vehicles' catalog, which makes them drivable
        if any(ob.get("type") in ("boat", "vehicle", "helicopter", "plane") for ob in pc.get("objects", [])):
            need(path("F4SE\\Plugins\\B21_Vehicles", _plugin.boat_catalog_name(dict(cfg, plugin=pc))),
                 "Fusion Vehicles catalog (build the Plugin step)")
    # meshes
    meshes = set()
    if "nif" in cfg:
        meshes.add(path("Meshes", cfg["nif"]["output"]))
    if pc:
        for ob in pc.get("objects", []):
            meshes.add(path("Meshes", ob["model"]))
        if pc.get("tab", {}).get("icon_mesh"):
            meshes.add(path("Meshes", pc["tab"]["icon_mesh"]))
    for m in sorted(meshes):
        need(m, "mesh")
    # materials: the nif's shapes + every skin variant the swaps point at
    mats = set()
    game = sorted({sh.get("material", "") for sh in cfg.get("nif", {}).get("shapes", []) if sh.get("game_material")})
    if game:
        print(f"[package] note: {len(game)} material(s) are the game mesh's own and aren't packed; anything "
              "outside the base game and its DLC needs the mod they come from installed", flush=True)
    try:                                     # glass: the nif names its .bgem (effect shader)
        import json
        with open(os.path.join(cfg["_build"], "_work", "forge_glass.json")) as f:
            glass = {re.sub(r"^materials\\", "", k.lower()) for k in json.load(f)}
    except (OSError, ValueError):
        glass = set()
    for sh in cfg.get("nif", {}).get("shapes", []):
        if sh.get("game_material"):          # a game mesh's own material: the game's, or its mod's
            continue
        mats.add(path("Materials", sh["material"]))
        if re.sub(r"^materials\\", "", path(sh["material"]).lower()) in glass:
            mats.add(path("Materials", re.sub(r"\.bgsm$", "", sh["material"], flags=re.I) + ".bgem"))
        if sh.get("glow"):   # nif_export points glowing shapes at <material>_glow.bgsm
            mats.add(path("Materials", re.sub(r"\.bgsm$", "", sh["material"], flags=re.I) + "_glow.bgsm"))
    mc = cfg.get("materials", {})
    sets = {s["name"]: s.get("dir", "") for s in mc.get("set", [])}
    for sk in mc.get("skins", []):
        for nm in (sk.get("sets") or list(sets)) if sk.get("suffix") else []:
            mats.add(path("Materials", sets.get(nm, ""), nm + sk["suffix"] + ".bgsm"))
    for m in sorted(mats):
        need(m, "material")
    # textures named inside every packed material
    own_tex_dirs = {k.rsplit("\\", 1)[0] for k in files if k.startswith("textures\\")}
    tdir = cfg.get("textures", {}).get("dir")
    if tdir:
        own_tex_dirs.add(key("Textures", tdir))
    for k in sorted(m.lower() for m in mats if m.lower() in files):     # only materials in use
        if not k.endswith((".bgsm", ".bgem")):
            continue
        try:
            m = bgsm.load(files[k]) if k.endswith(".bgsm") else \
                {("DiffuseTexture" if a == "BaseTexture" else a): b for a, b in bgem.load(files[k]).items()}
        except Exception as e:
            problems.append(f"can't read Data\\{k}: {e}")
            continue
        for fld in TEX_FIELDS:
            t = (m.get(fld) or "").strip()
            if not t:
                continue
            tk = key("Textures", t)
            if tk in files:
                used.add(tk)
            elif game and os.path.isfile(os.path.join(game, *("Textures\\" + t).replace("/", "\\").split("\\"))):
                problems.append(f"{os.path.basename(k)} uses {t}: it's in your game Data folder "
                                f"but not in build\\Data, so users won't have it")
            elif tk.rsplit("\\", 1)[0] in own_tex_dirs:
                problems.append(f"{os.path.basename(k)} uses {t}: missing from build\\Data\\Textures")
            else:
                notes.append(f"{os.path.basename(k)} uses {t}: not packed, assumed to be a base-game file")
    return data, files, used, problems, notes


def added_projects(cfg, pdir):
    """the other projects added to this project's plugin (Add to existing plugin): [(name, cfg)]"""
    import glob, tomllib
    from stages import plugin as _plugin
    pc = cfg.get("plugin") or {}
    if not pc or pc.get("merge_into"):
        return []
    me = os.path.basename(os.path.normpath(cfg["_build"]))
    own = os.path.normcase(os.path.abspath(os.path.join(pdir, pc["start_from"]))) if pc.get("start_from") else None
    out = []
    for tf in sorted(glob.glob(os.path.join(pdir, "*.toml"))):
        nm = os.path.splitext(os.path.basename(tf))[0]
        if nm == me:
            continue
        try:
            with open(tf, "rb") as f:
                oc = tomllib.load(f)
        except Exception:
            continue
        if not (oc.get("plugin") or {}).get("merge_into"):
            continue
        oc["_build"] = os.path.join(pdir, "build", nm)
        _, t = _plugin.merge_target(oc, pdir)
        if (own and os.path.normcase(os.path.abspath(t)) == own) or \
                os.path.basename(t).lower() == pc["file"].lower():
            out.append((nm, oc))
    return out


def released_plugin(cfg, pdir):
    """the plugin's file name in this project's release (after Plugin name in release), or None"""
    pc, pk = cfg.get("plugin") or {}, cfg.get("package") or {}
    if not pc:
        return None
    from stages import plugin as _plugin
    plug = _plugin.merge_target(cfg, pdir)[0]["file"] if pc.get("merge_into") else pc["file"]
    new = release_name(plug, pdir, pk.get("plugin_name", ""))
    if new and new.lower() != plug.lower():
        if os.path.splitext(new)[1].lower() not in (".esp", ".esl", ".esm"):
            new += os.path.splitext(plug)[1]
        return new
    return plug


def plugin_renamed(cfg, pdir):
    """(last release's plugin, this release's plugin) when they differ, else None: saves remember a
    mod's objects by its plugin's file name, so a renamed plugin breaks saves made with the old one"""
    rel = os.path.join(cfg["_build"], "release")
    try:
        with open(os.path.join(rel, ".plugin_name"), encoding="utf-8") as f:
            last = f.read().strip()
    except OSError:
        last = last_zip_plugin(rel)
    try:
        now = released_plugin(cfg, pdir)
    except Exception:
        return None
    return (last, now) if last and now and last.lower() != now.lower() else None


def last_zip_plugin(rel):
    """the plugin in the newest release zip (for releases made before FO4RGE recorded the name): the
    one plugin at the top of the zip (or of its Data folder), else ''"""
    import glob
    zips = [z for z in glob.glob(os.path.join(rel, "*.zip")) if os.path.isfile(z)]
    try:                       # only zips FO4RGE made (forge_releases.txt), not ones put there by hand
        with open(os.path.join(rel, "forge_releases.txt"), encoding="utf-8") as f:
            made = {ln.strip().lower() for ln in f if ln.strip()}
        zips = [z for z in zips if os.path.basename(z).lower() in made]
    except OSError:
        pass
    if not zips:
        return ""
    try:
        with zipfile.ZipFile(max(zips, key=os.path.getmtime)) as z:
            names = z.namelist()
    except Exception:
        return ""
    plugs = set()
    for n in names:
        parts = n.replace("\\", "/").split("/")
        if parts and parts[0].lower() == "data":
            parts = parts[1:]
        if len(parts) == 1 and os.path.splitext(parts[0])[1].lower() in (".esp", ".esl", ".esm"):
            plugs.add(parts[0])
    return plugs.pop() if len(plugs) == 1 else ""


def release_name(plugin_file, pdir, own=""):
    """the plugin's name in releases (Plugin name in release): this project's setting, else the one
    set in any FO4RGE project that builds or adds to plugin_file, so every release of a shared
    plugin has the same name. '' = as built."""
    import glob, tomllib
    if str(own or "").strip():
        return str(own).strip()
    found = []
    for tf in sorted(glob.glob(os.path.join(pdir, "*.toml"))):
        try:
            with open(tf, "rb") as f:
                oc = tomllib.load(f)
        except Exception:
            continue
        opc, nm = oc.get("plugin") or {}, str((oc.get("package") or {}).get("plugin_name", "") or "").strip()
        if not nm:
            continue
        mine = str(opc.get("file", "")).lower() == plugin_file.lower() and not opc.get("merge_into")
        added = os.path.basename(str(opc.get("merge_into", "") or "").replace("\\", "/")).lower() == plugin_file.lower()
        if mine:
            return nm                           # the project that builds it decides first
        if added:
            found.append(nm)
    return found[0] if found else ""


def owner_project(cfg, pdir):
    """the FO4RGE project that builds the plugin this project is added to: (name, cfg) or None"""
    import glob, tomllib
    from stages import plugin as _plugin
    pc = cfg.get("plugin") or {}
    if not pc.get("merge_into"):
        return None
    _, t = _plugin.merge_target(cfg, pdir)
    me = os.path.basename(os.path.normpath(cfg["_build"]))
    for tf in sorted(glob.glob(os.path.join(pdir, "*.toml"))):
        nm = os.path.splitext(os.path.basename(tf))[0]
        if nm == me:
            continue
        try:
            with open(tf, "rb") as f:
                oc = tomllib.load(f)
        except Exception:
            continue
        opc = oc.get("plugin") or {}
        if opc.get("merge_into") or str(opc.get("file", "")).lower() != os.path.basename(t).lower():
            continue
        oc["_build"] = os.path.join(pdir, "build", nm)
        return nm, oc
    return None


def run(cfg, pdir, tools):
    pk = cfg.get("package", {})
    mod = cfg.get("mod", {})
    got = collect(cfg, pdir, tools)
    if got is None:
        print(f"[package] !! nothing to pack: {os.path.join(cfg['_build'], 'Data')} doesn't exist "
              "(run the other stages first)")
        return 1
    data, files, used, problems, notes = got
    pc = cfg.get("plugin")
    arc = {k: os.path.relpath(files[k], data).replace(os.sep, "/") for k in files}
    # projects added to this plugin: their meshes, materials, textures and menu ini go in this zip
    # too, as the plugin holds their objects
    # added to a plugin another of your projects builds: the release is that whole plugin, so it
    # takes in that project's files and those of every other project added to it
    owner = owner_project(cfg, pdir)
    family = added_projects(cfg, pdir)
    if owner:
        me = os.path.basename(os.path.normpath(cfg["_build"]))
        family = [owner] + [(n, c) for n, c in added_projects(owner[1], pdir) if n != me]
        notes[:] = [n for n in notes if not n.startswith("this project is added to")]
        notes.append(f"{owner[1]['plugin']['file']} is built by your project {owner[0]}: this "
                     f"release is the whole plugin, with {owner[0]}'s files and those of every project "
                     "added to it")
    for nm, oc in family:
        og = collect(oc, pdir, tools, own_plugin=False)
        if og is None:
            problems.append(f"your project {nm} builds this plugin but hasn't been built here: build it "
                            "once, so its files can go in this release" if owner and nm == owner[0] else
                            f"your project {nm} is added to this plugin but hasn't been built: build it "
                            "first, or its objects would be in the plugin without their files")
            continue
        odata, ofiles, oused, oprob, onotes = og
        problems += [f"{nm}: {x}" for x in oprob]
        notes += [f"{nm}: {x}" for x in onotes]
        added = 0
        for k in oused:
            if k in used:
                if os.path.basename(k).lower().endswith("_menuhub.ini") and os.path.basename(k).lower().startswith("zzz_"):
                    # the menu hub is the whole plugin's, written again by every build of its projects:
                    # the newest one has the plugin as it is now
                    differ = open(files[k], "rb").read() != open(ofiles[k], "rb").read()
                    if os.path.getmtime(ofiles[k]) > os.path.getmtime(files[k]):
                        files[k] = ofiles[k]
                        arc[k] = os.path.relpath(ofiles[k], odata).replace(os.sep, "/")
                    if differ:
                        notes.append(f"menu hub {os.path.basename(k)}: packed the newest build's (each project "
                                     "of this plugin writes it); if Absorb menus from differs between them, "
                                     "set it the same in each")
                    continue
                if open(files[k], "rb").read() != open(ofiles[k], "rb").read():
                    problems.append(f"{nm} has a different Data\\{arc.get(k, k)} than this project: "
                                    "rename one of them")
                continue
            files[k] = ofiles[k]
            arc[k] = os.path.relpath(ofiles[k], odata).replace(os.sep, "/")
            used.add(k)
            added += 1
        notes.append(f"{'the plugin' + chr(39) + 's own project' if owner and nm == owner[0] else 'added to this plugin: your project'} "
                     f"{nm} ({added} of its files packed with it)")
    include_all = pk.get("include_unreferenced", False)
    extra = sorted(k for k in files if k not in used)
    if include_all:
        used.update(extra)
    # hygiene (on what gets packed)
    for k, full in ((k, files[k]) for k in used):
        rel = arc[k].replace("/", os.sep)
        if any(seg != seg.strip() for seg in rel.split(os.sep)):
            problems.append(f"stray space in a path: '{rel}'")
        top = k.split("\\")[0]
        if "\\" in k and top not in KNOWN_TOP:
            problems.append(f"'{rel}' is in a folder the game doesn't read ({top})")
    print(f"[package] {len(used)} files used by the project, {len(files)} in build\\Data")
    for n in notes:
        print("[package] note:", n)
    for k in extra:
        print(f"[package] {'packed, though nothing uses it' if include_all else 'left out (nothing uses it)'}: "
              f"{os.path.relpath(files[k], data)}")
    for p in problems:
        print("[package] !!", p)
    if problems:
        print(f"[package] FAILED: {len(problems)} problem(s), no zip written")
        return 1

    name = mod.get("name", os.path.splitext(pc["file"])[0] if pc else "mod")
    if owner:      # it's the owner's mod, updated: named after it, with this project's version
        name = (owner[1].get("mod") or {}).get("name", os.path.splitext(owner[1]["plugin"]["file"])[0])
    from stages import plugin as _plugin0
    _plug0 = (_plugin0.merge_target(cfg, pdir)[0]["file"] if pc.get("merge_into") else pc["file"]) if pc else None
    _rel0 = release_name(_plug0, pdir, pk.get("plugin_name", "")) if _plug0 else ""
    if _rel0:                  # Plugin name in release: the zip is named after it too
        name = os.path.splitext(_rel0)[0] if os.path.splitext(_rel0)[1].lower() in (".esp", ".esl", ".esm") else _rel0
    version = str(pk.get("version", "")).strip()
    base = f"{name} {version}".strip()
    rel_dir = os.path.join(cfg["_build"], "release")
    try:                       # the last release's plugin, read before old zips are removed or this one written
        with open(os.path.join(rel_dir, ".plugin_name"), encoding="utf-8") as f:
            last_plug = f.read().strip()
    except OSError:
        last_plug = last_zip_plugin(rel_dir)
    os.makedirs(rel_dir, exist_ok=True)
    # one release per project: a zip under another name here is an earlier one of this project
    # (before it was added to another plugin, or renamed), so it goes; older versions of this name stay
    # only zips FO4RGE wrote here (listed in forge_releases.txt): a zip you put in yourself is never removed
    remove_old = str(pk.get("remove_old", True)).lower() not in ("false", "no", "0")
    made_list = os.path.join(rel_dir, "forge_releases.txt")
    try:
        with open(made_list, encoding="utf-8") as f:
            made = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        made = []
    for old in list(made) if remove_old else []:
        stem = old[:-4] if old.lower().endswith(".zip") else None
        if stem is None or stem == name or stem.startswith(name + " "):
            continue
        for fn in (old, stem + " - mod page.txt"):
            if os.path.isfile(os.path.join(rel_dir, fn)):
                os.remove(os.path.join(rel_dir, fn))
                print(f"[package] removed an earlier release under another name: {fn}")
        made.remove(old)
    # the plugin under another name in the release (Plugin name in release): the file is renamed and
    # the RobCo Patcher inis, which name the plugin, are rewritten to match. A plugin doesn't name
    # itself inside, so renaming it is safe as long as no other plugin has it as a master.
    from stages import plugin as _plugin
    plug = (_plugin.merge_target(cfg, pdir)[0]["file"] if pc.get("merge_into") else pc["file"]) if pc else None
    new_plug = release_name(plug, pdir, pk.get("plugin_name", "")) if plug else ""
    over = {}                                   # key -> (name in the zip, bytes) instead of the file
    if plug and new_plug and new_plug.lower() != plug.lower():
        ext = os.path.splitext(plug)[1]
        if os.path.splitext(new_plug)[1].lower() not in (".esp", ".esl", ".esm"):
            new_plug += ext
        old_stem, new_stem = os.path.splitext(plug)[0], os.path.splitext(new_plug)[0]
        pat = re.compile(re.escape(plug) + r"(?=\|)", re.I)
        n_ini = 0
        for k in sorted(used):
            if k == plug.lower():
                over[k] = (new_plug, None)
            elif k.endswith(".json") and "b21_vehicles" in k:   # Fusion Vehicles' catalog names it too
                txt = open(files[k], encoding="utf-8", errors="replace").read()
                over[k] = (arc[k], pat.sub(new_plug, txt).encode("utf-8"))
                n_ini += 1
            elif k.endswith(".ini") and "robco_patcher" in k:
                txt = open(files[k], encoding="utf-8", errors="replace").read()
                d_, fn = os.path.split(arc[k])
                if fn.lower().startswith(old_stem.lower()):
                    fn = new_stem + fn[len(old_stem):]
                over[k] = ((d_ + "/" if d_ else "") + fn, pat.sub(new_plug, txt).encode("utf-8"))
                n_ini += 1
        for k, (nm, _) in over.items():
            arc[k] = nm
        print(f"[package] the plugin is {new_plug} in this release (Plugin name in release), not {plug}; "
              f"{n_ini} RobCo Patcher ini(s) and vehicle catalog(s) changed to match")
        plug = new_plug
    zpath = os.path.join(rel_dir, base + ".zip")
    tmp = zpath + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for k in sorted(used):
            full = files[k]
            if k in over and over[k][1] is not None:
                z.writestr(arc[k], over[k][1])
            else:
                z.write(full, arc[k])
    import time
    for wait in (0.5, 1, 2, 3, 0):          # a virus scanner or a mod manager's file watcher locks a zip for a moment
        try:
            os.replace(tmp, zpath)
            break
        except PermissionError:
            if wait:
                time.sleep(wait)
    else:
        try:
            os.remove(tmp)
        except OSError:
            pass
        print(f"[package] !! couldn't replace {zpath}: another program has it open (Vortex, MO2, 7-Zip, an Explorer "
              "preview, or an upload in your browser). Close it, or remove the mod from your mod manager's downloads, "
              "and run Package again")
        return 1
    # saves remember objects by the plugin's file name: a release under another name than the last one
    # is a different mod to a save that used the old one
    if plug:
        mark = os.path.join(rel_dir, ".plugin_name")
        last = last_plug
        if last and last.lower() != plug.lower():
            print(f"[package] !! SAVE WARNING: the last release's plugin was {last}, this one is {plug}.")
            print(f"[package] !!   A save made with {last} loses everything from it (placed objects vanish,")
            print(f"[package] !!   items disappear) once {plug} replaces it. Keep the old name for an update,")
            print(f"[package] !!   or tell players to start fresh / scrap the objects before updating.")
        with open(mark, "w", encoding="utf-8") as f:
            f.write(plug)
    if os.path.basename(zpath) not in made:
        made.append(os.path.basename(zpath))
    try:
        with open(made_list, "w", encoding="utf-8") as f:
            f.write("".join(m + "\n" for m in made))
    except OSError:
        pass
    with zipfile.ZipFile(zpath) as z:          # read it back
        bad = z.testzip()
        count = len(z.namelist())
    if bad or count != len(used):
        print(f"[package] !! zip check failed ({bad or f'{count} of {len(used)} files'})")
        return 1

    req = list(pk.get("requires", []))
    if pc and any(ob.get("type") in ("boat", "vehicle", "helicopter", "plane") for ob in pc.get("objects", [])) and \
            not any("fusion vehicles" in str(x).lower() for x in req):
        what = " and ".join(w for t, w in (("vehicle", "vehicles"), ("boat", "boats"), ("helicopter", "helicopters"), ("plane", "planes"))
                            if any(ob.get("type") == t for ob in pc.get("objects", [])))
        req += [f"Fusion Vehicles (makes the {what} drivable): https://github.com/Bryant-21/b21_vehicles",
                "F4SE (Fallout 4 Script Extender), which Fusion Vehicles needs"]
    lines = [base, "=" * len(base), ""]
    if pk.get("description"):
        lines += [pk["description"].strip(), ""]
    if pc:
        if pc.get("merge_into"):
            from stages import plugin as _plugin
            lines += [f"Plugin: {plug}", ""]
        else:
            lines += [f"Plugin: {plug}" + (" (ESL-flagged, takes no load order slot)" if pc.get("esl", True) else ""), ""]
    if req:
        lines += ["Requirements:"] + [f"  - {r}" for r in req] + [""]
    lines += ["Files:"] + [f"  Data\\{arc[k].replace('/', chr(92))}" for k in sorted(used)]
    with open(os.path.join(rel_dir, base + " - mod page.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    mb = os.path.getsize(zpath) / 1048576
    print(f"[package] PASS {zpath} ({count} files, {mb:.1f} MB)")
    print(f"[package]      requirements/file list for your mod page: {base} - mod page.txt")
    return 0
