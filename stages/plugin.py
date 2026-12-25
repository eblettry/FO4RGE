"""
forge stage "plugin": build the .esp with FO4Edit, unattended.
    forge plugin projects\\rib.toml

Generates a FO4Edit script from the project file (material swaps, statics, workshop tab + icon,
recipes, item icons, RobCo Patcher ini), runs FO4Edit in script mode (-autoload -autoexit), and
reads the script's result file. Records are matched by EditorID, so your existing plugin is
updated in place and FormIDs stay stable (boats already placed in saves keep working).

FO4Edit only works on plugins in the game's Data folder, so this stage:
  1. moves any Data\\<plugin> you have aside (renamed, not copied, so mod-manager links survive),
  2. puts the project's copy there, runs FO4Edit,
  3. copies the result to build\\Data and back to the project's copy,
  4. puts your original Data\\<plugin> back, whatever happened.
"""
import hashlib, json, os, re, shutil, subprocess, sys, time


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


SIGS = {"static": "STAT", "container": "CONT", "furniture": "FURN", "bed": "FURN", "light": "LIGH", "switch": "ACTI", "door": "DOOR", "boat": "FURN", "vehicle": "FURN", "helicopter": "FURN", "plane": "FURN"}
LIGHT_COLOURS = {"warm": (255, 210, 160), "white": (255, 250, 240), "cool": (205, 225, 255),
                 "yellow": (255, 230, 120), "red": (255, 60, 40), "green": (90, 255, 110), "blue": (90, 140, 255)}


def light_colour(name, v):
    """'warm', '#ffcc88' or '255, 200, 150' -> (r, g, b); empty -> (-1, -1, -1) = keep vanilla"""
    v = str(v or "").strip().lower()
    if not v:
        return (-1, -1, -1)
    if v in LIGHT_COLOURS:
        return LIGHT_COLOURS[v]
    h = v.lstrip("#")
    if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    parts = [x for x in v.replace(";", ",").replace(" ", ",").split(",") if x]
    if len(parts) == 3 and all(x.isdigit() and int(x) <= 255 for x in parts):
        return tuple(int(x) for x in parts)
    raise SystemExit(f"[plugin] !! {name}: light colour '{v}': use warm, white, cool, yellow, red, green, "
                     "blue, a hex colour like #ffcc88, or R, G, B")


def num(name, field, v, default=-1.0):
    if v in (None, ""):
        return default
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        raise SystemExit(f"[plugin] !! {name}: {field} '{v}' isn't a number")       # object type -> record signature

# what an object can add to the settlement -> the actor value EditorIDs to look for (first found wins)
BONUSES = {"defense": "Safety", "safety": "Safety", "water": "Water", "food": "Food",
           "power": "PowerGenerated", "happiness": "Happiness", "beds": "Beds|Bed", "bed": "Beds|Bed"}


def split_list(v):
    """'A, B' or ['A', 'B'] -> ['A', 'B']"""
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v or "").replace(";", ",").split(",") if x.strip()]


def sig_of(ob):
    """the record type an object is made as: a static that gives something is an activator"""
    kind = ob.get("type", "static")
    if kind == "static" and parse_gives(ob.get("name", ob.get("static", "")), ob.get("gives", "")):
        return "ACTI"
    return SIGS[kind]


def parse_gives(name, v):
    """'Defense 2, Water 3' -> [('Safety', 2.0), ('Water', 3.0)]"""
    out = []
    for item in split_list(v):
        parts = item.replace("=", " ").replace(":", " ").split()
        if len(parts) != 2 or parts[0].lower() not in BONUSES:
            raise SystemExit(f"[plugin] !! {name}: can't read '{item}' in Gives; write it like "
                             f"'Defense 2, Water 3' (one of: {', '.join(sorted(set(BONUSES) - {'safety', 'bed'}))})")
        try:
            out.append((BONUSES[parts[0].lower()], float(parts[1].replace(",", "."))))
        except ValueError:
            raise SystemExit(f"[plugin] !! {name}: '{parts[1]}' in Gives isn't a number")
    return out


def merge_target(cfg, pdir):
    """[plugin] merge_into = an existing .esp/.esl (in Data, a mod manager's folder, another FO4RGE
    project...): this project's objects are added to it, and it's saved back there. Returns
    (the [plugin] table as the build uses it, the plugin's full path or None)."""
    pc = cfg["plugin"]
    m = str(pc.get("merge_into", "") or "").strip()
    if not m:
        return pc, None
    t = m if os.path.isabs(m) else os.path.join(pdir, m)
    # a plugin another FO4RGE project builds: add to that project's own copy (its Plugin to update),
    # which its builds start from, or its next build would drop these objects again
    import glob, tomllib
    me = os.path.basename(os.path.normpath(cfg.get("_build", "")))
    for tf in glob.glob(os.path.join(pdir, "*.toml")):
        if os.path.splitext(os.path.basename(tf))[0] == me:
            continue
        try:
            with open(tf, "rb") as f:
                opc = tomllib.load(f).get("plugin", {})
        except Exception:
            continue
        if str(opc.get("file", "")).lower() == os.path.basename(t).lower() and not opc.get("merge_into"):
            # its copy (Plugin to update), else the plugin its last build made
            own = os.path.join(pdir, opc["start_from"]) if opc.get("start_from") else ""
            if not os.path.isfile(own):
                own = os.path.join(pdir, "build", os.path.splitext(os.path.basename(tf))[0], "Data",
                                   os.path.basename(t))
            if os.path.isfile(own) and os.path.normcase(os.path.abspath(own)) != os.path.normcase(os.path.abspath(t)):
                if not getattr(merge_target, "said", False):
                    print(f"[plugin] {os.path.basename(t)} is built by your project {os.path.basename(tf)}: "
                          f"adding to its copy {own}" + (", so its next build keeps these objects"
                          if opc.get("start_from") else " (the one its last build made: it has no Plugin to "
                          "update, so its next build won't keep these objects; build this project again after it)"))
                    merge_target.said = True
                t = own
            break
    # its name is the plugin's; its ESL flag stays as it is (False = don't set it)
    return dict(pc, file=os.path.basename(t), esl=False, start_from=""), t


def effective_place(pc):
    """where the objects go, as the build uses it (the place picked in Submenu)"""
    return dict(pc.get("place") or {})


def submenu_problem(pc):
    """New submenu with a category picked in Workshop menu: the category becomes a menu (WrapCategory), which
    needs the menu the category is in (picked with an FO4RGE that records it)"""
    nm = " ".join(str(pc.get("submenu", "") or "").split())
    place = pc.get("place") or {}
    if nm and place.get("kind") == "category" and not (place.get("parent_file") and place.get("parent_id")):
        return (f"New submenu \"{nm}\": {place.get('label') or 'the place picked in Workshop menu'} is a category, "
                "so FO4RGE turns it into a menu to hold the submenu, and needs to know which menu the category is "
                "in: pick it again in Workshop menu")
    return None


def wrap_ids(pc):
    """New submenu in a category: the EditorID of the menu the category becomes, from the category (so every
    project putting a submenu in it shares one), or None"""
    place = effective_place(pc)
    if not (" ".join(str(pc.get("submenu", "") or "").split()) and place.get("kind") == "category"
            and place.get("parent_file") and place.get("parent_id")):
        return None
    tag = re.sub(r"[^A-Za-z0-9]", "", f"{place['file'].rsplit('.', 1)[0]}_{place['id']}")
    return f"FORGE_Wrap_{tag}"


def submenu_ids(pc):
    """[plugin] submenu = a new submenu's name: the EditorIDs of its form list, keyword and icon, from
    its name (so projects in one plugin that name the same submenu share it), or None"""
    nm = " ".join(str(pc.get("submenu", "") or "").split())
    if not nm or (effective_place(pc).get("kind") == "category" and not wrap_ids(pc)):
        return None
    if not str((pc.get("tab") or {}).get("name", "") or "").strip():
        return None             # no Tab name: the New submenu's name is the tab (one level, no list)
    tag = re.sub(r"[^A-Za-z0-9]", "", nm.title()) or "Submenu"
    return {"name": nm, "tag": tag, "list": f"FORGE_Menu_{tag}", "keyword": f"FORGE_MenuFilter_{tag}",
            "icon": f"FORGE_MenuArt_{tag}"}


MAIN_MENU = "fallout4.esm|106da2"


def _top_menus(ini_dirs, plugin):
    """the menus plugin's RobCo inis add to the main workshop menu: [local id]"""
    ids = []
    for d in ini_dirs:
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".ini") or fn.lower().startswith("zzz_"):
                continue
            for line in open(os.path.join(d, fn), encoding="utf-8", errors="replace"):
                line = line.split(";")[0].strip()
                if not line.lower().startswith("filterbyformlists=") or ":formstoadd=" not in line.lower():
                    continue
                lst, add = line.split("=", 1)[1].split(":", 1)
                if lst.strip().lower() != MAIN_MENU:
                    continue
                for f in add.split("=", 1)[1].split(","):
                    pf, _, hx = f.strip().rpartition("|")
                    if pf.lower() == plugin.lower():
                        try:
                            ids.append(int(hx, 16))
                        except ValueError:
                            pass
    return ids


def absorb_list(pc):
    return [x.strip() for x in str(pc.get("absorb_menus", "") or "").replace(";", ",").split(",") if x.strip()]


def hub_ini_name(pc):
    return f"zzz_{os.path.splitext(pc['file'])[0]}_MenuHub.ini"


def write_menu_hub(cfg, pdir, out_data, name, data_dir=""):
    """Absorb menus from: this plugin's top-level menu takes in the tabs of other mods' top-level menus
    of the same name, and takes those menus off the main menu, when those mods are installed too.
    RobCo Patcher skips lines naming a plugin that isn't loaded, and reads this zzz_ ini last"""
    from forgelib import esp_read
    pc = cfg["plugin"]
    others = absorb_list(pc)
    ini_dir = os.path.join(out_data, "F4SE", "Plugins", "RobCo_Patcher", "Formlist")
    hub = os.path.join(ini_dir, hub_ini_name(pc))
    if os.path.isfile(hub):
        os.remove(hub)
    if not others:
        return True
    # the plugin's own top-level menu: its ini may come from another project added to the same plugin
    build_root = os.path.dirname(os.path.normpath(cfg["_build"]))
    dirs = [ini_dir] + ([os.path.join(build_root, p, "Data", "F4SE", "Plugins", "RobCo_Patcher", "Formlist")
                         for p in sorted(os.listdir(build_root))] if os.path.isdir(build_root) else [])
    recs, _ = esp_read.read(os.path.join(out_data, name))
    mine = [i for i in dict.fromkeys(_top_menus(dirs, name)) if i in recs and recs[i][0] == "FLST"]
    if not mine:
        print(f"[plugin] !! Absorb menus from: {name} has no top-level menu of its own to take the others in. "
              "Pick Main menu in Workshop menu and give a New submenu name (e.g. SSGSS Vehicles), then build again")
        return False
    lines = ["; FO4RGE menu hub: only acts on the mods below when they're installed too.",
             "; Named zzz_ so RobCo Patcher reads it after their own inis."]
    for other in others:
        cands = []
        if os.path.isdir(build_root):
            for proj in os.listdir(build_root):
                d = os.path.join(build_root, proj, "Data")
                if os.path.isfile(os.path.join(d, other)) and os.path.normpath(d) != os.path.normpath(out_data):
                    cands.append(d)
        if data_dir and os.path.isfile(os.path.join(data_dir, other)):
            cands.append(data_dir)
        cands.sort(key=lambda d: os.path.getmtime(os.path.join(d, other)), reverse=True)
        if not cands:
            print(f"[plugin] !! Absorb menus from: {other} not found, neither built by one of your projects "
                  "nor in your Data folder. Build that project first (or install the mod)")
            return False
        d = cands[0]
        orecs, omasters = esp_read.read(os.path.join(d, other))
        theirs = [i for i in _top_menus([os.path.join(d, "F4SE", "Plugins", "RobCo_Patcher", "Formlist")], other)
                  if i in orecs and orecs[i][0] == "FLST"]
        for m in mine:
            mname = recs[m][2].lower() or recs[m][1].lower()
            match = [t for t in theirs if (orecs[t][2].lower() or orecs[t][1].lower()) == mname]
            if not match and len(theirs) == 1 and len(mine) == 1:
                match = theirs
            for t in match:
                own_ix = len(omasters)
                tabs = [f"{other}|{lid:X}" for mi, lid in orecs[t][3][1:] if mi == own_ix]
                if not tabs:
                    continue
                lines.append(f"; {other}: its {orecs[t][2] or orecs[t][1]} menu")
                lines.append(f"filterByFormLists={name}|{m:X}:formsToAdd={','.join(tabs)}")
                lines.append(f"filterByFormLists=Fallout4.esm|106DA2:formsToRemove={other}|{t:X}")
                names = ", ".join(orecs[l][2] or orecs[l][1] if l in orecs else f"{other}|{l:X}"
                                  for mi, l in orecs[t][3][1:] if mi == own_ix)
                print(f"[plugin] menu hub: with {other} installed, its {names} "
                      f"go into {recs[m][2] or recs[m][1]} and its own menu leaves the main menu (from {d})", flush=True)
        if not any(other in ln for ln in lines if not ln.startswith(";")):
            print(f"[plugin] !! Absorb menus from: {other} has no top-level menu named like this plugin's "
                  f"({', '.join(recs[m][2] or recs[m][1] for m in mine)}) with tabs of its own in it")
            return False
    os.makedirs(ini_dir, exist_ok=True)
    with open(hub, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"[plugin] menu hub ini: {hub}", flush=True)
    return True


def ini_name(cfg):
    """the RobCo Patcher ini of this project: <plugin>.ini, or, when it's added to an existing plugin
    other projects may share, <plugin>_<project>.ini so they don't overwrite each other's"""
    pc = cfg["plugin"]
    stem = os.path.splitext(pc["file"])[0]
    sub = submenu_ids(pc)
    if sub:     # shared by the projects in this plugin that put their tab in this submenu
        return f"{stem}_{sub['tag']}.ini"
    if cfg.get("_merge_into") or pc.get("merge_into"):
        proj = os.path.basename(os.path.normpath(cfg.get("_build", ""))) or "forge"
        return f"{stem}_{proj}.ini"
    return stem + ".ini"


def boat_catalog_name(cfg):
    """Fusion Vehicles' catalog file of this project's boats, in Data\\F4SE\\Plugins\\B21_Vehicles:
    named after the plugin (and the project, when it shares a plugin), never like one of Fusion
    Vehicles' own files (Coupe.json...), which it would replace"""
    stem = os.path.splitext(cfg["plugin"]["file"])[0]
    if cfg.get("_merge_into") or cfg["plugin"].get("merge_into"):
        proj = os.path.basename(os.path.normpath(cfg.get("_build", ""))) or "forge"
        return f"FO4RGE_{stem}_{proj}.json"
    return f"FO4RGE_{stem}.json"


def beam_args(ob):
    """Beam reach (m), Beam angle (deg), Beam brightness (x vanilla) of a boat or vehicle row, as
    (radius in game units, cone in degrees, brightness in %), -1 for what stays vanilla; None if all empty."""
    out = []
    for key, scale in (("beam_reach", 70), ("beam_angle", 1), ("beam_brightness", 100)):
        val = str(ob.get(key, "") or "").strip()
        if not val:
            out.append(-1)
            continue
        try:
            f = float(val)
        except ValueError:
            print(f"[plugin] !! {ob['static']}: {key.replace('_', ' ')} must be a number, not {val!r}: kept vanilla")
            out.append(-1)
            continue
        out.append(max(1, round(f * scale)))
    return None if out == [-1, -1, -1] else tuple(out)


def with_health(v, ob):
    """Health on the object: how much damage the vehicle takes before it blows up (Fusion Vehicles'
    health; the defaults are a boat's 1000, a car's 900, a helicopter's 1500, the APC's 3000)"""
    h = str(ob.get("health", "") or "").strip()
    if h:
        try:
            v["health"] = max(1, int(float(h)))
            print(f"[plugin] {ob['static']}: health {v['health']} (Health)")
        except ValueError:
            print(f"[plugin] !! {ob['static']}: Health must be a number, kept {v.get('health')}")
    return v


def set_beam(v, ob, ids, plugin_name):
    """Point the vehicle's headlight at its own beam, when it has one."""
    bid = ids.get(("LIGH", ob["static"] + "_Beam"))
    if bid and v.get("fx"):
        v["fx"]["headlight"] = f"{plugin_name}|{bid}"
        print(f"[plugin] {ob['static']}: headlight beam {ob['static']}_Beam")


def paint_jobs(ob, ids, skins, pc, plugin_name):
    """skins as paint jobs, switched in Fusion Vehicles' Customize menu (the default first)"""
    paints = []
    for sk in skins:
        sid = ids.get(("MSWP", sk["swap"]))
        if sid:
            nm = next((o.get("name") for o in pc.get("objects", []) if o.get("skin") == sk["suffix"]),
                      sk["suffix"].strip("_").upper())
            paints.append({"name": nm, "swap": f"{plugin_name}|{sid}"})
    if paints and not ob.get("skin"):
        return [{"name": ob.get("name", "Default")}] + paints
    return []


def aircraft_extras(v, ob, m, plugin_name, ids, kind):
    """what helicopters and planes share: the stick in the pilot's hands, the gun, missiles, the headlight,
    seats and fuel"""
    fuel = str(ob.get("fuel", "") or "").strip().lower()
    wpn = str(ob.get("weapon", "") or "").strip().lower()
    if m.get("stick"):
        v["rider"] = {"steering": m["stick"]}
        if kind == "plane":
            # a jet pulls several g in a loop or a hard bank: at the default 10 degrees a g the pilot
            # folds over the stick; 2 keeps them in the seat, still leaning a little into the turns
            v["rider"]["lean_deg_per_g"] = 2.0
    wpn = str(ob.get("weapon", "") or "").strip().lower()
    if m.get("gun") and wpn != "none":
        # the vertibird's minigun, from the model's gun: it aims with the camera (GunAim), its barrels spin
        # while it fires (GunSpin)
        if m["gun"].get("fixed"):
            # two guns, one each side, fixed forward: they fire in turn toward where you look, a few degrees at most
            # from straight ahead, so the rounds stay clear of the helicopter
            muz, gname, aim = m["gun"]["muzzles"], "Miniguns" if len(m["gun"]["muzzles"]) > 1 else "Gun", \
                {"yaw_deg": 4.0, "pitch_deg": [-20.0, 6.0]}
        else:
            mz = {"node": m["gun"]["muzzle"], "aims": m["gun"]["aims"]}
            if m["gun"].get("spins"):
                mz["spins"] = m["gun"]["spins"]
            muz, gname, aim = [mz], "Nose gun", {"yaw_deg": 110.0, "pitch_deg": [-60.0, 15.0]}
        v["weapons"] = [{"weapon": "Fallout4.esm|064B87", "name": gname, "muzzles": muz,
                         "fire_sndr": "Fallout4.esm|0B21DA", "aim": aim,
                         "shots_per_charge": 120, "recharge_seconds": 8.0}]
        if wpn != "unlimited":
            v["weapons"][0]["ammo"] = "Fallout4.esm|01F66C"
        rid = ids.get(("PROJ", ob["static"] + "_Round"))
        if rid:
            # explosive rounds (Rounds): a 20 mm cannon's pace, each round bursting where it hits
            v["weapons"][0].update({"name": ("Cannon" if len(m["gun"]["muzzles"]) == 1 else "Cannons")
                                    if m["gun"].get("fixed") else "Nose cannon", "projectile": f"{plugin_name}|{rid}",
                                    "shot_seconds": 0.15, "shots_per_charge": 60})
    ms = str(ob.get("missiles", "") or "").strip().lower()
    if m.get("missiles") and ms not in ("no", "none", "off", "0"):
        # missiles from the pods: the game's missile launcher, fired from each pod in turn, a few at a time;
        # Q switches to them in flight. They take Missiles from your inventory unless Missiles is 'unlimited'
        mw, ma = ids.get(("VWEAP", "missile")), ids.get(("VAMMO", "missile"))
        if mw:
            msl = {"weapon": mw, "name": "Missiles", "muzzles": [{"node": n_} for n_ in m["missiles"]],
                   # fixed: straight along the nose, never turned toward the crosshair (a wing muzzle turned in
                   # toward a point on or near the helicopter fires its missile into it)
                   "aim": {"yaw_deg": 0.0, "pitch_deg": [0.0, 0.0]},
                   "shots_per_charge": max(2, 2 * len(m["missiles"])), "recharge_seconds": 12.0, "shot_seconds": 0.5}
            if ma and ms != "unlimited":
                msl["ammo"] = ma
            pid = ids.get(("PROJ", ob["static"] + "_Missile"))
            if pid:   # its own faster missile, so a turning helicopter doesn't catch it
                msl["projectile"] = f"{plugin_name}|{pid}"
            # Bay doors = missiles: the plane's bay doors (Fusion Vehicles' bay_doors) open while the missiles
            # are selected in the air, as for bombs
            if m.get("bay_doors"):
                msl["bay"] = True
            v.setdefault("weapons", []).append(msl)
        else:
            print(f"[plugin] !! {kind} {ob['static']}: the missile launcher wasn't found, so no missiles")
    if wpn not in ("", "none") and not m.get("gun"):
        print(f"[plugin] !! {kind} {ob['static']}: Weapon is {wpn}, but the model has no gun (name its parts Gun, "
              "Cannon or Turret, the barrels Barrel, and build the Model step again)")
    if m.get("lamps"):
        v["fx"] = {"headlight": "Fallout4.esm|22B18F", "lamps": {"at": m["lamps"]}}
    v["seats"] = [{"offset": [0.0, 0.0, 0.0]}] + m.get("followers", [])
    if fuel == "none":
        v["fuel"] = False
    else:
        v["fuel_type"] = FUEL.get(fuel, "coolant")
        v["fuel_rate"] = 1.5
    return v


def heli_entry(ob, m, plugin_name, ids, skins, pc):
    """a helicopter's catalog entry, after Fusion Vehicles' own Ka-26: rotor flight (cruise, boost, climb,
    sink, turn), its rotors spinning, wheel nodes where it stands, the vertibird's sounds, physics scaled
    to its weight"""
    try:
        speed = float(ob.get("top_speed") or 100)
        mass = float(ob.get("mass") or 0)
    except ValueError:
        print(f"[plugin] !! helicopter {ob['static']}: Top speed and Mass must be numbers")
        return None
    L_m, B_m = 2 * m["half_length"] / 70, 2 * m["half_beam"] / 70
    if mass <= 0:                          # about 400 kg a metre of length (the Ka-26: 3000 kg, 7.8 m)
        mass = round(max(600.0, 400.0 * L_m), -1)
    k = mass / 3000.0                      # the Ka-26's inertia and brakes, scaled to the weight
    # the rotors turn slower the more blades the main rotor has: at a real rotor's speed, a frame rate
    # dip makes four blades move a quarter turn a frame, and they look still (the tail rotor shares it)
    blades = max([r_.get("blades", 3) for r_ in m["rotors"] if r_["node"] == "RotorMain"] or [3])
    rpm = int(min(300, 480 / blades))
    fuel = str(ob.get("fuel", "") or "").strip().lower()
    v = {"editor_id": ob["static"], "build_class": "light_aircraft", "health": 1500,
         "explosion": "Fallout4.esm|023D3B", "trunk": 100, "chase_distance": round(max(900.0, 70.0 * L_m * 2.2), -1),
         "rotor": {"flight": {"cruise_kmh": round(0.65 * speed), "boost_kmh": round(speed),
                              "climb": 7.0, "sink": 6.0, "turn_deg_per_s": 55.0, "cruise_lean_deg": 10.0},
                   "rotors": {"rpm": rpm, "nodes": [{"node": r_["node"], "axis": r_["axis"]} for r_ in m["rotors"]]}},
         "sounds": {"engine_start": {"start_sndr": "Fallout4.esm|1886EF"},
                    "motor": {"start_sndr": "Fallout4.esm|2216C4", "stop_sndr": "Fallout4.esm|2216C9",
                              "rtpc": "throttle", "pitch": [1.0, 1.2]},
                    "flight": {"start_sndr": "Fallout4.esm|2305D4", "rtpc": "throttle", "pitch": [1.0, 1.3]},
                    "headlight_on": {"start_sndr": "Fallout4.esm|0481C0"},
                    "headlight_off": {"start_sndr": "Fallout4.esm|0481C1"}},
         "back": True,
         "wheels": [dict({"node": w["node"], "axle": w["axle"]}, **({"handbrake": True} if w["handbrake"] else {}))
                    for w in m["wheels"]],
         "physics": {"chassis": {"mass": mass, "unit_inertia_yaw": round(8.0 * max(0.5, k ** 0.5), 1),
                                 "unit_inertia_roll": round(6.0 * max(0.5, k ** 0.5), 1),
                                 "unit_inertia_pitch": round(8.0 * max(0.5, k ** 0.5), 1)},
                     "driver_input": {"steer_seconds": 0.4, "auto_reverse": False},
                     "engine": {"resistance_factor_at_min_rpm": 0.0, "resistance_factor_at_opt_rpm": 0.0,
                                "resistance_factor_at_max_rpm": 0.0},
                     "transmission": {"gear_ratios": [1.0], "top_speed_kmh": round(speed)},
                     "brake": {"max_braking_torque": round(4500.0 * k)},
                     "wheel": {"radius": 0.2, "width": 0.15, "mass": 20.0, "friction": 1.2},
                     "suspension": {"suspension_length": 0.2, "suspension_sag": 0.07, "suspension_strength": 35.0,
                                    "damping_compression": 3.0, "damping_relaxation": 2.0},
                     "aerodynamics": {"drag_coefficient": 0.0, "lift_coefficient": 0.0, "extra_gravity": [0.0, 0.0, 0.0]},
                     "velocity_damper": {"normal_spin_damping": 0.0, "collision_threshold": 100.0}}}
    if not m["rotors"]:
        print(f"[plugin] !! helicopter {ob['static']}: no rotor in the model (name its parts Rotor, Prop or Blade "
              "and build the Model step again)")
        return None
    aircraft_extras(v, ob, m, plugin_name, ids, "helicopter")
    paints = paint_jobs(ob, ids, skins, pc, plugin_name)
    if paints:
        v["paints"] = paints
    print(f"[plugin] helicopter {ob['static']}: {L_m:.1f} m long, {mass:.0f} kg, cruise {0.65 * speed:.0f} / "
          f"boost {speed:.0f} km/h, {len(m['rotors'])} rotor(s) at {rpm} rpm, {len(v['seats']) - 1} follower seat(s), "
          + (("two fixed side guns" if m["gun"].get("fixed") else "a nose gun") + (" with spinning barrels" if m["gun"].get("spins") else "")
             + (" firing explosive rounds" if v["weapons"][0].get("projectile") else "") + ", " if v.get("weapons") and m.get("gun") else "")
          + (f"missiles from {len(m['missiles'])} pod(s) (Q switches), " if any(w_.get("name") == "Missiles" for w_ in v.get("weapons", [])) else "")
          + f"fuel {v.get('fuel_type', 'none')}" + (f", {len(paints) - 1} paint job(s) from your skins" if paints else ""))
    return v


def plane_entry(ob, m, plugin_name, ids, skins, pc):
    """a plane's catalog entry, after Fusion Vehicles' own jet: fixed-wing flight (stall and top speed), the
    landing gear folding away, wheels under it (the front one steers), jet flames at the exhaust, the jet's
    sounds, physics scaled to its weight"""
    try:
        top = float(ob.get("top_speed") or 300)
        stall = float(ob.get("stall_speed") or 0) or round(0.4 * top)
        mass = float(ob.get("mass") or 0)
    except ValueError:
        print(f"[plugin] !! plane {ob['static']}: Top speed, Stall speed and Mass must be numbers")
        return None
    if stall >= top:
        print(f"[plugin] !! plane {ob['static']}: Stall speed ({stall:.0f}) must be under Top speed ({top:.0f})")
        return None
    L_m = 2 * m["half_length"] / 70
    if mass <= 0:                          # about 400 kg a metre of length (Fusion Vehicles' jet: 6000 kg)
        mass = round(max(1500.0, 400.0 * L_m), -1)
    k = mass / 6000.0
    whs = m["wheels"]
    main = [w for w in whs if w.get("handbrake")] or whs
    wr = round(sum(w.get("radius", 0.35) for w in main) / len(main), 3)
    ww = round(sum(w.get("width", 0.2) for w in main) / len(main), 3)
    plane = {"flight": {"stall_kmh": round(stall), "top_speed_kmh": round(top), "thrust": 14.0,
                        "roll_deg_per_s": 120.0, "pitch_deg_per_s": 60.0}}
    if m.get("gear"):
        plane["gear"] = {"seconds": 3.0, "parts": [dict({"node": g["node"]}, **({"closes": True} if g.get("closes") else {}),
                                                         **({"keys": g["keys"]} if g.get("keys") else {}))
                                                    for g in m["gear"]]}
    if m.get("bay_doors"):
        plane["bay_doors"] = {"seconds": 1.0, "parts": [dict(g) for g in m["bay_doors"]]}
    if m.get("nozzles"):
        plane["flames"] = {"model": "Effects\\Rocket01Projectile.nif", "node": "RocketFire01", "size": float(m.get("flame_size") or 5.0),
                           "nozzles": m["nozzles"]}
    wheels = []
    for w in whs:
        e = {"node": w["node"], "axle": w["axle"]}
        if w.get("steers"):
            e["steers"] = True
        if w.get("handbrake"):
            e["handbrake"] = True
        if w.get("radius") and abs(w["radius"] - wr) > 0.02:
            e.update(radius=w["radius"], width=w.get("width", ww))
        wheels.append(e)
    v = {"editor_id": ob["static"], "build_class": "advanced_aircraft", "health": 1500,
         "explosion": "Fallout4.esm|023D3B", "trunk": 10, "chase_distance": round(max(1200.0, 70.0 * L_m * 1.1), -1),
         "plane": plane,
         "sounds": {"engine_start": {"start_sndr": "B21_Vehicles.esp|0008C9", "loops_after": 6.5},
                    "idle": {"start_sndr": "B21_Vehicles.esp|0008CB", "rtpc": "throttle", "pitch": [1.0, 1.2]},
                    "motor": {"start_sndr": "B21_Vehicles.esp|0008CC", "stop_sndr": "B21_Vehicles.esp|0008CA",
                              "rtpc": "throttle", "pitch": [0.9, 1.25]},
                    "jet": {"start_sndr": "Fallout4.esm|0528EC", "rtpc": "throttle", "pitch": [0.9, 1.1],
                            "throttle_db": [60.0, 0.0]},
                    "headlight_on": {"start_sndr": "Fallout4.esm|0481C0"},
                    "headlight_off": {"start_sndr": "Fallout4.esm|0481C1"}},
         "wheels": wheels,
         "physics": {"chassis": {"mass": mass, "unit_inertia_yaw": round(10.0 * max(0.5, k ** 0.5), 1),
                                 "unit_inertia_roll": round(6.0 * max(0.5, k ** 0.5), 1),
                                 "unit_inertia_pitch": round(10.0 * max(0.5, k ** 0.5), 1)},
                     "driver_input": {"steer_seconds": 0.4, "auto_reverse": False},
                     "steering": {"max_steering_angle_deg": 40.0, "max_speed_full_steering_angle_kmh": 30.0},
                     "engine": {"resistance_factor_at_min_rpm": 0.0, "resistance_factor_at_opt_rpm": 0.0,
                                "resistance_factor_at_max_rpm": 0.0},
                     "transmission": {"gear_ratios": [1.0], "top_speed_kmh": 200.0},
                     "brake": {"max_braking_torque": round(8000.0 * k)},
                     "wheel": {"radius": wr, "width": ww, "mass": 30.0, "friction": 1.2},
                     "suspension": {"suspension_length": 0.3, "suspension_sag": 0.08, "suspension_strength": 40.0,
                                    "damping_compression": 3.0, "damping_relaxation": 2.0},
                     "aerodynamics": {"drag_coefficient": 0.0, "lift_coefficient": 0.0, "extra_gravity": [0.0, 0.0, 0.0]},
                     "velocity_damper": {"normal_spin_damping": 0.0, "collision_threshold": 100.0}}}
    aircraft_extras(v, ob, m, plugin_name, ids, "plane")
    # chase view only, as Fusion Vehicles' own jet and Stingray: the game's first-person camera can't roll, so in
    # a bank or a loop the view swings out of the cockpit. First person = yes keeps it
    if str(ob.get("first_person", "") or "").strip().lower() not in ("yes", "true", "1", "on"):
        v["first_person"] = False
    paints = paint_jobs(ob, ids, skins, pc, plugin_name)
    if paints:
        v["paints"] = paints
    print(f"[plugin] plane {ob['static']}: {L_m:.1f} m long, {mass:.0f} kg, stall {stall:.0f} / top {top:.0f} km/h, "
          f"{len(wheels)} wheels" + (", landing gear that folds away" if m.get("gear") else "")
          + (f", {len(m['nozzles'])} jet flame(s)" if m.get("nozzles") else "")
          + f", {len(v['seats']) - 1} follower seat(s)"
          + (f", {', '.join(w_['name'].lower() for w_ in v['weapons'])}" if v.get("weapons") else "")
          + f", fuel {v.get('fuel_type', 'none')}" + (f", {len(paints) - 1} paint job(s) from your skins" if paints else ""))
    return v


def car_entry(ob, m, plugin_name, ids, skins, pc):
    """a ground vehicle's catalog entry, after Fusion Vehicles' own sedan: its wheels, suspension that
    holds the body where the model shows it, the driver's hands on the steering wheel, headlights,
    the sedan's sounds and physics scaled to its weight"""
    try:
        speed = float(ob.get("top_speed") or 110)
        mass = float(ob.get("mass") or 0)
    except ValueError:
        print(f"[plugin] !! vehicle {ob['static']}: Top speed and Mass must be numbers")
        return None
    L_m, B_m = 2 * m["half_length"] / 70, 2 * m["half_beam"] / 70
    if mass <= 0:                          # about 170 kg a square metre, as Fusion Vehicles' sedan
        mass = round(max(200.0, 170.0 * L_m * B_m), -1)
    n = len(m["wheels"])
    radii = [w["radius"] for w in m["wheels"]]
    r0 = round(sum(radii) / n, 3)
    w0 = round(sum(w["width"] for w in m["wheels"]) / n, 3)
    strength = round(14.8 / (n * 0.1), 2)  # holds the body where the model shows it (sag 0.1 each)
    wheels = []
    for w in m["wheels"]:
        e = {"node": w["node"], "axle": w["axle"]}
        if w["steers"]:
            e["steers"] = True
        if w["handbrake"]:
            e["handbrake"] = True
        if abs(w["radius"] - r0) > 0.05 * r0:
            e["radius"] = w["radius"]
        wheels.append(e)
    fuel = str(ob.get("fuel", "") or "").strip().lower()
    v = {"editor_id": ob["static"], "build_class": "car", "health": 900, "explosion": "Fallout4.esm|023D3B",
         "reorient": {"strength": 10.0, "damping": 4.0}, "trunk": 100,
         "chase_distance": round(max(650.0, L_m * 140), -1),
         "wheels": wheels,
         "fx": {"headlight": "Fallout4.esm|22B18F", "lamps": {"at": m["lamps"]}},
         "sounds": {
             "headlight_on": {"start_sndr": "Fallout4.esm|0481C0"},
             "headlight_off": {"start_sndr": "Fallout4.esm|0481C1"},
             "horn": {"start_sndr": "B21_Vehicles.esp|00083A"},
             "engine_start": {"start_sndr": "B21_Vehicles.esp|000861", "loops_after": 2.5},
             "idle": {"start_sndr": "B21_Vehicles.esp|000862", "rtpc": "rpm", "pitch": [1.0, 1.5]},
             "motor": {"start_sndr": "B21_Vehicles.esp|000863", "stop_sndr": "B21_Vehicles.esp|000864",
                       "rtpc": "rpm", "pitch": [0.6, 1.1]},
             "gear_change": {"start_sndr": "B21_Vehicles.esp|000865"}},
         "physics": {"chassis": {"mass": mass, "torque_roll_factor": 0.3},
                     "driver_input": {"steer_seconds": 0.3},
                     "steering": {"max_steering_angle_deg": 30.0, "max_speed_full_steering_angle_kmh": 30.0,
                                  "shown_steering_angle_deg": 20.0},
                     "engine": {"max_torque": round(mass / 12, 1)},
                     "transmission": {"top_speed_kmh": speed},
                     "wheel": {"radius": r0, "width": w0, "mass": 22.0, "friction": 1.2},
                     "suspension": {"suspension_length": 0.25, "suspension_sag": 0.1,
                                    "suspension_strength": strength, "damping_compression": 3.0,
                                    "damping_relaxation": 1.75}}}
    rider = {"lean_deg_per_g": 10.0}
    if m.get("roof"):
        rider["roof"] = m["roof"]
    if m.get("steering"):
        rider["steering"] = dict(m["steering"], turn_deg=80.0)
    if m.get("feet"):
        rider["feet"] = {"left": m["feet"][0], "right": m["feet"][1]}
    v["rider"] = rider
    if m.get("followers"):                     # your Passenger empties
        v["seats"] = [{"offset": [0.0, 0.0, 0.0]}] + m["followers"]
    elif m.get("passenger"):
        v["seats"] = [{"offset": [0.0, 0.0, 0.0]}, {"offset": m["passenger"]}]
    if fuel == "none":
        v["fuel"] = False
    else:
        v["fuel_type"] = FUEL_CAR.get(fuel, "fusion_core")
    paints = []
    for sk in skins:
        sid = ids.get(("MSWP", sk["swap"]))
        if sid:
            nm = next((o.get("name") for o in pc.get("objects", []) if o.get("skin") == sk["suffix"]),
                      sk["suffix"].strip("_").upper())
            paints.append({"name": nm, "swap": f"{plugin_name}|{sid}"})
    if paints and not ob.get("skin"):
        v["paints"] = [{"name": ob.get("name", "Default")}] + paints
    else:
        paints = []
    print(f"[plugin] vehicle {ob['static']}: {L_m:.1f} m x {B_m:.1f} m, {n} wheels, {mass:.0f} kg, "
          f"{speed:.0f} km/h, fuel {v.get('fuel_type', 'none')}"
          + (f", {len(paints)} paint job(s) from your skins" if paints else ""))
    return v


FUEL_CAR = {"": "fusion_core", "coolant": "coolant", "oil": "oil", "fusion_core": "fusion_core",
            "fusion core": "fusion_core"}
FUEL = {"": "coolant", "coolant": "coolant", "oil": "oil", "fusion_core": "fusion_core", "fusion core": "fusion_core"}


def write_boat_catalog(cfg, result_path, out_data, plugin_name):
    """the catalog that makes this project's boats drivable with Fusion Vehicles
    (github.com/Bryant-21/b21_vehicles): one entry per boat, keyed by its furniture record"""
    pc = cfg["plugin"]
    boats = [ob for ob in pc.get("objects", []) if ob.get("type") in ("boat", "vehicle", "helicopter", "plane")]
    cdir = os.path.join(out_data, "F4SE", "Plugins", "B21_Vehicles")
    cpath = os.path.join(cdir, boat_catalog_name(cfg))
    if not boats:
        if os.path.isfile(cpath):
            os.remove(cpath)
        return True
    ids = {}
    for line in open(result_path, encoding="utf-8", errors="replace").read().splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[0] == "FORGE-ID":
            ids[(parts[1], parts[2])] = parts[3]
    try:
        with open(os.path.join(cfg["_build"], "_work", "forge_boat.json")) as f:
            meas = json.load(f)
    except (OSError, ValueError):
        print("[plugin] !! boats: no measurements from the Model step (run it first)")
        return False
    skins = [sk for sk in cfg.get("materials", {}).get("skins", []) if sk.get("suffix") and sk.get("swap")]
    vehicles = {}
    for ob in boats:
        fid = ids.get(("FURN", ob["static"]))
        m = meas.get(ob["model"].replace("/", "\\").lower())
        if not fid or not m:
            print(f"[plugin] !! boat {ob['static']}: " + ("no record ID from FO4Edit" if not fid else
                  f"no measurements for {ob['model']} (build its Model step)"))
            return False
        try:
            speed = float(ob.get("top_speed") or 50)
            mass = float(ob.get("mass") or 0)
        except ValueError:
            print(f"[plugin] !! boat {ob['static']}: Top speed and Mass must be numbers")
            return False
        if ob.get("type") == "plane" or m.get("plane"):
            v = plane_entry(ob, m, plugin_name, ids, skins, pc)
            if v is None:
                return False
            set_beam(v, ob, ids, plugin_name)
            vehicles[f"{plugin_name}|{fid}"] = with_health(v, ob)
            continue
        if ob.get("type") == "helicopter" or m.get("heli"):
            v = heli_entry(ob, m, plugin_name, ids, skins, pc)
            if v is None:
                return False
            set_beam(v, ob, ids, plugin_name)
            vehicles[f"{plugin_name}|{fid}"] = with_health(v, ob)
            continue
        if ob.get("type") == "vehicle" or m.get("car"):
            v = car_entry(ob, m, plugin_name, ids, skins, pc)
            if v is None:
                return False
            set_beam(v, ob, ids, plugin_name)
            vehicles[f"{plugin_name}|{fid}"] = with_health(v, ob)
            continue
        L_m, B_m = 2 * m["half_length"] / 70, 2 * m["half_beam"] / 70
        if mass <= 0:                      # about 100 kg a square metre of deck, as small boats are
            mass = round(max(150.0, 100.0 * L_m * B_m), -1)
        fuel = str(ob.get("fuel", "") or "").strip().lower()
        v = {"editor_id": ob["static"], "build_class": "motorboat", "health": 1000,
             "boat": {"draft": m["draft"], "half_beam": m["half_beam"], "half_length": m["half_length"],
                      "propeller": m["propeller"], "thrust": round(min(3.0, max(0.5, speed / 25)), 2),
                      "top_speed_kmh": speed, "turn_deg_per_s": 30.0},
             "sounds": {
                 "water_idle": {"start_sndr": "B21_Vehicles.esp|000C60", "rtpc": "speed", "throttle_db": [-40, 40]},
                 "water": {"start_sndr": "B21_Vehicles.esp|000C61", "rtpc": "speed", "pitch": [0.8, 1.2],
                           "throttle_db": [40, -40]},
                 "horn": {"start_sndr": "B21_Vehicles.esp|000836"},
                 "motor": {"start_sndr": "Fallout4.esm|062BC7", "rtpc": "rpm"},
                 "headlight_on": {"start_sndr": "Fallout4.esm|0481C0"},
                 "headlight_off": {"start_sndr": "Fallout4.esm|0481C1"}},
             "wheels": [{"node": "BoatWheelFL", "axle": 0, "steers": True},
                        {"node": "BoatWheelFR", "axle": 0, "steers": True},
                        {"node": "BoatWheelRL", "axle": 1}, {"node": "BoatWheelRR", "axle": 1}],
             "physics": {"chassis": {"mass": mass},
                         "transmission": {"gear_ratios": [1.0]},
                         "wheel": {"radius": 0.3, "width": 0.2, "mass": 20.0},
                         "suspension": {"suspension_length": 0.2},
                         "aerodynamics": {"drag_coefficient": 0.0, "lift_coefficient": 0.0,
                                          "extra_gravity": [0.0, 0.0, 0.0]},
                         "velocity_damper": {"normal_spin_damping": 0.0, "collision_threshold": 100.0}}}
        if m.get("propeller_spin"):            # propellers that turn as you drive
            ps = m["propeller_spin"]
            spin = {"axis": ps[0]["axis"], "rpm": 600.0}
            if len(ps) == 1:
                spin["node"] = ps[0]["node"]
            else:
                spin["nodes"] = [p["node"] for p in ps]
            v["boat"]["propeller_spin"] = spin
        if m.get("steering"):                  # the steering wheel turns, the driver's hands on it
            v["rider"] = {"lean_deg_per_g": 0.0, "steering": m["steering"]}
        if m.get("lamps"):                     # the headlight (R): the workshop spotlight's beam, as Fusion's cars
            v["fx"] = {"headlight": "Fallout4.esm|22B18F", "lamps": {"at": m["lamps"]}}
        if m.get("followers"):                 # where followers ride: the driver's place, then theirs
            v["seats"] = [{"offset": [0.0, 0.0, 0.0]}] + m["followers"]
        if fuel == "none":
            v["fuel"] = False
        else:
            v["fuel_type"] = FUEL.get(fuel, "coolant")
        # skins as paint jobs, switched in Fusion Vehicles' Customize menu
        paints = []
        for sk in skins:
            sid = ids.get(("MSWP", sk["swap"]))
            if sid:
                nm = next((o.get("name") for o in pc.get("objects", []) if o.get("skin") == sk["suffix"]),
                          sk["suffix"].strip("_").upper())
                paints.append({"name": nm, "swap": f"{plugin_name}|{sid}"})
        if paints and not ob.get("skin"):       # the default boat; a skin's own row already wears it
            v["paints"] = [{"name": ob.get("name", "Default")}] + paints
        else:
            paints = []
        set_beam(v, ob, ids, plugin_name)
        vehicles[f"{plugin_name}|{fid}"] = with_health(v, ob)
        print(f"[plugin] boat {ob['static']}: {plugin_name}|{fid}, {L_m:.1f} m x {B_m:.1f} m, {mass:.0f} kg, "
              f"{speed:.0f} km/h, fuel {v.get('fuel_type', 'none')}"
              + (f", {len(paints)} paint job(s) from your skins" if paints else ""))
    os.makedirs(cdir, exist_ok=True)
    with open(cpath, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "vehicles": vehicles}, f, indent=2)
    print(f"[plugin] Fusion Vehicles catalog: {cpath} (drivable with Fusion Vehicles and F4SE installed)")
    return True


def generate(cfg, pdir, result_path, ini_dir):
    pc = cfg["plugin"]
    for ob in pc.get("objects", []):
        if ob.get("type", "static") not in SIGS:
            raise SystemExit(f"[plugin] !! {ob.get('name')}: type '{ob.get('type')}' isn't supported yet "
                             f"(use one of: {', '.join(SIGS)})")
    # two rows with one EditorID write one record: the last row wins and the other object vanishes
    seen = {}
    for ob in pc.get("objects", []):
        k = str(ob.get("static", "")).lower()
        if k in seen:
            raise SystemExit(f"[plugin] !! objects '{seen[k]}' and '{ob.get('name')}' both have the EditorID "
                             f"{ob.get('static')} (a copied row?): they'd be one record, and only the last row "
                             "would be in the game. Give each object its own EditorID in the Objects tab")
        seen[k] = ob.get("name")
    # objects the Model step sets up (seats, doors, lights...) must use the mesh it makes
    _out = str(cfg.get("nif", {}).get("output", ""))
    _outs = {_out.replace("/", "\\").lower(),
             (os.path.splitext(_out)[0] + "_bob.nif").replace("/", "\\").lower()}
    for ob in pc.get("objects", []):
        if (_out and ob.get("type", "static") not in ("static", "container")
                and str(ob.get("model", "")).replace("/", "\\").lower() not in _outs):
            raise SystemExit(f"[plugin] !! {ob.get('static')}: its Mesh is {ob.get('model')}, but the Model "
                             f"section's Mesh path is {_out}. A {ob.get('type')} is set up by the Model step "
                             "(seats, wheel, collision...) only in the mesh it makes: give both the same path, "
                             "then build again from the Model step")
    mc = cfg.get("materials", {})
    L = []
    L.append(f"  ForgeBegin({q(pc['file'])}, {'True' if pc.get('esl', True) else 'False'}, {q(result_path)});")
    L.append("  if Assigned(plugin) then begin")
    # material swaps, derived from the materials stage: <dir>\<set>.bgsm -> <dir>\<set><suffix>.bgsm
    sets = {s["name"]: s.get("dir", "") for s in mc.get("set", [])}
    _proj = re.sub(r"[^A-Za-z0-9_]", "", os.path.basename(os.path.normpath(cfg.get("_build", ""))) or "forge")
    for sk in mc.get("skins", []):
        if sk.get("suffix") and not str(sk.get("swap", "") or "").strip():
            # no EditorID given: make one, or the skin's objects would silently get no swap at all
            sk["swap"] = f"{_proj}_Swap{re.sub(r'[^A-Za-z0-9_]', '', sk['suffix'])}"
            print(f"[plugin] skin {sk['suffix']}: Material swap EditorID is empty, so it's {sk['swap']}", flush=True)
        unknown = [n for n in (sk.get("sets") or []) if n not in sets]
        if unknown:
            raise SystemExit(f"[plugin] !! skin {sk.get('suffix')}: 'Material sets it changes' names {', '.join(unknown)}, "
                             f"which isn't a material set (the Name column in Materials: {', '.join(sets)})")
        if not sk.get("suffix"):
            continue
        L.append(f"    SwapBegin({q(sk['swap'])});")
        for nm in (sk.get("sets") or list(sets)):
            d = sets.get(nm, "")
            pre = (d + "\\") if d else ""
            L.append(f"    SwapPair({q(pre + nm + '.bgsm')}, {q(pre + nm + sk['suffix'] + '.bgsm')});")
        L.append("    SwapEnd;")
    swap_of = {sk.get("suffix", ""): sk.get("swap", "") for sk in mc.get("skins", [])}
    # bounds from the nif stage
    bounds = {}
    bp = os.path.join(cfg["_build"], "_work", "bounds.json")
    if os.path.isfile(bp):
        with open(bp) as f:
            bounds = json.load(f)
    seats = {}                                           # furniture: written by the Model stage
    mp = os.path.join(cfg["_build"], "_work", "markers.json")
    if os.path.isfile(mp):
        with open(mp) as f:
            seats = json.load(f)
    for ob in pc["objects"]:
        swap = swap_of.get(ob.get("skin", ""), "") if ob.get("skin") else ""
        b = bounds.get(ob["model"].replace("/", "\\").lower())
        bargs = ", ".join(str(int(v)) for v in b) if b else "0, 0, 0, 0, 0, 0"
        kind = ob.get("type", "static")
        gives = parse_gives(ob.get("name", ob["static"]), ob.get("gives", ""))
        resource = kind == "static" and bool(gives)     # counts in the settlement: needs the workshop script
        for av, v in gives:
            L.append(f"    PropAdd({q(av)}, {round(v * 1000)});")
        if resource:
            L.append(f"    MakeResource({q(ob['static'])}, {q(ob['name'])}, {q(ob['model'])}, {q(swap)}, "
                     f"{q(ob.get('template', ''))}, {'True' if b else 'False'}, {bargs});")
        elif kind in ("furniture", "bed", "boat", "vehicle", "helicopter", "plane"):
            mk = ob["model"].replace("/", "\\").lower()
            for x, y, z, h in seats.get(mk, []):
                if kind == "bed" and mk in seats.get("_auto", []):
                    z = -9999.99                # auto-placed bed: lie at the height the vanilla bed uses
                L.append(f"    SeatAdd({round(x * 100)}, {round(y * 100)}, {round(z * 100)}, {round(h * 10000)});")
            # a boat (Fusion Vehicles) is a chair to the game: a copy of the vanilla single-seat chair
            # NpcChairAirplaneSit01, as its guide says, gettable from every side (marker type 3)
            tmpl = ob.get("template", "") or ("NpcChairAirplaneSit01" if kind in ("boat", "vehicle", "helicopter", "plane") else "")
            L.append(f"    MakeFurniture({q(ob['static'])}, {q(ob['name'])}, {q(ob['model'])}, {q(swap)}, "
                     f"{q(tmpl)}, {'True' if b else 'False'}, {bargs}, "
                     f"{2 if kind == 'bed' else 3 if kind in ('boat', 'vehicle', 'helicopter', 'plane') else 1});")
            if kind in ("boat", "vehicle", "helicopter", "plane"):
                L.append(f"    SayID('FURN', {q(ob['static'])});")
                # what the Model step found on it: no round or missile records for an aircraft with no gun or pods
                try:
                    with open(os.path.join(cfg["_build"], "_work", "forge_boat.json")) as f_:
                        am_ = json.load(f_).get(ob["model"].replace("/", "\\").lower())
                except (OSError, ValueError, KeyError):
                    am_ = None
                if kind in ("helicopter", "plane") and (am_ is None or am_.get("gun")) \
                        and str(ob.get("weapon", "") or "").strip().lower() != "none" \
                        and str(ob.get("rounds", "") or "").strip().lower() != "bullets":
                    try:
                        dmg = int(float(ob.get("round_damage") or 30))
                    except ValueError:
                        dmg = 30
                    L.append(f"    MakeRound({q(ob['static'] + '_Round')}, {dmg}, 120);")
                    L.append(f"    SayID('PROJ', {q(ob['static'] + '_Round')});")
                if kind in ("helicopter", "plane") and (am_ is None or am_.get("missiles")) \
                        and str(ob.get("missiles", "") or "").strip().lower() not in ("no", "none", "off", "0") \
                        and not any(l_.startswith(f"    SayMissiles({q(ob['static'] + '_Missile')}") for l_ in L):
                    # a plane's missile flies at three times its top speed, so a diving jet can't catch it
                    try:
                        _top = float(ob.get("top_speed") or 300) if kind == "plane" else 0.0
                    except ValueError:
                        _top = 300.0
                    L.append(f"    SayMissiles({q(ob['static'] + '_Missile')}, {int(round(3 * _top / 3.6 * 70, -2))});")
                ba = beam_args(ob)
                if ba:
                    L.append(f"    MakeBeam({q(ob['static'] + '_Beam')}, {ba[0]}, {ba[1]}, {ba[2]});")
                    L.append(f"    SayID('LIGH', {q(ob['static'] + '_Beam')});")
                for sw in swap_of.values():
                    if sw and f"    SayID('MSWP', {q(sw)});" not in L:
                        L.append(f"    SayID('MSWP', {q(sw)});")
        elif kind == "light":
            nm = ob.get("name", ob["static"])
            cr, cg, cb = light_colour(nm, ob.get("light_colour", ""))
            rad = num(nm, "light range", ob.get("light_range"))
            fade = num(nm, "brightness", ob.get("brightness"))
            mount = str(ob.get("mount", "floor")).lower()
            hint = {"ceiling": "ceiling", "wall": "wall"}.get(mount, "lamp")
            powered = str(ob.get("powered", True)).lower() not in ("false", "no", "0")
            L.append(f"    MakeLight({q(ob['static'])}, {q(nm)}, {q(ob['model'])}, {q(swap)}, "
                     f"{q(ob.get('template', ''))}, {q(hint)}, {'True' if powered else 'False'}, "
                     f"{'True' if b else 'False'}, {bargs}, {cr}, {cg}, {cb}, "
                     f"{round(rad * 70) if rad >= 0 else -1}, {round(fade * 100) if fade >= 0 else -1});")
        elif kind == "door":
            gar = str(ob.get("door_motion", "") or "").lower() == "garage"
            if str(ob.get("door_motion", "") or "").lower() == "animated":   # the nif stage measured it
                try:
                    with open(os.path.join(cfg["_build"], "_work", "forge_door.json")) as f:
                        gar = bool(json.load(f).get("garage"))
                except (OSError, ValueError):
                    pass
            L.append(f"    MakeDoor({q(ob['static'])}, {q(ob['name'])}, {q(ob['model'])}, {q(swap)}, "
                     f"{q(ob.get('template', ''))}, {'True' if gar else 'False'}, {'True' if b else 'False'}, {bargs});")
        elif kind == "switch":
            L.append(f"    MakeSwitch({q(ob['static'])}, {q(ob['name'])}, {q(ob['model'])}, {q(swap)}, "
                     f"{q(ob.get('template', ''))}, {'True' if b else 'False'}, {bargs});")
        elif kind == "container":
            L.append(f"    MakeContainer({q(ob['static'])}, {q(ob['name'])}, {q(ob['model'])}, {q(swap)}, "
                     f"{q(ob.get('template', ''))}, {'True' if b else 'False'}, {bargs});")
        else:
            L.append(f"    MakeStatic({q(ob['static'])}, {q(ob['name'])}, {q(ob['model'])}, {q(swap)}, "
                     f"{'True' if b else 'False'}, {bargs});")
        L.append(f"    ApplyProps({q(sig_of(ob))}, {q(ob['static'])}, {'False' if kind == 'static' and not resource else 'True'});")
    # an empty Tab name or keyword (the window leaves empty fields out): defaults, not a crash
    tab = dict(pc.get("tab") or {})
    _stem = os.path.splitext(pc["file"])[0]
    _sub = " ".join(str(pc.get("submenu", "") or "").split())
    if not str(tab.get("name", "") or "").strip() and (pc.get("place") or {}).get("kind") == "category" \
            and not wrap_ids(pc):
        tab["name"] = _stem                     # straight into a category: no tab is made, nothing to say
    elif not str(tab.get("name", "") or "").strip():
        if _sub:            # New submenu with no Tab name: one level, a tab with that name, objects in it
            tab["name"] = _sub
            print(f"[plugin] Tab name is empty: \"{_sub}\" (New submenu) is made as your tab, holding the "
                  "objects itself (no extra level; give a Tab name to put a tab inside the submenu)", flush=True)
        else:
            tab["name"] = (cfg.get("mod") or {}).get("name") or _stem
            print(f"[plugin] Tab name is empty: the tab is called \"{tab['name']}\" (the mod's name)", flush=True)
    if not str(tab.get("keyword", "") or "").strip():
        tab["keyword"] = re.sub(r"[^A-Za-z0-9_]", "", _stem) + "_WorkshopFilter"
    place = effective_place(pc)
    if place.get("kind") in ("list", "category") and place.get("file") and place.get("id"):
        L.append(f"    SetPlace({q(place['kind'])}, {q(place['file'])}, {q(place['id'])}, "
                 f"{q(place.get('label', ''))});")
    if wrap_ids(pc):
        L.append(f"    WrapCategory({q(place['parent_file'])}, {q(place['parent_id'])}, {q(wrap_ids(pc))});")
    # the plugin's own project puts its tab in the menu; one added to the plugin shares a tab of the same name
    L.append(f"    tabOwner := {'False' if pc.get('merge_into') else 'True'};")
    L.append(f"    MakeTab({q(tab['keyword'])}, {q(tab['name'])}, {q(pc.get('menu', 'Decorations'))});")
    if tab.get("icon"):
        L.append(f"    MakeTabIcon({q(tab['icon'])}, {q(tab.get('icon_mesh', pc['objects'][0]['model']))});")
    sub = submenu_ids(pc)
    if sub:
        L.append(f"    MakeSubmenu({q(sub['list'])}, {q(sub['keyword'])}, {q(sub['name'])}, {q(sub['icon'])}, "
                 f"{q(tab.get('icon_mesh', pc['objects'][0]['model']) if tab.get('icon') else '')});")
    for k, v in pc.get("components", {}).items():
        L.append(f"    CompAdd({q(k)}, {int(v)});")
    used_recipes, used_icons = set(), set()
    for ob in pc["objects"]:
        swap = swap_of.get(ob.get("skin", ""), "") if ob.get("skin") else ""
        for pk in split_list(ob.get("perks", "")):
            L.append(f"    PerkAdd({q(pk)});")
        rec = ob["recipe"]
        if rec.lower() in used_recipes:
            # a copied row keeps the recipe's name: one recipe would replace the other, and only
            # one object would show in the workshop
            new = "workshop_co_" + ob["static"]
            print(f"[plugin] note: {ob['static']}'s Recipe is {rec}, as another object's (a copied row?): "
                  f"it gets {new}, so both show in the workshop", flush=True)
            rec = new
        used_recipes.add(rec.lower())
        icon = str(ob.get("icon", "") or "")
        if icon and icon.lower() in used_icons:
            # a copied row keeps the icon's name: both recipes would show one icon, in the last row's skin
            new = ob["static"] + "_ItemArt"
            print(f"[plugin] note: {ob['static']}'s Item icon is {icon}, as another object's (a copied row?): "
                  f"it gets {new}, so each shows its own skin in the workshop", flush=True)
            icon = new
        if icon:
            used_icons.add(icon.lower())
        L.append(f"    MakeRecipe({q(rec)}, {q(sig_of(ob))}, {q(ob['static'])}, "
                 f"{q(icon)}, "
                 f"{q(ob['model'])}, {q(swap)}, {q(' '.join(str(ob.get('description', '')).split()))});")
    L.append(f"    WriteIni({q(ini_dir + os.sep)}, {q(ini_name(cfg))});")
    for x in robco_adds(cfg.get("_data_dir", "")) if cfg.get("_data_dir") else []:
        L.append(f"    RobcoAdd({q(x)});")
    L.append(f"    DumpMenus({q(MENUS_CACHE + '.new')});")
    L.append("  end;")
    L.append("  ForgeEnd;")
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "forgelib", "plugin_lib.pas"), encoding="utf-8") as f:
        lib = f.read()
    return lib + "\nfunction Initialize: integer;\nbegin\n  Result := 0;\n" + "\n".join(L) + "\nend;\n\nend.\n"


# every workshop menu in the user's load order, written by each plugin build for the GUI's picker
MENUS_CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "menus_cache.txt")


def merge_menus(new, path, full=False):
    """add this build's menu lists to the saved ones: a quicker build (fewer plugins loaded) keeps
    the mod menus an earlier 'Load all my mods' build found; lists seen now are updated. A build
    loads only some plugins, so a list it sees (a vanilla menu) misses the entries other mods add
    to it: those are kept from before. full = a scan of the whole load order: its lists replace
    the saved ones as they are (a mod taken out of the load order goes)."""
    if not os.path.isfile(new):
        return
    def lines(fn):
        d = {}
        if os.path.isfile(fn):
            with open(fn, encoding="utf-8", errors="replace") as f:
                for ln in f:
                    h = ln.split("\t")[0].split("|")
                    if len(h) >= 5 and h[0] == "L":
                        d[f"{h[1]}|{h[2]}".lower()] = ln.rstrip("\r\n")
        return d
    old, cur = lines(path), lines(new)
    added = len(set(cur) - set(old))
    if not full:
        for k, ln in list(cur.items()):
            if k not in old:
                continue
            parts = ln.split("\t")
            have = {"|".join(e.split("|")[1:3]).lower() for e in parts[1:]}
            keep = [e for e in old[k].split("\t")[1:]
                    if "|".join(e.split("|")[1:3]).lower() not in have]
            if keep:
                cur[k] = "\t".join(parts + keep)
    old.update(cur)
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(v + "\n" for v in old.values()))
    os.remove(new)
    print(f"[plugin] menu list for the Submenu picker: {len(old)} menu lists saved"
          + (f" ({added} new)" if added else ""), flush=True)


def read_menus(path=MENUS_CACHE):
    """menus_cache.txt -> (lists, roots): lists[key] = dict(file, id, edid, name, kids=[(sig, key)]),
    roots = keys of the lists no other menu list contains. key = 'file|id'."""
    lists, names = {}, {}
    if not os.path.isfile(path):
        return {}, []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\r\n").split("\t")
            head = parts[0].split("|")
            if len(head) < 5 or head[0] != "L":
                continue
            key = f"{head[1]}|{head[2]}".lower()
            kids = []
            for e in parts[1:]:
                x = e.split("|")
                if len(x) < 5:
                    continue
                k = f"{x[1]}|{x[2]}".lower()
                names[k] = dict(sig=x[0], file=x[1], id=x[2], edid=x[3], name=x[4])
                kids.append((x[0], k))
            lists[key] = dict(sig="FLST", file=head[1], id=head[2], edid=head[3], name=head[4], kids=kids)
    for k, v in names.items():
        if k not in lists:
            lists.setdefault(k, dict(v, kids=[]))
    inside = {k for v in lists.values() for _, k in v["kids"]}
    # a real menu tree ends in categories: drop lists with no category anywhere below them
    memo = {}

    def has_cat(k, seen=()):
        if k in memo:
            return memo[k]
        v = lists.get(k)
        if v is None or k in seen:
            return False
        r = v["sig"] == "KYWD" or any(has_cat(c, seen + (k,)) for _, c in v["kids"])
        memo[k] = r
        return r
    roots = [k for k, v in lists.items() if v["sig"] == "FLST" and k not in inside and has_cat(k)]
    for v in lists.values():
        v["kids"] = [(s_, c) for s_, c in v["kids"] if has_cat(c)]
    return lists, roots


DLCS = ["DLCRobot.esm", "DLCworkshop01.esm", "DLCCoast.esm", "DLCworkshop02.esm", "DLCworkshop03.esm",
        "DLCNukaWorld.esm"]


def _xedit_saved_to(log_path, name):
    """the path FO4Edit's log says it saved `name` to ('Saving: ...'), or ''"""
    try:
        text = open(log_path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    import re
    found = [m.group(1).strip() for m in re.finditer(r"Saving:\s*(.+)", text) if name.lower() in m.group(1).lower()]
    return found[-1] if found else ""


def game_plugins_txt():
    """the game's own load order (what your mod manager or the launcher wrote)"""
    base = os.environ.get("LOCALAPPDATA", "")
    p = os.path.join(base, "Fallout4", "plugins.txt")
    return p if base and os.path.isfile(p) else ""


def masters_of(path):
    """lower-case master file names from a plugin's header (TES4 record, MAST fields)"""
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(24)
            if head[:4] != b"TES4":
                return set()
            body = f.read(struct.unpack("<I", head[4:8])[0])
    except OSError:
        return set()
    out, i = set(), 0
    while i + 6 <= len(body):
        typ, size = body[i:i + 4], struct.unpack("<H", body[i + 4:i + 6])[0]
        if typ == b"MAST":
            out.add(body[i + 6:i + 6 + size].rstrip(b"\0").decode("cp1252", "replace").lower())
        i += 6 + size
    return out


def load_list(data, name, pc, tools):
    """plugins for FO4Edit to load, in load order, the project's plugin last:
    the DLCs you have (their menus are always offered), the mod a picked submenu comes from, and,
    with 'Load all my mods' on in Settings, every plugin active in your load order"""
    have = lambda p: os.path.isfile(os.path.join(data, p))
    out = [d for d in DLCS if have(d)]
    active = []
    pt = game_plugins_txt()
    if pt:
        with open(pt, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if ln.startswith("*") and ln[1:].lower() != name.lower() and have(ln[1:]):
                    active.append(ln[1:])
    active = [a for a in active if name.lower() not in masters_of(os.path.join(data, a))]
    want = set()
    if str(tools.get("scan_mods", "")).lower() in ("true", "1", "yes"):
        want = {a.lower() for a in active}
        print(f"[plugin] loading all {len(active)} active plugins from {pt} (Settings: Load all my mods); "
              "FO4Edit takes longer", flush=True)
    place = (pc.get("place") or {}).get("file", "")
    if place and place.lower() not in {d.lower() for d in DLCS} | {"fallout4.esm"}:
        if not have(place):
            print(f"[plugin] !! the picked submenu comes from {place}, which isn't in your Data folder", flush=True)
        want.add(place.lower())
        if place.lower() not in {a.lower() for a in active}:
            active.append(place)
    seen = {d.lower() for d in out}
    for a in active:                           # in your load order; FO4Edit adds their masters itself
        if a.lower() in want and a.lower() not in seen:
            out.append(a)
            seen.add(a.lower())
    return out + [name]


def robco_adds(data):
    """menu entries RobCo Patcher adds while the game runs, from Data\\F4SE\\Plugins\\RobCo_Patcher\\
    Formlist\\*.ini (FO4RGE writes these for its tabs): ['target.esm|HEX>added.esp|HEX', ...]"""
    import glob, re
    out = []
    base = os.path.join(data, "F4SE", "Plugins", "RobCo_Patcher", "Formlist")
    def norm(ref):
        if "|" not in ref:
            return None
        f, h = ref.rsplit("|", 1)
        h = h.strip().upper().removeprefix("0X").lstrip("0") or "0"
        return f"{f.strip().lower()}|{h}"
    for ini in glob.glob(os.path.join(base, "**", "*.ini"), recursive=True):
        try:
            with open(ini, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for ln in text.splitlines():
            ln = ln.split(";")[0].strip()
            m = re.match(r"(?i)filterByFormLists\s*=\s*([^:]+):.*?formsToAdd\s*=\s*([^:]+)", ln)
            if not m:
                continue
            for t in m.group(1).split(","):
                for a in m.group(2).split(","):
                    nt, na = norm(t), norm(a)
                    if nt and na:
                        out.append(f"{nt}>{na}")
    return out + [a for a in runtime_adds(data) if a not in out]


# tabs an F4SE plugin adds to a workshop menu while the game runs, which no plugin record or RobCo
# Patcher ini shows: (plugin that holds the tab, menu list, tab keyword)
RUNTIME_TABS = [
    ("B21_Vehicles.esp", "fallout4.esm|106DA2", "C14"),     # Fusion Vehicles: Vehicles, in the main menu
]


def runtime_adds(data):
    return [f"{menu}>{esp.lower()}|{kw}" for esp, menu, kw in RUNTIME_TABS
            if os.path.isfile(os.path.join(data, esp))]


def robco_lines(data):
    return "".join(f"  RobcoAdd({q(x)});\n" for x in robco_adds(data))


def scan_menus(tools, say=print):
    """run FO4Edit over your whole load order (every active plugin, read only) and save the workshop
    menus it finds for the Submenu picker. Returns True if it worked."""
    xedit, data = tools.get("xedit", ""), tools.get("data_dir", "")
    if not os.path.isfile(xedit):
        say("FO4Edit not found: set it in Settings")
        return False
    if not os.path.isfile(os.path.join(data, "Fallout4.esm")):
        say("no Fallout4.esm in the Data folder set in Settings")
        return False
    have = lambda p: os.path.isfile(os.path.join(data, p))
    plugins = [d for d in DLCS if have(d)]
    pt = game_plugins_txt()
    if pt:
        with open(pt, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if ln.startswith("*") and have(ln[1:]) and ln[1:].lower() not in {x.lower() for x in plugins}:
                    plugins.append(ln[1:])
    else:
        say("your load order (plugins.txt) wasn't found: only the DLC menus can be listed")
    work = os.path.join(os.path.dirname(MENUS_CACHE), "_menuscan")
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "plugins.txt"), "w", encoding="utf-8") as f:
        f.write("".join("*" + p + "\n" for p in plugins))
    new = MENUS_CACHE + ".new"
    if os.path.isfile(new):
        os.remove(new)
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "forgelib", "plugin_lib.pas"), encoding="utf-8") as f:
        lib = f.read()
    script = os.path.join(work, "forge_menuscan.fo4pas")
    with open(script, "w", encoding="utf-8") as f:
        f.write(lib + "\nfunction Initialize: integer;\nbegin\n  Result := 0;\n  logSL := TStringList.Create;\n"
                "  robcoSL := TStringList.Create;\n" + robco_lines(data) +
                f"  DumpMenus({q(new)});\n  logSL.Free;\nend;\n\nend.\n")
    say(f"scanning {len(plugins)} plugins with FO4Edit (read only, nothing is changed). "
        "FO4Edit 4.1.5: press OK in Module Selection, then close FO4Edit when it says you can")
    t0 = time.time()
    xlog = os.path.join(work, "fo4edit_log.txt")
    if os.path.isfile(xlog):
        os.remove(xlog)
    subprocess.run([xedit, f"-script:{script}", "-autoload", "-autoexit",
                    f"-P:{os.path.join(work, 'plugins.txt')}", f"-R:{xlog}"])
    # a report of what was looked at, to see why a menu is missing
    import glob
    rep = [f"load order file: {pt or 'NOT FOUND (looked in %LOCALAPPDATA%\\Fallout4\\plugins.txt)'}",
           f"Data folder: {data}", f"plugins given to FO4Edit ({len(plugins)}):"] + [f"  {p}" for p in plugins]
    ibase = os.path.join(data, "F4SE", "Plugins", "RobCo_Patcher", "Formlist")
    inis = glob.glob(os.path.join(ibase, "**", "*.ini"), recursive=True)
    rep += ["", f"RobCo Patcher Formlist inis in {ibase}: {len(inis)}"] + [f"  {os.path.relpath(i, ibase)}" for i in inis]
    rep += [f"menu additions read from them: {len(robco_adds(data))}"] + [f"  {a}" for a in robco_adds(data)]
    rep += ["", "FO4EDIT SAYS:"]
    if os.path.isfile(xlog):
        with open(xlog, encoding="utf-8", errors="replace") as f:
            rep += [ln.rstrip() for ln in f if "[forge]" in ln or "rror" in ln]
    else:
        rep.append("  (no FO4Edit log)")
    report = os.path.join(work, "scan_report.txt")
    with open(report, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")
    if not os.path.isfile(new):
        say(f"the scan saved nothing (after {time.time() - t0:.0f}s): see {os.path.join(work, 'fo4edit_log.txt')}")
        return False
    merge_menus(new, MENUS_CACHE, full=True)
    say(f"scan done in {time.time() - t0:.0f}s ({len(plugins)} plugins, {len(inis)} RobCo Patcher inis). "
        f"Details: {report}")
    return True


def menus_stale():
    """True when there's no menu list yet, or your load order changed since it was made"""
    if not os.path.isfile(MENUS_CACHE):
        return True
    pt = game_plugins_txt()
    return bool(pt) and os.path.getmtime(pt) > os.path.getmtime(MENUS_CACHE)


def _hash(path):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run(cfg, pdir, tools, script_only=False):
    merge_target.said = False
    for _k, _lbl in (("file", "Plugin file"), ("merge_into", "Add to existing plugin"), ("start_from", "Plugin to update")):
        _v = str((cfg.get("plugin") or {}).get(_k, "") or "").strip()
        if _v and os.path.splitext(_v)[1].lower() not in (".esp", ".esl", ".esm"):
            print(f"[plugin] !! {_lbl} is '{_v}': a plugin's name ends in .esp, .esl or .esm "
                  f"(e.g. {os.path.basename(_v)}.esp); FO4Edit won't load it otherwise")
            return 1
    sp = submenu_problem(cfg.get("plugin") or {})
    if sp:
        print(f"[plugin] !! {sp}")
        return 1
    pc, target = merge_target(cfg, pdir)
    # never write into the game's Data folder: a mod manager's installed file changed there stays
    # behind when the mod is uninstalled (a leftover plugin that keeps loading)
    _data = tools.get("data_dir", "")
    _in_data = lambda p_: bool(_data) and os.path.normcase(os.path.abspath(p_)).startswith(
        os.path.normcase(os.path.abspath(_data)) + os.sep)
    _sf = os.path.join(pdir, pc["start_from"]) if pc.get("start_from") else ""
    for _p, _lbl in ((target, "Add to existing plugin"), (_sf, "Plugin to update")):
        if _p and _in_data(_p):
            print(f"[plugin] !! {_lbl} is {_p}, in your game's Data folder. FO4RGE would save the plugin "
                  "there, and a mod manager doesn't remove a file changed behind its back: it stays in Data "
                  "after you uninstall the mod and keeps loading. Copy the plugin into your projects folder "
                  "(e.g. projects\\plugins\\" + os.path.basename(_p) + ") and set " + _lbl + " to that copy; "
                  "install what you build through your mod manager")
            return 1
    # Plugin to update is the project's own copy of its plugin, saved back after each build: one with
    # another name is another plugin (often the project this one was copied from), which would be overwritten
    if not target and _sf and os.path.basename(_sf).lower() != pc["file"].lower():
        _fix = os.path.join(os.path.dirname(pc["start_from"]), pc["file"]).replace("\\", "/")
        print(f"[plugin] !! Plugin to update is {pc['start_from']}, but this project builds {pc['file']}. "
              f"FO4RGE saves the plugin it builds back to Plugin to update, so it would overwrite "
              f"{os.path.basename(_sf)} (likely the plugin of the project this one was copied from). "
              f"Set Plugin to update to {_fix}. A new plugin: that file needn't exist, FO4RGE starts "
              f"{pc['file']} fresh and saves it there. A plugin you renamed and already released: copy your "
              f"latest {pc['file']} (e.g. from build\\...\\Data) to it first, so it keeps its FormIDs")
        return 1
    # each object's Skin suffix must be one of the Skins; a skin nobody wears is likely a typo in a row
    _sufs = {sk.get("suffix", "") for sk in cfg.get("materials", {}).get("skins", [])}
    _bad = [(o_.get("static", "?"), o_["skin"]) for o_ in pc.get("objects", []) if o_.get("skin") and o_["skin"] not in _sufs]
    for _st, _sk in _bad:
        print(f"[plugin] !! {_st}: Skin suffix {_sk!r} isn't in the Skins table "
              f"({', '.join(repr(x) for x in sorted(_sufs) if x)}): it would show the default look", flush=True)
    if _bad:
        return 1
    _worn = {o_.get("skin", "") for o_ in pc.get("objects", [])}
    for _sk in sorted(x for x in _sufs if x and x not in _worn):
        print(f"[plugin] note: no object wears the skin {_sk!r} (check the Skin suffix of your rows); "
              "it's still a paint job for drivable ones", flush=True)
    # a tab picked in another mod (Submenu): that mod becomes a master of this plugin
    _pf = str(effective_place(pc).get("file", "") or "")
    if _pf and _pf.lower() != "fallout4.esm" and not _pf.lower().startswith(("dlc", "cc")) \
            and _pf.lower() != os.path.basename(target or pc["file"]).lower():
        print(f"[plugin] note: the menu you picked (Submenu) is in {_pf}: {_pf} becomes a master of "
              f"{os.path.basename(target or pc['file'])}. Players need {_pf} installed, or the game crashes "
              "at the main menu; say so on your mod page", flush=True)
    cfg = dict(cfg, plugin=pc, _merge_into=target)
    work = os.path.join(cfg["_build"], "_work")
    os.makedirs(work, exist_ok=True)
    out_data = os.path.join(cfg["_build"], "Data")
    result_path = os.path.join(work, "plugin_result.txt")
    ini_dir = os.path.join(out_data, "F4SE", "Plugins", "RobCo_Patcher", "Formlist")
    script = os.path.join(work, "forge_plugin.fo4pas")       # .fo4pas = FO4Edit script mode
    cfg = dict(cfg, _data_dir=tools.get("data_dir", ""))
    with open(script, "w", encoding="utf-8") as f:
        f.write(generate(cfg, pdir, result_path, ini_dir))
    print(f"[plugin] script {script}")
    if script_only:
        return 0
    old_ini = os.path.join(ini_dir, ini_name(cfg))
    if os.path.isfile(old_ini):                 # written again if the menu still needs one
        os.remove(old_ini)

    xedit, data = tools.get("xedit", ""), tools.get("data_dir", "")
    if not os.path.isfile(xedit):
        print(f"[plugin] !! FO4Edit not found: '{xedit}' (set xedit in tools.toml)")
        return 1
    if not os.path.isfile(os.path.join(data, "Fallout4.esm")):
        print(f"[plugin] !! no Fallout4.esm in data_dir '{data}'")
        return 1
    name = pc["file"]
    live = os.path.join(data, name)
    backup = live + ".forge-backup"
    source = os.path.join(pdir, pc["start_from"]) if pc.get("start_from") else ""
    if target:
        if not os.path.isfile(target):
            print(f"[plugin] !! the plugin to add to isn't there: {target}. If another of your projects "
                  "builds it, build that one first, or type just the plugin's file name in Add to existing plugin")
            return 1
        # start from a copy (the plugin itself may be the one in Data, which is moved aside below);
        # a backup of it, as it was, goes in build\_work\backups (the last 10 are kept)
        bdir = os.path.join(work, "backups")
        os.makedirs(bdir, exist_ok=True)
        bak = os.path.join(bdir, f"{name}.{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(target, bak)
        for old in sorted(f for f in os.listdir(bdir) if f.startswith(name + "."))[:-10]:
            os.remove(os.path.join(bdir, old))
        source = os.path.join(work, "merge_start", name)
        os.makedirs(os.path.dirname(source), exist_ok=True)
        shutil.copy2(target, source)
        print(f"[plugin] adding this project's objects to the existing {target}")
        print(f"[plugin]   (its other records are left alone; a backup of it is in {bak})")
    if os.path.exists(backup):
        print(f"[plugin] !! {backup} exists from an earlier run that didn't finish.")
        print("[plugin]    If Data\\" + name + " is missing, rename the backup back to it; else delete the backup.")
        return 1
    if source and not os.path.isfile(source) and os.path.isfile(live):
        os.makedirs(os.path.dirname(source), exist_ok=True)
        shutil.copy2(live, source)
        print(f"[plugin] first run: copied your current Data\\{name} to {source} (keeps its FormIDs)")
    if os.path.isfile(os.path.join(out_data, name)):
        os.remove(os.path.join(out_data, name))
    if os.path.isfile(result_path):
        os.remove(result_path)
    with open(os.path.join(work, "plugins.txt"), "w") as f:
        f.write("".join("*" + p + "\n" for p in load_list(data, name, pc, tools)))

    had_live = os.path.isfile(live)
    moved = False
    rc = 1
    try:
        if had_live:
            os.replace(live, backup)                       # rename: mod-manager hardlinks untouched
            moved = True
        if source and os.path.isfile(source):
            shutil.copy2(source, live)
        else:
            print(f"[plugin] no existing {name}: FO4Edit will create a new one")
        # -D: FO4Edit otherwise takes the game's folder from the registry, which can be another copy of the game than
        # Settings' Data folder: it then loads and saves there, and the plugin never shows up here.
        cmd = [xedit, f"-D:{os.path.normpath(data)}", f"-script:{script}", "-autoload", "-autoexit",
               f"-P:{os.path.join(work, 'plugins.txt')}", f"-R:{os.path.join(work, 'fo4edit_log.txt')}"]
        before = _hash(live)
        print("[plugin] running FO4Edit. FO4Edit 4.1.5 needs two clicks (newer builds do it alone):", flush=True)
        print("[plugin]   1. Module Selection: press OK", flush=True)
        print("[plugin]   2. when it says 'You can close this application now', close FO4Edit", flush=True)
        print("[plugin]      (it saves by itself as it closes: 'Done saving')", flush=True)
        t0 = time.time()
        proc = subprocess.run(cmd)
        print(f"[plugin] FO4Edit finished in {time.time() - t0:.0f}s, exit code {proc.returncode}")
        res = open(result_path, encoding="utf-8", errors="replace").read().splitlines() \
            if os.path.isfile(result_path) else []
        for line in res:
            if not line.startswith("FORGE-"):
                print("[plugin]", line)
        passed = bool(res) and res[-1] == "FORGE-PASS"
        if not res:
            print("[plugin] !! the script left no result: see build\\_work\\fo4edit_log.txt")
        elif passed and not os.path.isfile(live):
            print(f"[plugin] !! the script passed but there is no Data\\{name} afterwards")
            saved = _xedit_saved_to(os.path.join(work, "fo4edit_log.txt"), name)
            if saved and os.path.normcase(os.path.normpath(saved)) != os.path.normcase(os.path.normpath(live)):
                print(f"[plugin]    FO4Edit saved it to {saved} instead: that is another Data folder than")
                print(f"[plugin]    Settings' Data folder ({data}). Set Data folder to the game you play, or delete that copy")
            else:
                print("[plugin]    FO4Edit may not have saved: close it only once it says 'You can close this application now',")
                print("[plugin]    and wait for 'Done saving'. If you run FO4RGE through Mod Organizer 2, start it outside MO2:")
                print("[plugin]    MO2 sends new files to its overwrite folder, not the game's Data folder")
        elif passed and before is not None and _hash(live) == before:
            print(f"[plugin] note: {name} is unchanged. Either it was already up to date (fine),")
            print("[plugin]       or FO4Edit didn't save (it should say 'Done saving' as it closes).")
            os.makedirs(out_data, exist_ok=True)
            shutil.copy2(live, os.path.join(out_data, name))
            rc = 0
        elif passed:
            os.makedirs(out_data, exist_ok=True)
            shutil.copy2(live, os.path.join(out_data, name))
            if source:
                os.makedirs(os.path.dirname(source) or ".", exist_ok=True)
                shutil.copy2(live, source)
            rc = 0
    finally:
        if (moved or not had_live) and os.path.isfile(live):
            os.remove(live)                                # the staged copy (result was saved above)
        if moved:
            os.replace(backup, live)
    merge_menus(MENUS_CACHE + ".new", MENUS_CACHE)
    if rc == 0 and not write_boat_catalog(cfg, result_path, out_data, name):
        rc = 1
    if rc == 0 and not write_menu_hub(cfg, pdir, out_data, name, data):
        rc = 1
    if rc == 0 and target:
        shutil.copy2(os.path.join(out_data, name), target)
        print(f"[plugin] saved back to {target}")
    if rc == 0:
        print(f"[plugin] PASS {os.path.join(out_data, name)}")
    else:
        print("[plugin] FAILED; your Data folder is unchanged")
    return rc
