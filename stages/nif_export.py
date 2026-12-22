"""
forge stage "nif": export a Fallout 4 .nif with PyNifly, with every NifSkope fix built in,
then re-import the result and check it.  Runs inside Blender (forge.py starts it):
    blender --background --python stages/nif_export.py -- <project.toml>

What it sets up before export (all learned from PyNifly 30.4's own imports):
  * root empty "<root>:ROOT" with pynRoot=True        -> no extra "Scene Root" node
  * empty "BSXFlags:BSX" under it, pyn_bsxflags        -> BSXFlags (e.g. HAVOC | ARTICULATED = 130)
  * per shape material: BSLSP_Shader_Name + texture set -> the .bgsm Name field, no typos/spaces
  * NiAlphaProperty_flags/_threshold where asked        -> see-through glass
  * CAST_SHADOWS in the shader flags                    -> shadows like vanilla
  * collision object + Copy Transforms constraint on the root
  * optional height offset (game units) for meshes and collision
"""
import bpy, os, re, sys, math, tomllib
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if not args:
    sys.exit("usage: blender --background --python nif_export.py -- project.toml")
PROJECT = os.path.abspath(args[0])
PDIR = os.path.dirname(PROJECT)
DRY = "--dry-run" in args            # set up only (works without PyNifly), no export/check
with open(PROJECT, "rb") as f:
    cfg = tomllib.load(f)
nif = cfg["nif"]
ROOT = nif["root"]
BUILD = os.path.join(PDIR, "build", os.path.splitext(os.path.basename(PROJECT))[0])   # one per project
OUT = os.path.join(BUILD, "Data", "Meshes", nif["output"])
errors = []


def log(*a):
    print("[nif]", *a, flush=True)


def fail(msg):
    errors.append(msg)
    print("[nif] !!", msg, flush=True)


def clean(path):
    """backslashes, no stray spaces, no leading Data\\"""
    p = path.strip().replace("/", "\\")
    while "\\\\" in p:
        p = p.replace("\\\\", "\\")
    if p.lower().startswith("data\\"):
        p = p[5:]
    return p


have_pyn = hasattr(bpy.types.Object, "pyn_bsxflags") and hasattr(bpy.ops.export_scene, "pynifly")
if not have_pyn and not DRY:
    sys.exit("[nif] !! PyNifly is not loaded in this Blender. Enable it in Preferences > Add-ons.")

# ------------------------------------------------------------------ open the source blend
src = os.path.join(PDIR, nif["blend"])
log("opening", src)
bpy.ops.wm.open_mainfile(filepath=src)
objs = bpy.data.objects

# ------------------------------------------------------------------ root
root = objs.get(f"{ROOT}:ROOT")
if root is None:
    root = objs.new(f"{ROOT}:ROOT", None)
    bpy.context.scene.collection.objects.link(root)
root.parent = None
root.matrix_world = Matrix.Identity(4)
for o in objs:                                  # exactly one root
    if o is not root and o.get("pynRoot"):
        del o["pynRoot"]
root["pynRoot"] = True
root["pynBlockName"] = "NiNode"
root["pynNodeName"] = ROOT
root["PYN_GAME"] = "FO4"
log("root", root.name)

dz = float(nif.get("z_offset", 0.0))
SCALE = float(nif.get("scale", 1.0))         # 70 for a model made in meters (1 game unit = 1.43 cm)
_mkey = nif["output"].replace("/", "\\").lower()
# Bob: a second copy of the nif, <name>_bob.nif, that rocks gently for ever (a boat moored on the
# water). Objects that should bob use that model; the others keep the still one
BOB = bool(nif.get("bob", False))
BOB_OUTPUT = os.path.splitext(nif["output"])[0] + "_bob.nif"
OUT_BOB = os.path.join(BUILD, "Data", "Meshes", BOB_OUTPUT)
LIGHTS = [ob for ob in cfg.get("plugin", {}).get("objects", [])
          if ob.get("type") == "light" and str(ob.get("model", "")).replace("/", "\\").lower() == _mkey]
MOUNT = str(LIGHTS[0].get("mount", "floor")).lower() if LIGHTS else "floor"
if MOUNT == "ceiling":                        # hangs from the ceiling: its top goes at the object's origin
    _tops = [(o.matrix_world @ v.co).z for o in objs if o.type == "MESH" and o.visible_get()
             for v in o.data.vertices]
    if _tops:
        dz = -max(_tops) * SCALE              # replaces the height offset: the top goes to 0
        log(f"ceiling light: moved down {max(_tops) * SCALE:.1f} so it hangs from its top")
# Switches: the part that moves (an object named Switch, Toggle, Lever... or the one set on the
# object) gets its own node and the vanilla switch's animations; the back of the switch goes on the
# wall (y = 0, like the vanilla switch box), facing -Y.
SWITCHES = [ob for ob in cfg.get("plugin", {}).get("objects", [])
            if ob.get("type") == "switch" and str(ob.get("model", "")).replace("/", "\\").lower() == _mkey]
MOVING = set()
dx = dy = 0.0
if SWITCHES:
    sob = SWITCHES[0]
    want = str(sob.get("moving_part", "") or "").strip()
    if want:
        MOVING = {n.strip() for n in want.split(",") if n.strip()}
        for n in MOVING:
            if objs.get(n) is None:
                fail(f"switch: moving part '{n}' isn't in the blend")
    else:
        MOVING = {o.name for o in objs if o.type == "MESH" and
                  re.match(r"^(switch|toggle|lever|handle|button|knob|rocker)([ ._-]?\d+)?$", o.name, re.I)}
        if not MOVING:
            fail("switch: no moving part. Name the part that flips Switch (or Toggle / Lever) in "
                 "Blender, or set Moving part on the object")
    _vs = [o.matrix_world @ v.co for o in objs if o.type == "MESH" and o.visible_get()
           for v in o.data.vertices]
    if _vs:
        dx = -(min(v.x for v in _vs) + max(v.x for v in _vs)) / 2 * SCALE
        dy = -max(v.y for v in _vs) * SCALE           # back on the wall
        dz = -(min(v.z for v in _vs) + max(v.z for v in _vs)) / 2 * SCALE
        log(f"switch: moving part {', '.join(sorted(MOVING)) or '?'}; back of the switch put on the wall "
            "(y = 0, front = -Y), centred on the origin")
    for n in MOVING:
        if objs.get(n) is not None:
            objs[n]["forge_moving"] = 1
# Doors: the parts that open (all of the model, or the parts named on the object; several door
# leaves separated by ';') each get a node and Open / Close animations, as vanilla workshop doors
# (Workshop_MetalMeshDoorSm01.nif): swing on a hinge, slide sideways or lift. Each leaf's collision
# moves with it. The origin goes at the bottom centre, as vanilla doors.
DOORS = [ob for ob in cfg.get("plugin", {}).get("objects", [])
         if ob.get("type") == "door" and str(ob.get("model", "")).replace("/", "\\").lower() == _mkey]
LEAVES = []                                   # [set of blend object names] per door leaf
DOOR_ROT = Matrix.Identity(4)                 # a door modelled sideways (width along Y): turned to face front
ANIM = None                                   # a door's own animation, sampled (Opens by = animated)


def _act_range(o):
    """the frame range of the actions moving o (its own and its parents'), or None"""
    lo_, hi_ = None, None
    while o is not None:
        ad = o.animation_data
        if ad and ad.action:
            a, b = ad.action.frame_range
            lo_ = a if lo_ is None else min(lo_, a)
            hi_ = b if hi_ is None else max(hi_, b)
        o = o.parent
    return None if lo_ is None else (lo_, hi_)


def _mdiff(a, b):
    return max(abs(a[i][j] - b[i][j]) for i in range(4) for j in range(4))


def sample_animation(dob, meshes):
    """the blend's own keyframed animation of a door: Open = its first movement, Close = its second
    (or Open backwards), sampled at the game's 30 frames a second. Leaves the scene at the closed pose."""
    sc = bpy.context.scene
    rng = [r_ for r_ in (_act_range(objs[n]) for n in meshes) if r_]
    if not rng:
        fail("door: Opens by = animated, but nothing in the blend is animated (no keyframes)")
        return None
    f_lo, f_hi = int(math.floor(min(r_[0] for r_ in rng))), int(math.ceil(max(r_[1] for r_ in rng)))
    fps = sc.render.fps / (sc.render.fps_base or 1.0)
    mats = {}
    for f in range(f_lo, f_hi + 1):
        sc.frame_set(f)
        mats[f] = {n: objs[n].matrix_world.copy() for n in meshes}
    size = max(1e-6, max(abs(c) for m in mats[f_lo].values() for c in m.translation) or 1.0)
    eps = 1e-5 * max(1.0, size)
    moving = {f: any(_mdiff(mats[f][n], mats[f - 1][n]) > eps for n in meshes) for f in range(f_lo + 1, f_hi + 1)}
    segs, f = [], f_lo + 1
    while f <= f_hi:
        if moving[f]:
            a = f - 1
            while f <= f_hi and moving[f]:
                f += 1
            segs.append((a, f - 1))
        else:
            f += 1
    want = str(dob.get("anim_frames", "") or "").strip()
    if want:
        segs = []
        for part in want.split(","):
            m = re.match(r"^\s*(-?\d+)\s*-\s*(-?\d+)\s*$", part)
            if not m:
                fail(f"animation frames '{want}': write them as 0-60, 150-210")
                return None
            segs.append((int(m.group(1)), int(m.group(2))))
        for a, b in segs:
            if b <= a:
                fail(f"animation frames {a}-{b}: the end must come after the start")
                return None
    if not segs:
        fail("door: Opens by = animated, but nothing moves in the blend's animation")
        return None
    op = segs[0]
    cl = segs[1] if len(segs) > 1 else None
    if len(segs) > 2:
        log(f"door animation: {len(segs)} movements in the blend; frames {op[0]}-{op[1]} are Open, "
            f"{cl[0]}-{cl[1]} Close, the rest is left out (set Animation frames to choose)")

    def frames(a, b):
        n = max(2, int(round((b - a) / fps * 30)) + 1)
        return [a + (b - a) * k / (n - 1) for k in range(n)]

    def at(fr):
        i_, frac = int(math.floor(fr)), fr - math.floor(fr)
        sc.frame_set(i_, subframe=frac)
        return {n: objs[n].matrix_world.copy() for n in meshes}

    sc.frame_set(op[0])
    rest = {n: objs[n].matrix_world.copy() for n in meshes}
    o_s = [at(fr) for fr in frames(*op)]
    c_s = [at(fr) for fr in frames(*cl)] if cl else None
    moved = [n for n in meshes if any(_mdiff(sm[n], rest[n]) > eps for sm in o_s + (c_s or []))]
    if c_s is not None:
        worst = max(_mdiff(c_s[-1][n], rest[n]) for n in meshes)
        if worst > max(eps, 1e-3 * size):
            log("!! warning: the door doesn't end its Close where its Open starts; it will jump back "
                "when it closes (set Animation frames)")
        if any(_mdiff(c_s[0][n], o_s[-1][n]) > max(eps, 1e-3 * size) for n in meshes):
            log("!! warning: Close doesn't start where Open ends: is the first movement really the "
                "opening? (set Animation frames, e.g. the opening's frames first)")
    sc.frame_set(op[0])                         # the closed pose: everything is read from here on
    bpy.context.view_layer.update()
    log(f"door animation: Open = frames {op[0]}-{op[1]} ({(op[1] - op[0]) / fps:.2f} s), Close = "
        + (f"frames {cl[0]}-{cl[1]} ({(cl[1] - cl[0]) / fps:.2f} s)" if cl else "Open backwards")
        + f", at {fps:g} frames a second; {len(moved)} moving part(s)")
    return {"rest": rest, "open": o_s, "close": c_s, "moved": moved}


if DOORS:
    dob = DOORS[0]
    want = str(dob.get("moving_part", "") or "").strip()
    meshes = [o.name for o in objs if o.type == "MESH" and o.visible_get()]
    _motion0 = str(dob.get("door_motion", "") or "").lower()
    if _motion0 == "animated":
        ANIM = sample_animation(dob, meshes)
    elif any(_act_range(objs[n]) for n in meshes):
        bpy.context.scene.frame_set(bpy.context.scene.frame_start)
        log("door: the blend has its own animation; it's left out (Opens by = animated uses it)")
    # the blend's own animation never goes into the nif as it is: forge makes Open and Close
    for o in objs:
        if o.animation_data:
            o.animation_data_clear()
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    if want:
        for grp in want.split(";"):
            names = {n.strip() for n in grp.split(",") if n.strip()}
            for n in names:
                if objs.get(n) is None:
                    fail(f"door: part '{n}' isn't in the blend")
            if names:
                LEAVES.append(names)
    else:
        fixed = re.compile(r"frame|jamb|wall|surround|arch|lintel|threshold|sill", re.I)
        LEAVES = [{n for n in meshes if not fixed.search(n)}]
        # a frame not named Frame: the one part whose outline holds all the others (width and height)
        if len(LEAVES[0]) > 1 and _motion0 not in ("garage", "animated"):
            def _bb(n):
                vs = [objs[n].matrix_world @ v.co for v in objs[n].data.vertices]
                return [min(v[k] for v in vs) for k in range(3)], [max(v[k] for v in vs) for k in range(3)]
            bbs = {n: _bb(n) for n in LEAVES[0] if objs[n].data.vertices}
            frames = []
            for n, (lo_, hi_) in bbs.items():
                ax = [k for k in range(3) if k != (0 if hi_[0] - lo_[0] < hi_[1] - lo_[1] else 1)]   # width, height
                if all(lo_[k] <= bbs[m][0][k] + 1e-4 and hi_[k] >= bbs[m][1][k] - 1e-4 for m in bbs if m != n for k in ax) \
                        and all((hi_[ax[0]] - lo_[ax[0]]) > 1.02 * (bbs[m][1][ax[0]] - bbs[m][0][ax[0]]) for m in bbs if m != n):
                    frames.append(n)
            if len(frames) == 1:
                LEAVES = [LEAVES[0] - set(frames)]
                log(f"door: {frames[0]} goes round the other parts: it's the frame and stays put "
                    "(set Moving part to choose yourself)")
    if ANIM is not None:                        # each part that moves: its own node and keys
        named = set().union(*LEAVES) if want else set(meshes)
        LEAVES = [{n} for n in sorted((n for n in ANIM["moved"] if n in named),     # bottom first
                                      key=lambda n: min((objs[n].matrix_world @ v.co).z for v in objs[n].data.vertices))]
        still = sorted(n for n in named if n not in ANIM["moved"]) if want else []
        if still:
            log(f"door: {', '.join(still)} don't move in the animation: they stay put")
        if not LEAVES:
            fail("door: none of the moving parts moves in the blend's animation")
    # modelled sideways (wider along Y than X): turned a quarter round, so it faces the front as
    # vanilla doors (width along X); Blender's Front view looks at it
    if LEAVES and _motion0 != "animated":
        _mv0 = [objs[n].matrix_world @ v.co for n in set().union(*LEAVES) if objs.get(n) for v in objs[n].data.vertices]
        if _mv0:
            ex = max(v.x for v in _mv0) - min(v.x for v in _mv0)
            ey = max(v.y for v in _mv0) - min(v.y for v in _mv0)
            if ey > 1.5 * ex:
                DOOR_ROT = Matrix.Rotation(math.radians(-90), 4, "Z")
                log("door: it's modelled sideways (wider along Y than X): turned a quarter round to face "
                    "the front. If it opens the wrong way, use a negative Open angle or the other Hinge side")
    # two leaves in one mesh (a double door modelled as one part), split down the middle when no face
    # crosses it. Leaves = 1 keeps it whole, 2 cuts it even where faces cross
    _nlv = str(dob.get("leaves", "") or "").strip()
    if len(LEAVES) == 1 and _motion0 in ("swing", "slide", "lift", "") and _nlv != "1":
        import bmesh as _bm
        parts = [n for n in LEAVES[0] if objs.get(n) is not None and objs[n].type == "MESH" and objs[n].data.polygons]
        vv = [DOOR_ROT @ objs[n].matrix_world @ v.co for n in parts for v in objs[n].data.vertices]
        if vv:
            xc = (min(v.x for v in vv) + max(v.x for v in vv)) / 2
            w = max(v.x for v in vv) - xc
            tol = 1e-4 * max(w, 1e-6)
            crossing = 0
            for n in parts:
                m_ = DOOR_ROT @ objs[n].matrix_world
                ws = [(m_ @ v.co).x for v in objs[n].data.vertices]
                crossing += sum(1 for p_ in objs[n].data.polygons
                                if min(ws[i] for i in p_.vertices) < xc - tol and max(ws[i] for i in p_.vertices) > xc + tol)
            sides = [sum(1 for v in vv if v.x < xc), sum(1 for v in vv if v.x > xc)]
            if (_nlv == "2" or crossing == 0) and min(sides) > 0:
                halves = [set(), set()]
                shp_new = []
                for n in parts:
                    o = objs[n]
                    m_ = DOOR_ROT @ o.matrix_world
                    for k, tag in ((0, "L"), (1, "R")):
                        o2 = o.copy()
                        o2.data = o.data.copy()
                        o2.name = f"{n}_{tag}"
                        for c in o.users_collection:
                            c.objects.link(o2)
                        bm = _bm.new()
                        bm.from_mesh(o2.data)
                        gone = [f_ for f_ in bm.faces
                                if ((m_ @ f_.calc_center_median()).x < xc) != (k == 0)]
                        _bm.ops.delete(bm, geom=gone, context="FACES")
                        bm.to_mesh(o2.data)
                        bm.free()
                        if o2.data.polygons:
                            halves[k].add(o2.name)
                            shp_new.append((n, o2.name))
                        else:
                            objs.remove(o2)
                    objs.remove(o)
                # the Meshes table names the original part: each half gets its row
                rows = []
                for sh in nif.get("shapes", []):
                    hs = [nn for on, nn in shp_new if on == sh.get("object")]
                    rows += [dict(sh, object=nn) for nn in hs] if hs else [sh]
                nif["shapes"] = rows
                LEAVES = [h for h in halves if h]
                log(f"door: {', '.join(sorted(parts))} holds two leaves (nothing crosses its middle): split in "
                    "two, each opening on its own" + (" (Leaves = 2)" if _nlv == "2" and crossing else "")
                    + "; set Leaves = 1 to keep it one door")
    for i, names in enumerate(LEAVES, 1):
        for n in names:
            if objs.get(n) is not None:
                objs[n]["forge_moving"] = i
    _vs = [DOOR_ROT @ o.matrix_world @ v.co for o in objs if o.type == "MESH" and o.visible_get() for v in o.data.vertices]
    # its height: as vanilla unless set (Door height, in metres; 0 = use Scale as it is). Vanilla
    # workshop doors are 168 units (2.4 m) tall, the garage door's opening 240 (3.43 m)
    _garage = _motion0 == "garage"
    _mv = set().union(*LEAVES) if LEAVES else set()
    _vm = [DOOR_ROT @ o.matrix_world @ v.co for o in objs if o.name in _mv for v in o.data.vertices]
    if _motion0 in ("garage", "animated") and _vm:
        _vs = _vm                               # the door itself: its frame and track left out
        if _motion0 == "animated":              # wider than tall: a garage door
            _garage = (max(v.x for v in _vm) - min(v.x for v in _vm)) > (max(v.z for v in _vm) - min(v.z for v in _vm))
    try:
        _dh = dob.get("door_height", "")
        _dh = float(_dh) if str(_dh).strip() != "" else (240 / 70 if _garage else 168 / 70)
    except (TypeError, ValueError):
        fail(f"door height '{dob.get('door_height')}' isn't a number (metres)")
        _dh = 0
    if _vs and _dh > 0:
        _h0 = max(v.z for v in _vs) - min(v.z for v in _vs)
        if _h0 > 0:
            SCALE = _dh * 70 / _h0
            log(f"door: scaled to {_dh:.2f} m tall"
                + (" (its moving parts)" if _motion0 in ("garage", "animated") else "") + f" (scale {SCALE:.4g}"
                + ("" if dob.get("door_height") else ", as vanilla " + ("garage doors" if _garage else "doors"))
                + "; set Door height to change, 0 to use Scale instead)")
    if _vs:
        dx = -(min(v.x for v in _vs) + max(v.x for v in _vs)) / 2 * SCALE
        dy = -(min(v.y for v in _vs) + max(v.y for v in _vs)) / 2 * SCALE
        dz = -min(v.z for v in _vs) * SCALE
    meshes = [o.name for o in objs if o.type == "MESH" and o.visible_get()]       # after any split
    fr = sorted(set(meshes) - set().union(*LEAVES)) if LEAVES else meshes
    log(f"door: {len(LEAVES)} leaf/leaves: " + "; ".join(", ".join(sorted(l)) for l in LEAVES)
        + (f"; fixed frame: {', '.join(fr)}" if fr else "; no fixed frame")
        + ". Origin at the bottom centre, as vanilla doors")
# Boats (Fusion Vehicles, github.com/Bryant-21/b21_vehicles): the bow along +Y, the origin under
# the keel at the middle, BSX 706, the collision a hull-shaped body on the ANIMSTATIC layer (up to the
# gunwale), four empty BoatWheel nodes at the hull's corners and one seat marker for the driver. The
# plugin stage then makes the furniture record and the vehicle's catalog file from _work/forge_boat.json.
# Ground vehicles (type vehicle) go the same way, with real wheels: the parts named Wheel, Tire, Tyre or
# Rim (objects or materials) are cut into one wheel each, in a node at its hub (WheelFL, WheelFR...);
# the chassis collision is the body above the axles; headlamp and tail-lamp parts go in the nodes
# Fusion Vehicles lights.
BOATS = [ob for ob in cfg.get("plugin", {}).get("objects", [])
         if ob.get("type") in ("boat", "vehicle", "helicopter", "plane")
         and str(ob.get("model", "")).replace("/", "\\").lower() == _mkey]
CAR = bool(BOATS) and BOATS[0].get("type") == "vehicle"
# Helicopters (Fusion Vehicles' rotor flight, as its Ka-26 and vertibirds): the boat's way (nose +Y, origin
# under the middle, BSX 706, one convex hull of the body), with the rotors each in a node at its hub that
# Fusion Vehicles spins, four empty wheel nodes where it stands (skids or wheels), the driver on the part
# named Seat and the flight stick, if there's one, in a node it tilts
# Planes (Fusion Vehicles' fixed-wing flight, as its jet and StingRay) go the helicopter's way (seat under the
# canopy, glass, guns, missiles, one convex hull of the body), with landing gear that folds away (parts named
# Gear or Landing hide once it's up; Door, Off or Closed ones show only then), real wheels under the gear and
# jet flames at the exhaust
PLANE = bool(BOATS) and BOATS[0].get("type") == "plane"
HELI = bool(BOATS) and BOATS[0].get("type") in ("helicopter", "plane")
VK = "vehicle" if CAR else "plane" if PLANE else "helicopter" if HELI else "boat"
HELI_ROTORS = {}                              # object name -> "main" or "tail"
HELI_GROUPS = {}                              # "main"/"tail" -> world-space centre of its parts
HELI_SEATS = []                               # [verts (nif space), faces' (centre, normal)] per part named Seat
HELI_GUN = set()                              # the gun's parts (object names)
HELI_HULL = []                                # a helicopter's collision hull points, in the nif's frame
HELI_MISSILE_PODS = {}                        # missile pods / rocket pods: part name -> its vertices, in the blend
HELI_GUN_SIDE = {}                            # twin fixed guns (pods on either side): part name -> "R" or "L"
PLANE_GEAR = []                               # a plane's landing gear (down) vertices, in the nif's frame
_GEAR_RE = re.compile(r"gear|landing|undercarriage", re.I)
_GEARDOOR_RE = re.compile(r"door|off|closed|bay|(^|[^a-z])up([^a-z]|$)", re.I)
_NOZZLE_EMPTY_RE = re.compile(r"^(nozzle|exhaust|afterburner|flame)s?([ ._-]?[a-z0-9]+)?$", re.I)
def _glass_why(sh, bgsm, tex, src_mat):
    """why this shape is see-through glass, or None: its material set blends or has an Alpha under 1,
    the textures step found its texture partly see-through, or the blend's material has a flat Alpha"""
    name = os.path.splitext(bgsm.split("\\")[-1])[0].lower()
    for st in cfg.get("materials", {}).get("set", []):
        if str(st.get("name", "")).lower() == name:
            b = st.get("bgsm", {}) or {}
            if str(b.get("alpha_blend", "none")).lower() not in ("none", "false", ""):
                return "its material blends"
            try:
                if float(b.get("alpha", 1)) < 1:
                    return "its material's Alpha is under 1"
            except (TypeError, ValueError):
                pass
    try:
        import json
        with open(os.path.join(PDIR, cfg.get("textures", {}).get("source", ""), "forge_alpha.json")) as f:
            kinds = json.load(f)
        soft = kinds.get((tex or "").split("\\")[-1]) == "soft" or kinds.get(name) == "soft"
    except (OSError, ValueError):
        soft = False
    nt = src_mat.node_tree if src_mat is not None else None
    pb = next((nd for nd in (nt.nodes if nt else []) if nd.type == "BSDF_PRINCIPLED"), None)
    if soft and pb is not None and pb.inputs["Alpha"].is_linked and \
            (getattr(src_mat, "surface_render_method", "") == "BLENDED" or getattr(src_mat, "blend_method", "") == "BLEND"):
        # only when the model itself blends it: a game texture often keeps other data in its alpha
        return "its texture is partly see-through and the model blends it"
    if pb is not None and not pb.inputs["Alpha"].is_linked and pb.inputs["Alpha"].default_value < 0.95:
        return f"the blend's material is see-through ({max(0.27, pb.inputs['Alpha'].default_value):.0%} opaque in game)"
    return None
# Bay doors = missiles: the weapons bay opens with the missiles (Fusion Vehicles' bay_doors and a "bay" weapon), not with the gear
BAY_WITH_MISSILES = str((BOATS[0] if BOATS else {}).get("bay_doors", "") or "").strip().lower() == "missiles"


GLASS_SHAPES = set()                           # shapes exported as effect-shader glass (.bgem)
GLASS_MATS = {}                                # their .bgsm material -> the .bgem the nif names
HELI_GLASS = []                               # the canopy's glass vertices (nif space)
_ROTOR_RE = re.compile(r"rotor|prop|blade", re.I)
_GUN_RE = re.compile(r"(^|[^a-z])(gun|cannon|turret|barrel|minigun|gatling)", re.I)
_NOTGUN_RE = re.compile(r"optic|sight|gunner|seat|sensor|camera", re.I)
_MISSILE_RE = re.compile(r"missile|rocket|hellfire|(^|[^a-z])pods?([^a-z]|$)", re.I)
_MISSILE_EMPTY_RE = re.compile(r"^(missile|rocket)s?([ ._-]?[a-z0-9]+)?$", re.I)
# a gun with no part of its own (in the body, as a jet's cannon): an empty named Gun at its muzzle, fixed forward
_GUN_EMPTY_RE = re.compile(r"^(gun|cannon)s?([ ._-]?(muzzle|port))?([ ._-]?[a-z0-9]+)?$", re.I)
# a plane's open weapon bay (its doors hanging down): left out of where the collision starts
_BAY_RE = re.compile(r"(^|[^a-z])(weapon[ ._-]?)?bay", re.I)
if HELI and not PLANE:
    _rot = [o for o in objs if o.type == "MESH" and o.visible_get() and _ROTOR_RE.search(o.name)]
    for o in _rot:
        ws = [o.matrix_world @ v.co for v in o.data.vertices]
        if not ws:
            continue
        e = [max(w[i] for w in ws) - min(w[i] for w in ws) for i in range(3)]
        # a main rotor is a flat disc lying down (thinnest up and down), a tail rotor one standing up
        HELI_ROTORS[o.name] = "main" if e[2] <= min(e[0], e[1]) else "tail"
    for role in ("main", "tail"):
        # the hub: the middle of the blades' surface (area-weighted), which sits on the shaft for any number
        # of blades; a bounding box's middle is off it for three or five
        tot, acc = 0.0, Vector((0.0, 0.0, 0.0))
        for o in _rot:
            if HELI_ROTORS.get(o.name) == role:
                mw = o.matrix_world
                for pg in o.data.polygons:
                    a = pg.area
                    tot += a
                    acc += a * (mw @ pg.center)
        if tot > 0:
            HELI_GROUPS[role] = acc / tot
    if "main" not in HELI_GROUPS:
        log(f"{VK}: !! no main rotor found: name its part (or parts) Rotor, Prop or Blade in Blender, "
            "so it spins; it's taken to be the flat one lying down, a tail rotor the one standing up")
    else:
        log(f"{VK}: main rotor " + ", ".join(sorted(n for n, r_ in HELI_ROTORS.items() if r_ == "main"))
            + ("; tail rotor " + ", ".join(sorted(n for n, r_ in HELI_ROTORS.items() if r_ == "tail"))
               if "tail" in HELI_GROUPS else "; no tail rotor"))
BOAT_ROT = Matrix.Identity(4)
BOAT_ZCUT = None                              # world z of the hull's top: the collision stops there
CAR_ZCUT = None                               # world z of the lowest axle: a vehicle's collision starts there
WHEELS = []                                   # dict(pid, lo, hi, pieces) per wheel, in blend world space
WHEEL_PIECES = set()
LENS_PIDS = {301: "B21Veh_Lens", 302: "B21Veh_BrakeLens"}
if CAR:
    _vp = next((os.path.join(os.path.dirname(os.path.abspath(a)), "vehicle_prep.py") for a in sys.argv
                if a.lower().endswith("nif_export.py")), "vehicle_prep.py")
    exec(compile(open(_vp, encoding="utf-8").read(), _vp, "exec"))
elif BOATS:
    bob = BOATS[0]
    _meshes = [o for o in objs if o.type == "MESH" and o.visible_get()]
    _bv = [o.matrix_world @ v.co for o in _meshes for v in o.data.vertices]
    if not _bv:
        fail(f"{VK}: nothing to make a boat of")
    else:
        _cx = (min(v.x for v in _bv) + max(v.x for v in _bv)) / 2
        _cy = (min(v.y for v in _bv) + max(v.y for v in _bv)) / 2
        _ex = max(v.x for v in _bv) - min(v.x for v in _bv)
        _ey = max(v.y for v in _bv) - min(v.y for v in _bv)
        bow = str(bob.get("bow", "") or "").strip().upper()
        if bow and bow not in ("+Y", "-Y", "+X", "-X"):
            fail(f"{VK}: Bow '{bow}': use +Y, -Y, +X or -X")
            bow = ""
        if not bow and PLANE:
            # a plane's nose is where its cockpit is (canopy, cockpit, HUD, windscreen, nose parts or glass)
            _ck = [o for o in _meshes if re.search(r"canopy|cockpit|hud|windscreen|windshield|nose", o.name, re.I)
                   or any(m and re.search(r"glass|canopy", m.name, re.I) for m in o.data.materials)]
            _ck = [o for o in _ck if not _GEAR_RE.search(o.name)]
            _cv = [o.matrix_world @ v.co for o in _ck for v in o.data.vertices]
            if _cv:
                ax = 1 if _ey >= _ex else 0
                cc = sum(v[ax] for v in _cv) / len(_cv)
                bow = ("+" if cc > (_cx, _cy)[ax] else "-") + "XY"[ax]
                log(f"plane: the nose points {bow} in your blend (towards the cockpit: "
                    f"{', '.join(sorted(o.name for o in _ck))[:120]}); set Front if that's wrong")
        if PLANE:
            # the collision is the body above the landing gear: the wheels carry it on the ground
            # (open weapon bay doors hang below the belly too: parts named Bay or WeaponBay stay out of it)
            _nb_ = [o.matrix_world @ v.co for o in _meshes if not _GEAR_RE.search(o.name)
                    and not _BAY_RE.search(o.name) for v in o.data.vertices]
            if _nb_ and len(_nb_) < len(_bv):
                CAR_ZCUT = min(v.z for v in _nb_)
        if not bow and HELI:
            _tail = [o for o in _meshes if re.search(r"tail", o.name, re.I) or HELI_ROTORS.get(o.name) == "tail"]
            _tv = [o.matrix_world @ v.co for o in _tail for v in o.data.vertices]
            if _tv:
                ax = 1 if _ey >= _ex else 0
                tc = sum(v[ax] for v in _tv) / len(_tv)
                bow = ("-" if tc > (_cx, _cy)[ax] else "+") + "XY"[ax]
                log(f"{VK}: the nose points {bow} in your blend (away from the tail: "
                    f"{', '.join(sorted(o.name for o in _tail))[:120]}); set Front if that's wrong")
        if not bow and str(nif.get("source", "")).lower().endswith(".nif"):
            bow = "+Y"
            log("boat: from a game mesh (.nif), so the bow points +Y, as in every game mesh; set Front if not")
        if not bow:
            ax = 1 if _ey >= _ex else 0
            motor = [o for o in _meshes if re.search(r"outboard|motor|engine|propel", o.name, re.I)
                     or any(m and re.search(r"outboard|motor|engine|propel", m.name, re.I) for m in o.data.materials)]
            mv = [o.matrix_world @ v.co for o in motor for v in o.data.vertices]
            if mv:
                mc = sum(v[ax] for v in mv) / len(mv)
                stern = 1 if mc > (_cx, _cy)[ax] else -1
                bow = ("-" if stern > 0 else "+") + "XY"[ax]
                log(f"{VK}: the bow points {bow} in your blend (away from {', '.join(sorted(o.name for o in motor))}); "
                    "set Bow if that's wrong")
            else:
                bow = "-" + "XY"[ax]
                log(f"{VK}: no part named Outboard, Motor or Engine, so the bow is taken to point {bow} (towards "
                    "you in Blender's Front view, along its longest side); set Bow if it's the other way")
        BOAT_ROT = Matrix.Rotation(math.radians({"+Y": 0, "-Y": 180, "+X": 90, "-X": -90}[bow]), 4, "Z")
        _rv = [BOAT_ROT @ v for v in _bv]
        if HELI:
            # the gun: parts named Gun, Cannon, Turret or Barrel, in groups of parts that touch; the group
            # nearest the nose is the one that aims and fires (wing pods and racks stay as they are)
            _gc = []
            for o in _meshes:
                if _GUN_RE.search(o.name) and not _NOTGUN_RE.search(o.name) and o.name not in HELI_ROTORS:
                    ws = [BOAT_ROT @ (o.matrix_world @ v.co) for v in o.data.vertices]
                    if ws:
                        _gc.append([o.name, [min(w[i] for w in ws) for i in range(3)], [max(w[i] for w in ws) for i in range(3)]])
            _pad = 0.02 * max(_ey, _ex)
            groups = []
            for g in _gc:
                hit_ = [G for G in groups if any(all(g[1][i] - _pad <= h[2][i] and h[1][i] - _pad <= g[2][i] for i in range(3))
                                                for h in G)]
                for G in hit_:
                    groups.remove(G)
                groups.append(sum(hit_, []) + [g])
            def _gx(G):
                return (min(h[1][0] for h in G) + max(h[2][0] for h in G)) / 2
            def _gy(G):
                return (min(h[1][1] for h in G), max(h[2][1] for h in G))
            twin = None
            # a gun on the middle (a nose turret) is the gun; side pods then stay as they are
            _mid = any(abs(_gx(G)) < 0.08 * max(_ex, 1e-6) for G in groups)
            if len(groups) >= 2 and not _mid:
                # two guns mirrored either side, off the middle (pods on a plank or stub wings): both fire, fixed
                # forward, as the real ones; a lone gun under the nose is a turret and aims
                for i_, A in enumerate(groups):
                    for B in groups[i_ + 1:]:
                        ya, yb = _gy(A), _gy(B)
                        span = max(_ex, 1e-6)
                        if _gx(A) * _gx(B) < 0 and abs(abs(_gx(A)) - abs(_gx(B))) < 0.1 * span \
                                and min(abs(_gx(A)), abs(_gx(B))) > 0.08 * span \
                                and min(ya[1], yb[1]) - max(ya[0], yb[0]) > 0.5 * min(ya[1] - ya[0], yb[1] - yb[0]):
                            twin = (A, B)
                            break
                    if twin:
                        break
            if twin:
                for G in twin:
                    sd = "R" if _gx(G) > 0 else "L"
                    for h in G:
                        HELI_GUN.add(h[0])
                        HELI_GUN_SIDE[h[0]] = sd
                log(f"{VK}: two guns, one each side ({', '.join(sorted(HELI_GUN))[:120]}): both fire, in turn, "
                    "fixed facing forward, as guns on pods or stub wings are")
            for o in _meshes:                   # missile pods: parts named Missile, Rocket, Hellfire or Pod
                if _MISSILE_RE.search(o.name) and o.name not in HELI_ROTORS and o.name not in HELI_GUN \
                        and not _NOTGUN_RE.search(o.name) and not _BAY_RE.search(o.name):
                    # (dummy missiles shown in a plane's open weapon bay are scenery, not pods)
                    HELI_MISSILE_PODS[o.name] = [o.matrix_world @ v.co for v in o.data.vertices]
            if groups and not twin:
                best = max(groups, key=lambda G: max(h[2][1] for h in G))
                HELI_GUN.update(h[0] for h in best)
                log(f"{VK}: the gun is {', '.join(sorted(HELI_GUN))[:120]} (the gun parts nearest the nose)"
                    + (f"; left as they are: {', '.join(sorted(h[0] for G in groups if G is not best for h in G))[:120]}"
                       if len(groups) > 1 else ""))
        if HELI:                                 # centred on its body, not its rotor disc
            _nb = [BOAT_ROT @ (o.matrix_world @ v.co) for o in _meshes if o.name not in HELI_ROTORS
                   for v in o.data.vertices]
            _rv = _nb or _rv
        dx = -(min(v.x for v in _rv) + max(v.x for v in _rv)) / 2 * SCALE
        dy = -(min(v.y for v in _rv) + max(v.y for v in _rv)) / 2 * SCALE
        dz = -min(v.z for v in _rv) * SCALE
        # the hull's top: set, else the top of the widest slice (the gunwale, or a RIB's tubes)
        _z0, _z1 = min(v.z for v in _bv), max(v.z for v in _bv)
        try:
            _ht = float(bob.get("hull_top", "")) if str(bob.get("hull_top", "") or "").strip() else None
        except ValueError:
            fail(f"{VK}: Hull top '{bob.get('hull_top')}' isn't a number (metres)")
            _ht = None
        if HELI:
            pass                                  # the whole body collides (not the rotors)
        elif _ht:
            BOAT_ZCUT = _z0 + _ht * 70 / SCALE
            log(f"{VK}: the hull's collision goes up to {_ht:.2f} m above the keel (Hull top)")
        elif _z1 > _z0:
            nb = 24
            wid = [0.0] * nb
            lo_ = [None] * nb
            hi_ = [None] * nb
            for v in _rv:
                b = min(nb - 1, int((v.z - _z0) / (_z1 - _z0) * nb))
                lo_[b] = v.x if lo_[b] is None else min(lo_[b], v.x)
                hi_[b] = v.x if hi_[b] is None else max(hi_[b], v.x)
            wid = [(hi_[b] - lo_[b]) if lo_[b] is not None else 0.0 for b in range(nb)]
            top = max(b for b in range(nb) if wid[b] >= 0.95 * max(wid))
            BOAT_ZCUT = _z0 + (top + 1) * (_z1 - _z0) / nb
            log(f"{VK}: the hull's collision goes up to {(BOAT_ZCUT - _z0) * SCALE / 70:.2f} m above the keel, "
                "the top of its widest part; what's above (consoles, seats, masts) is left out of it. Set "
                "Hull top to change")
shift = Matrix.Translation((dx, dy, dz)) @ Matrix.Scale(SCALE, 4) @ DOOR_ROT @ BOAT_ROT
if SCALE != 1.0:
    log(f"scale x{SCALE:g}")


def evaluated_mesh(o):
    """a new mesh of o as you see it: modifiers applied, not shared with any other object"""
    dg = bpy.context.evaluated_depsgraph_get()
    return bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)


def bake_transform(o):
    """put the object's full world transform (parents included) + scale/offset into its vertices;
    the object ends up unparented at the origin. (Parented models, e.g. from Maya/FBX with a
    rotated, scaled parent, used to end up rotated and 100x too big.)"""
    mw = o.matrix_world.copy()
    me = evaluated_mesh(o)
    o.modifiers.clear()
    o.parent = None
    o.data = me
    o.matrix_world = Matrix.Identity(4)
    me.transform(shift @ mw)
    me.update()


# ------------------------------------------------------------------ auto collision
# collision = "auto": one mesh made from copies of all the shapes (before they're moved), optionally
# simplified with collision_decimate (0.1-1.0). Your blend isn't changed: forge never saves it.
COL_NAME = nif.get("collision", "")
if COL_NAME == "auto":
    import bmesh
    COL_NAME = f"{ROOT}_Collision"
    if objs.get(COL_NAME):
        objs.remove(objs[COL_NAME])
    bm = bmesh.new()
    used = []
    for sh in nif["shapes"]:                    # each object once, even when split by material
        if sh.get("collision", True) and sh["object"] not in used and sh["object"] not in WHEEL_PIECES \
                and sh["object"] not in HELI_ROTORS:
            used.append(sh["object"])
    LEAF_COLS = {}
    if LEAVES:                                  # door leaves: a collision each, moving with them
        for i, names in enumerate(LEAVES, 1):
            lb = bmesh.new()
            for name in [u for u in used if u in names]:
                me = evaluated_mesh(objs[name])
                me.transform(objs[name].matrix_world)
                lb.from_mesh(me)
                bpy.data.meshes.remove(me)
            lme = bpy.data.meshes.new(f"{ROOT}_Door{i:02d}_Collision")
            lb.to_mesh(lme)
            lb.free()
            if lme.vertices:
                lo_ = objs.new(lme.name, lme)
                bpy.context.scene.collection.objects.link(lo_)
                LEAF_COLS[i] = lo_
        used = [u for u in used if not any(u in l for l in LEAVES)]
    for name in used:
        o = objs.get(name)
        if o is None or o.type != "MESH":
            continue
        me = evaluated_mesh(o)
        me.transform(o.matrix_world)
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    cme = bpy.data.meshes.new(COL_NAME)
    bm.to_mesh(cme)
    bm.free()
    cme.materials.clear()
    if LEAVES and not cme.vertices:            # a door with no fixed frame: only the leaves collide
        COL_NAME = ""
        log("auto collision: the door leaves only (no fixed frame)")
    col_obj = objs.new(COL_NAME or f"{ROOT}_unused", cme)
    bpy.context.scene.collection.objects.link(col_obj)
    ratio = float(nif.get("collision_decimate", 1.0))
    if 0 < ratio < 1:
        mod = col_obj.modifiers.new("decimate", "DECIMATE")
        mod.ratio = ratio
        dg = bpy.context.evaluated_depsgraph_get()
        simple = bpy.data.meshes.new_from_object(col_obj.evaluated_get(dg))
        col_obj.modifiers.clear()
        col_obj.data = simple
    if COL_NAME and BOATS:
        pass                                  # hulled below, with any collision a boat has
    elif COL_NAME:
        log(f"auto collision {COL_NAME}: {len(col_obj.data.vertices)} verts, {len(col_obj.data.polygons)} faces")
    else:
        objs.remove(col_obj)
else:
    LEAF_COLS = {}

# ------------------------------------------------------------------ shapes
FLAGS1 = "SPECULAR | CAST_SHADOWS | OWN_EMIT | ZBUFFER_TEST"
FLAGS2 = "ZBUFFER_WRITE"
wanted = {}
same = {}            # shape -> what it shares with others it can be merged with
import bmesh


def split_part(o, slot, name):
    """a copy of o holding only the faces that use material slot `slot`"""
    clash = objs.get(name)
    if clash is not None:
        clash.name = name + "_orig"                    # free the name for the export
    p = o.copy()
    p.data = o.data.copy()
    p.name = name
    bpy.context.scene.collection.objects.link(p)
    bm = bmesh.new()
    bm.from_mesh(p.data)
    drop = [f for f in bm.faces if f.material_index != slot]
    bmesh.ops.delete(bm, geom=drop, context="FACES")
    bm.to_mesh(p.data)
    bm.free()
    return p


def color_image(mat):
    """the image-texture node feeding the material's colour (or its first image node)"""
    if mat is None or mat.node_tree is None:
        return None
    nodes = mat.node_tree.nodes
    for n in nodes:
        if n.type == "BSDF_PRINCIPLED" and n.inputs["Base Color"].is_linked:
            todo, seen = [n.inputs["Base Color"].links[0].from_node], set()
            while todo:
                u = todo.pop(0)
                if u.name in seen:
                    continue
                seen.add(u.name)
                if u.type == "TEX_IMAGE":
                    return u
                todo += [l.from_node for i in u.inputs if i.is_linked for l in i.links]
    for n in nodes:
        if n.type == "TEX_IMAGE":
            return n
    return None


def fix_uvs(o, mat):
    """keep only the UV map the material's texture uses, with any Mapping-node tiling baked in"""
    from mathutils import Euler, Vector
    uvs = o.data.uv_layers
    img = color_image(mat)
    if not len(uvs):
        uvs.new(name="UVMap")              # PyNifly can't export a mesh without one
        if img is not None:
            log(f"WARNING {o.name}: no UV map, its texture will be smeared in game (unwrap it in Blender)")
        else:
            log(f"{o.name}: no UV map; added an empty one (flat colour, no texture needed)")
        return
    want, mapping = None, None
    if img is not None:
        if img.projection != "FLAT":
            log(f"WARNING {o.name}: texture uses {img.projection.lower()} projection, which needs UVs "
                "to work in game (unwrap it in Blender)")
        node, sock = None, None
        if img.inputs["Vector"].is_linked:
            l = img.inputs["Vector"].links[0]
            node, sock = l.from_node, l.from_socket
        if node is not None and node.type == "MAPPING":
            mapping = node
            if node.inputs["Vector"].is_linked:
                l = node.inputs["Vector"].links[0]
                node, sock = l.from_node, l.from_socket
            else:
                node = None
        if node is not None:
            if node.type == "UVMAP":
                want = node.uv_map or None
            elif node.type == "ATTRIBUTE":
                want = node.attribute_name or None
            elif node.type == "TEX_COORD" and sock.name != "UV":
                log(f"WARNING {o.name}: texture uses '{sock.name}' coordinates, not UVs; it won't "
                    "look the same in game (unwrap it in Blender)")
    names = [u.name for u in uvs]
    if want not in names:
        want = next((u.name for u in uvs if u.active_render), names[0])
    if len(names) > 1:
        for n in names:
            if n != want:
                uvs.remove(uvs[n])
    layer = uvs[want]
    uvs.active = layer
    layer.active_render = True
    msg = f"uv: map '{want}'" + (f" (of {len(names)})" if len(names) > 1 else "")
    if mapping is not None and not any(i.is_linked for i in mapping.inputs[1:]):
        loc = mapping.inputs["Location"].default_value if "Location" in mapping.inputs else (0, 0, 0)
        rot = mapping.inputs["Rotation"].default_value if "Rotation" in mapping.inputs else (0, 0, 0)
        scl = mapping.inputs["Scale"].default_value
        M = Matrix.LocRotScale(Vector(loc), Euler(rot), Vector(scl))
        if mapping.vector_type == "TEXTURE":
            M = M.inverted()
        if M != Matrix.Identity(4) and mapping.vector_type in ("POINT", "TEXTURE"):
            for d in layer.data:
                v = M @ Vector((d.uv[0], d.uv[1], 0.0))
                d.uv = (v[0], v[1])
            parts = []
            if tuple(round(x, 4) for x in scl[:2]) != (1.0, 1.0):
                parts.append(f"tiling {tuple(round(x, 3) for x in scl[:2])}")
            if any(abs(x) > 1e-4 for x in loc[:2]):
                parts.append(f"offset {tuple(round(x, 3) for x in loc[:2])}")
            if abs(rot[2]) > 1e-4:
                parts.append(f"rotation {math.degrees(rot[2]):.0f} deg")
            msg += ", " + (", ".join(parts) or "mapping") + " baked in"
    # The game keeps UVs at half precision: far from 0 they snap to coarse steps (at 64-128 the step
    # is 1/16 of the texture), which shows as stripes. Textures repeat, so moving each face by whole
    # tiles back near 0 looks the same and keeps full detail.
    n = len(layer.data)
    flat = [0.0] * (2 * n)
    layer.data.foreach_get("uv", flat)
    if n and max(abs(x) for x in flat) > 8.0:          # below 8 the error is under ~2 texels
        K = 4                                          # move in 4-tile steps: few seams, small values
        moved = 0
        for poly in o.data.polygons:
            idx = list(poly.loop_indices)
            du = K * math.floor(sum(flat[2 * i] for i in idx) / len(idx) / K)
            dv = K * math.floor(sum(flat[2 * i + 1] for i in idx) / len(idx) / K)
            if du or dv:
                moved += 1
                for i in idx:
                    flat[2 * i] -= du
                    flat[2 * i + 1] -= dv
        layer.data.foreach_set("uv", flat)
        verts = len({(o.data.loops[i].vertex_index, round(flat[2 * i], 4), round(flat[2 * i + 1], 4))
                     for i in range(n)})
        msg += f", {moved} faces moved by whole tiles toward 0 (game precision), ~{verts} verts"
        if verts > 65000:
            log(f"WARNING {o.name}: about {verts} vertices; a game shape holds at most 65535")
    us, vs = flat[0::2], flat[1::2]
    # UV health: a texture stretched into stripes usually means faces with no UV area
    if n:
        msg += f", range u {min(us):.2f}..{max(us):.2f} v {min(vs):.2f}..{max(vs):.2f}"
    zero = 0
    for poly in o.data.polygons:
        idx = list(poly.loop_indices)
        a = 0.0
        for k in range(1, len(idx) - 1):
            i0, i1, i2 = idx[0], idx[k], idx[k + 1]
            a += abs((us[i1] - us[i0]) * (vs[i2] - vs[i0]) - (us[i2] - us[i0]) * (vs[i1] - vs[i0]))
        if a < 1e-10:
            zero += 1
    log(f"{o.name}: {msg}")
    if img is not None and o.data.polygons and zero / len(o.data.polygons) > 0.05:
        log(f"WARNING {o.name}: {zero} of {len(o.data.polygons)} faces have no UV area (their texture "
            "will show as stripes). Unwrap them in Blender: UV Editing tab, select all, U > Smart UV Project")


def _glow_settings():
    """the glow colour: the project's light colour (as the materials stage uses), else white"""
    rgb = (1.0, 1.0, 1.0)
    for ob in cfg.get("plugin", {}).get("objects", []):
        if ob.get("type") == "light" and ob.get("light_colour"):
            try:
                _here = next((os.path.dirname(os.path.abspath(a)) for a in sys.argv
                              if a.lower().endswith("nif_export.py")), "")
                if _here and _here not in sys.path:
                    sys.path.insert(0, _here)
                from plugin import light_colour
                c = light_colour(ob.get("name", ""), ob["light_colour"])
                if c[0] >= 0:
                    rgb = tuple(round(x / 255, 3) for x in c)
            except Exception as e:
                log(f"note: glow colour: {e}")
            break
    return rgb, 3.0


# Powered lights: like vanilla workshop lights, a glowing part is shown only while the light is
# on. The part keeps its normal look, and a glowing copy sits just over it in a node (GlowOn) that
# the light's On / Off / UnpoweredOn / UnpoweredOff animations show and hide.
POWER_GLOW = any(bool(ob.get("powered", True)) for ob in LIGHTS)
SHAPES, GLOW_DUPS = [], []
for sh in nif["shapes"]:
    src = objs.get(sh["object"])
    if POWER_GLOW and sh.get("glow") and src is not None and src.type == "MESH":
        d = src.copy()
        d.data = src.data.copy()
        d.name = src.name + "_GlowOn"
        for c in src.users_collection:
            c.objects.link(d)
        SHAPES.append(dict(sh, glow=False))
        SHAPES.append(dict(sh, object=d.name, collision=False))
        GLOW_DUPS.append(d.name)
    else:
        SHAPES.append(sh)

# Boats: a steering wheel and propellers that Fusion Vehicles turns while you drive. Meshes named
# like a steering wheel (Wheel, Steering, Helm) or a propeller (Prop, Propeller, Screw) each go in
# a node at their pivot: the object's origin if you set one, else the middle of the part.
BOAT_PARTS = {}                                 # forge_moving id -> dict(kind, pivot, name)
_STEER_RE = re.compile(r"(steer|helm|(^|[^a-z])wheel)", re.I)
_PROP_RE = re.compile(r"(prop|screw)", re.I)
# a boat's lamp lens (glows while the headlights are on): name the glass, not the housing around it
_LAMP_RE = re.compile(r"head[ ._-]?(light|lamp)|search[ ._-]?light|spot[ ._-]?light", re.I)
_NOTLAMP_RE = re.compile(r"housing|body|mount|bracket|frame|case|hood", re.I)


def _boat_part(o, src_name=None):
    """remember a boat's steering wheel or propeller before its transform is baked (src_name: the blend's
    object it comes from, when it's a material slot's copy)"""
    if not BOATS or o.name.lower().startswith("boatwheel") or o.get("forge_moving"):
        return
    if HELI:
        sn = src_name or o.name
        if PLANE and _BAY_RE.search(sn):
            # a weapons bay: its doors (modelled open) swing shut as the gear folds up, in nodes BayDoorL/R at
            # their hinges; what's inside it (dummy missiles) goes with the gear-down parts, hidden once it's up
            ws_ = [shift @ (o.matrix_world @ v.co) for v in o.data.vertices]
            if ws_ and re.search(r"door", sn, re.I):
                pid = 411 if sum(w.x for w in ws_) < 0 else 412
                o["forge_moving"] = pid
                bp_ = BOAT_PARTS.setdefault(pid, dict(kind="baydoor", src=[], pts=[], pivot=(0.0, 0.0, 0.0)))
                bp_["src"].append(sn)
                bp_["pts"].extend(ws_)
            elif ws_ and not BAY_WITH_MISSILES:     # with doors that open on the missiles it's seen in flight too
                o["forge_moving"] = 401
                BOAT_PARTS.setdefault(401, dict(kind="gear", doors=False, src=[], pivot=(0.0, 0.0, 0.0)))["src"].append(sn)
            return
        if PLANE and _GEAR_RE.search(sn):
            # the landing gear: down parts in GearDown (hidden once it's up), doors in GearDoors (shown only then)
            doors = bool(_GEARDOOR_RE.search(sn))
            o["forge_moving"] = 402 if doors else 401
            BOAT_PARTS.setdefault(402 if doors else 401, dict(kind="gear", doors=doors, src=[], pivot=(0.0, 0.0, 0.0)))["src"].append(sn)
            if not doors:
                PLANE_GEAR.extend(shift @ (o.matrix_world @ v.co) for v in o.data.vertices)
            return
        role = HELI_ROTORS.get(sn)
        if role and role in HELI_GROUPS:         # every part of a rotor in one node, at its hub
            pid = 201 if role == "main" else 202
            o["forge_moving"] = pid
            BOAT_PARTS.setdefault(pid, dict(kind="rotor", role=role, pivot=tuple(shift @ HELI_GROUPS[role]),
                                            src=[], how="the middle of its parts"))["src"].append(sn)
            return
        if re.search(r"(^|[^a-z])seat", sn, re.I) and not re.search(r"belt|harness|strap", sn, re.I):
            me = evaluated_mesh(o)
            me.transform(shift @ o.matrix_world)
            hs = next((h_ for h_ in HELI_SEATS if h_["name"] == sn), None)
            if hs is None:
                hs = dict(name=sn, verts=[], faces=[])
                HELI_SEATS.append(hs)
            hs["verts"] += [v.co.copy() for v in me.vertices]
            hs["faces"] += [(pg.center.copy(), pg.normal.copy()) for pg in me.polygons]
            bpy.data.meshes.remove(me)
        st_ = BOAT_PARTS.get(203)
        if re.search(r"stick|cyclic|joystick", sn, re.I) and (st_ is None or st_["src"] == sn):
            ws = [shift @ (o.matrix_world @ v.co) for v in o.data.vertices]
            if ws:
                o["forge_moving"] = 203
                if st_ is None:                     # the whole object's extent, all its material slots
                    full = [shift @ (objs[sn].matrix_world @ v.co) for v in objs[sn].data.vertices] if objs.get(sn) else ws
                    c = [(min(w[i] for w in full) + max(w[i] for w in full)) / 2 for i in range(3)]
                    BOAT_PARTS[203] = dict(kind="stick", pivot=(c[0], c[1], min(w.z for w in full)), src=sn,
                                           top=max(w.z for w in full), how="the bottom of the stick")
                return
        # a gun: parts named Gun, Cannon or Turret aim with the camera (node GunAim), Barrel parts in it spin
        # while it fires (node GunSpin)
        if sn in HELI_GUN:
            ws = [shift @ (o.matrix_world @ v.co) for v in o.data.vertices]
            if ws:
                barrel = bool(re.search(r"barrel|gatling", sn, re.I))
                if sn in HELI_GUN_SIDE:                # twin fixed guns: only the barrels move
                    if not barrel:
                        return
                    pid = 206 if HELI_GUN_SIDE[sn] == "R" else 207
                    o["forge_moving"] = pid
                    bp = BOAT_PARTS.setdefault(pid, dict(kind="barrel", side=HELI_GUN_SIDE[sn], src=[], lo=None, hi=None))
                    if sn not in bp["src"]:
                        bp["src"].append(sn)
                    lo_ = [min(w[i] for w in ws) for i in range(3)]
                    hi_ = [max(w[i] for w in ws) for i in range(3)]
                    bp["lo"] = lo_ if bp["lo"] is None else [min(a_, b_) for a_, b_ in zip(bp["lo"], lo_)]
                    bp["hi"] = hi_ if bp["hi"] is None else [max(a_, b_) for a_, b_ in zip(bp["hi"], hi_)]
                    bp["pivot"] = tuple((a_ + b_) / 2 for a_, b_ in zip(bp["lo"], bp["hi"]))
                    return
                pid = 204 if barrel else 205
                o["forge_moving"] = pid
                bp = BOAT_PARTS.setdefault(pid, dict(kind="barrel" if barrel else "gun", src=[], lo=None, hi=None))
                if sn not in bp["src"]:
                    bp["src"].append(sn)
                lo_ = [min(w[i] for w in ws) for i in range(3)]
                hi_ = [max(w[i] for w in ws) for i in range(3)]
                bp["lo"] = lo_ if bp["lo"] is None else [min(a_, b_) for a_, b_ in zip(bp["lo"], lo_)]
                bp["hi"] = hi_ if bp["hi"] is None else [max(a_, b_) for a_, b_ in zip(bp["hi"], hi_)]
                bp["pivot"] = tuple((a_ + b_) / 2 for a_, b_ in zip(bp["lo"], bp["hi"]))
                return
        if _LAMP_RE.search(sn) and not _NOTLAMP_RE.search(sn):
            o["forge_moving"] = 301
        return
    if CAR:
        kind = "steer" if re.search(r"steer|helm", o.name, re.I) else None
    elif _LAMP_RE.search(o.name) and not _NOTLAMP_RE.search(o.name):
        o["forge_moving"] = 301                  # into B21Veh_Lens, which Fusion Vehicles lights
        return
    else:
        kind = "steer" if _STEER_RE.search(o.name) else "prop" if _PROP_RE.search(o.name) else None
    if not kind:
        return
    if kind == "steer" and any(p["kind"] == "steer" for p in BOAT_PARTS.values()):
        log(f"{VK}: {o.name} looks like a second steering wheel; only the first one turns")
        return
    mw = o.matrix_world
    if mw.translation.length > 1e-4:
        piv = shift @ mw.translation
        how = "its origin"
    else:
        ws = [shift @ (mw @ v.co) for v in o.data.vertices]
        piv = Vector(tuple((min(w[i] for w in ws) + max(w[i] for w in ws)) / 2 for i in range(3)))
        how = "its middle (set its origin at the hub to choose)"
    pid = 101 + len(BOAT_PARTS)
    o["forge_moving"] = pid
    BOAT_PARTS[pid] = dict(kind=kind, pivot=tuple(piv), src=o.name, how=how)


# ------------------------------------------------------------------ face budget
# Models made for renders or other games can hold half a million faces: too many for a settlement object
# (slow export, a heavy scene in game). Above the budget the big parts are thinned (Blender's Decimate,
# which keeps the UVs) until the whole fits; small parts (bolts, gauges, lettering) are left as they are.
_fb_raw = str(nif.get("face_budget", "") or "").strip()
try:
    FACE_BUDGET = int(float(_fb_raw)) if _fb_raw else None
except ValueError:
    fail(f"Face budget '{_fb_raw}' isn't a number (0 = keep every face)")
    FACE_BUDGET = 0
_fcount = {}
for sh in SHAPES:
    o = objs.get(sh["object"])
    if o is not None and o.type == "MESH" and o.name not in _fcount:
        _fcount[o.name] = sum(max(1, len(pg.vertices) - 2) for pg in o.data.polygons)
_ftotal = sum(_fcount.values())
if FACE_BUDGET is None:
    FACE_BUDGET = 200000 if _ftotal > 300000 else 0
    if FACE_BUDGET:
        log(f"face budget: the model has {_ftotal:,} triangles, too many for the game: thinned to about "
            f"{FACE_BUDGET:,} (set Face budget in the Model section to choose; 0 keeps them all)")
DECIMATE = {}                                    # object name -> ratio
if FACE_BUDGET and _ftotal > FACE_BUDGET:
    _small = 2000                                # parts this size or smaller are kept whole
    lo_r, hi_r = 0.0, 1.0
    for _ in range(40):                          # the ratio for the big parts that makes the whole fit
        mid = (lo_r + hi_r) / 2
        tot = sum(f if f <= _small else max(_small, f * mid) for f in _fcount.values())
        lo_r, hi_r = (mid, hi_r) if tot < FACE_BUDGET else (lo_r, mid)
    for n, f in _fcount.items():
        if f > _small:
            DECIMATE[n] = max(_small / f, lo_r)
    if _fb_raw:
        log(f"face budget {FACE_BUDGET:,}: the model's {_ftotal:,} triangles thinned (parts over {_small:,} "
            f"triangles kept at {lo_r:.0%})")
elif FACE_BUDGET == 0 and _ftotal > 300000:
    log(f"!! warning: {_ftotal:,} triangles: heavy for the game (Face budget is 0, so all are kept)")


def _decimate(o):
    ratio = DECIMATE.get(o.name)
    if not ratio or ratio >= 0.999:
        return
    n0 = _fcount[o.name]
    m_ = o.modifiers.new("forge_budget", "DECIMATE")
    m_.ratio = ratio
    m_.use_collapse_triangulate = True
    me = evaluated_mesh(o)
    o.modifiers.clear()                          # all applied in me (theirs and the budget's)
    old = o.data
    o.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    if n0 > 20000:
        log(f"{o.name}: {n0:,} -> {len(me.polygons):,} faces (face budget)")


for sh in SHAPES:
    if sh.get("glow"):                          # its own glowing copy of the material (materials stage)
        _mp = sh["material"]
        sh = dict(sh, material=(_mp[:-5] if _mp.lower().endswith(".bgsm") else _mp) + "_glow.bgsm")
    o = objs.get(sh["object"])
    if o is None or o.type != "MESH":
        fail(f"shape object '{sh['object']}' not found in the blend")
        continue
    if "material_slot" in sh:
        slot = int(sh["material_slot"])
        o = split_part(o, slot, sh.get("name") or f"{sh['object']}_{slot}")
        if not o.data.polygons:
            fail(f"{sh['object']} has no faces using material slot {slot}")
            continue
        log(f"split {sh['object']} slot {slot} -> {o.name}: {len(o.data.polygons)} faces")
    src_slot = int(sh.get("material_slot", 0))
    src_mat = o.material_slots[src_slot].material if src_slot < len(o.material_slots) else None
    _decimate(o)
    _boat_part(o, sh["object"])
    bake_transform(o)
    if HELI and sh["object"] not in HELI_ROTORS and src_mat is not None:
        # a canopy's glass (a see-through material, no image): tells where the cockpit's seats are
        _pb = next((nd for nd in (src_mat.node_tree.nodes if src_mat.node_tree else []) if nd.type == "BSDF_PRINCIPLED"), None)
        if _pb is not None and not _pb.inputs["Alpha"].is_linked and _pb.inputs["Alpha"].default_value < 0.95:
            HELI_GLASS += [tuple(v.co) for v in o.data.vertices]
    fix_uvs(o, src_mat)
    # Triangulate here, the way Blender's viewport does: PyNifly's own triangulation gets faces
    # with many corners (n-gons, common in CAD/spline models) wrong, and they come out as spiky fans.
    bm = bmesh.new()
    bm.from_mesh(o.data)
    big = sum(1 for f in bm.faces if len(f.verts) > 4)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3],
                          quad_method="BEAUTY", ngon_method="BEAUTY")
    bm.to_mesh(o.data)
    bm.free()
    if big:
        log(f"{o.name}: {big} faces with more than 4 corners triangulated (Blender's way)")
    # Vertex colours (Maya files often carry some) multiply the texture in game, though Blender's
    # viewport doesn't show them: drop them unless the shape asks to keep them.
    cols = o.data.color_attributes
    if len(cols) and not sh.get("vertex_colors", bool(sh.get("game_material"))):
        c = cols.active_color or cols[0]
        try:
            vals = [0.0] * (4 * len(c.data))
            c.data.foreach_get("color", vals)
            avg = sum(vals[i] + vals[i + 1] + vals[i + 2] for i in range(0, len(vals), 4)) / max(1, len(vals) // 4) / 3
            how = f" (average brightness {avg:.0%}, would have darkened it)" if avg < 0.95 else " (white, harmless)"
        except Exception:
            how = ""
        log(f"{o.name}: removed {len(cols)} vertex colour layer(s){how}")
        for a in list(cols):
            cols.remove(a)
    o.parent = root
    o.matrix_parent_inverse = Matrix.Identity(4)
    # One clean material per shape. A material from your own scene (image-texture nodes, several
    # slots) would make PyNifly write its texture paths into the nif, or split the shape.
    # Your blend isn't changed (forge never saves it); the export just gets exactly the paths
    # in the project file.
    m = bpy.data.materials.new(os.path.splitext(clean(sh["material"]).split("\\")[-1])[0])
    if len(o.data.materials) > 1 and "material_slot" not in sh:
        log(f"note: {o.name} had {len(o.data.materials)} materials; exported with one ({m.name})")
    o.data.materials.clear()
    o.data.materials.append(m)
    for poly in o.data.polygons:
        poly.material_index = 0
    bgsm = clean(sh["material"])
    if bgsm and not bgsm.lower().startswith("materials\\"):
        bgsm = "Materials\\" + bgsm
    m["BS_Shader_Block_Name"] = "BSLightingShaderProperty"
    m["BSLSP_Shader_Name"] = bgsm
    if sh.get("game_material") and src_mat is not None:
        # a game mesh's own material: keep its texture paths and see-through settings as they were
        for k in src_mat.keys():
            if k.startswith(("BSShaderTextureSet_", "NiAlphaProperty_")):
                m[k] = src_mat[k]
    tex = clean(sh.get("textures", ""))
    if tex:
        if not tex.lower().startswith("textures\\"):
            tex = "textures\\" + tex
        m["BSShaderTextureSet_Diffuse"] = tex + "_d.dds"
        m["BSShaderTextureSet_Normal"] = tex + "_n.dds"
        m["BSShaderTextureSet_Specular"] = tex + "_s.dds"
    glass = None if "alpha_flags" in sh or sh.get("game_material") else _glass_why(sh, bgsm, tex, src_mat)
    if "alpha_flags" in sh:
        m["NiAlphaProperty_flags"] = int(sh["alpha_flags"])
        m["NiAlphaProperty_threshold"] = int(sh.get("alpha_threshold", 128))
    elif glass:
        # see-through glass, as the vanilla vertibird's canopy: an effect shader (BSEffectShaderProperty)
        # with a .bgem material and a blended alpha property (4333). The game won't blend a lit
        # (.bgsm) material: such glass draws as nothing at all
        m["BS_Shader_Block_Name"] = "BSEffectShaderProperty"
        GLASS_MATS[bgsm.lower()] = os.path.splitext(bgsm)[0] + ".bgem"
        bgsm = os.path.splitext(bgsm)[0] + ".bgem"
        m["BSLSP_Shader_Name"] = bgsm
        m["NiAlphaProperty_flags"] = 4333
        m["NiAlphaProperty_threshold"] = 128
        sh["alpha_flags"] = 4333; sh["alpha_threshold"] = 128
        GLASS_SHAPES.add(o.name)
        log(f"{o.name}: glass ({glass}): an effect shader with {bgsm.split(chr(92))[-1]}, as the vanilla vertibird's canopy")
    elif "NiAlphaProperty_flags" in m and not sh.get("game_material"):
        del m["NiAlphaProperty_flags"]
    if have_pyn:
        m.pyn_shader.Shader_Flags_1 = FLAGS1 if sh.get("cast_shadows", True) else \
            FLAGS1.replace("CAST_SHADOWS | ", "")
        # glass: both sides drawn (a canopy's faces often point inward: one-sided, it vanishes from
        # outside) and no depth write, as the material file says
        m.pyn_shader.Shader_Flags_2 = "DOUBLE_SIDED" if glass else FLAGS2
    if sh.get("glow"):
        # the glow has to be in the nif as well: glow map flag + texture, emissive colour/strength
        rgb, mult = _glow_settings()
        try:
            mult = float(sh.get("glow_strength") or 20.0)
        except (TypeError, ValueError):
            mult = 20.0
        if have_pyn:
            m.pyn_shader.Shader_Flags_1 = m.pyn_shader.Shader_Flags_1.replace("SPECULAR | ", "") \
                .replace("CAST_SHADOWS | ", "")
        if have_pyn:
            m.pyn_shader.Shader_Flags_2 = FLAGS2 + " | GLOW_MAP"
        if tex and sh.get("glow_keep"):
            m["BSShaderTextureSet_Glow"] = tex + "_d.dds"           # glows in its own colours
            m["BSShaderTextureSet_Diffuse"] = tex + "_d.dds"
            rgb = (1.0, 1.0, 1.0)
        elif tex:
            m["BSShaderTextureSet_Glow"] = tex + "_g.dds"
            m["BSShaderTextureSet_Diffuse"] = tex + "_glow_d.dds"   # plain light colour (materials stage)
        bsdf = next((nd for nd in m.node_tree.nodes if nd.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None:
            bsdf.inputs["Emission Color"].default_value = (*rgb, 1.0)
            bsdf.inputs["Emission Strength"].default_value = mult
        log(f"{o.name}: glows, colour {tuple(round(c, 2) for c in rgb)} x{mult}"
            + ("" if sh.get("glow_strength") else " (Glow strength is empty in the Meshes table: default 20)"))
        if sh.get("blink") and bsdf is not None:
            # blinking: the glow's strength is animated; PyNifly writes it as a looping
            # BSLightingShaderPropertyFloatController (Emissive Multiple) on the part's shader
            try:
                period = max(0.2, float(sh.get("blink_period") or 1.0))
            except (TypeError, ValueError):
                period = 1.0
            _sc = bpy.context.scene
            _fps = _sc.render.fps / (_sc.render.fps_base or 1.0)
            pattern = (sh.get("blink_pattern") or "double").lower()
            # (time as a share of the period, on?)
            steps = {"flash": [(0, 1), (0.5, 0)],
                     "double": [(0, 1), (0.1, 0), (0.2, 1), (0.3, 0)],
                     "strobe": [(0, 1), (0.08, 0)]}.get(pattern, [(0, 1), (0.5, 0)])
            bsdf.name = "Lighting"                      # PyNifly maps this node's Emission Strength
            inp = bsdf.inputs["Emission Strength"]
            # PyNifly writes linear keys, so each switch is a pair of keys a hair apart: on and off snap
            keys, prev = [], steps[-1][1]
            for t, on in steps:
                if t > 0:
                    keys.append((t * period * _fps - 0.05, prev))
                keys.append((t * period * _fps, on))
                prev = on
            keys += [(period * _fps - 0.05, prev), (period * _fps, steps[0][1])]
            for fr, on in keys:
                inp.default_value = mult if on else 0.0
                inp.keyframe_insert("default_value", frame=1 + fr)
            ad = m.node_tree.animation_data
            if ad and ad.action:
                ad.action.use_cyclic = True             # loops for ever (PyNifly: cycle type LOOP)
                for lay in ad.action.layers:
                    for strip in lay.strips:
                        for bag in strip.channelbags:
                            for fc in bag.fcurves:
                                # PyNifly reads the socket by name, Blender writes its index
                                fc.data_path = 'nodes["Lighting"].inputs["Emission Strength"].default_value'
                                for kp in fc.keyframe_points:
                                    kp.interpolation = "CONSTANT"
            inp.default_value = mult
            log(f"{o.name}: blinks ({pattern}, every {period:g} s)")
    if sh.get("game_material") and src_mat is not None:
        # a game mesh's own material, exactly as it was: its shader (lit or effect), flags (a decal's),
        # see-through and texture paths. FO4RGE's own settings above would turn a decal into a plain
        # surface that hides in the one under it
        o.data.materials.clear()
        o.data.materials.append(src_mat)
        bpy.data.materials.remove(m)
        bgsm = str(src_mat.get("BSLSP_Shader_Name", "") or "")
        tex = "game:" + src_mat.name                 # merged only with shapes of this very material
    wanted[o.name] = (bgsm, sh.get("alpha_flags"))
    same[o.name] = (bgsm.lower(), sh.get("alpha_flags"), sh.get("alpha_threshold", 128), tex.lower(),
                    bool(sh.get("cast_shadows", True)), int(o.get("forge_moving", 0)))
    log(f"shape {o.name:14s} -> {bgsm}" + (f"  alpha {sh['alpha_flags']}" if "alpha_flags" in sh else ""))

# ------------------------------------------------------------------ merge and split
# The game draws every shape separately, so many small parts using the same material are merged
# into one shape ([nif] merge = false turns this off). A shape holds at most 65535 vertices:
# bigger ones are cut into pieces that fit.
VBUDGET = 60000


def vert_keys(me):
    """the vertices the game will get: one per (position, UV, shading normal) - hard edges and
    flat shading give a vertex a separate copy for every face direction"""
    n = len(me.loops)
    vi = [0] * n
    me.loops.foreach_get("vertex_index", vi)
    uv = [0.0] * (2 * n)
    if me.uv_layers:
        me.uv_layers[0].data.foreach_get("uv", uv)
    nr = [0.0] * (3 * n)
    try:
        me.corner_normals.foreach_get("vector", nr)        # Blender 4.1+
    except AttributeError:
        me.calc_normals_split()
        me.loops.foreach_get("normal", nr)
    return [(vi[i], round(uv[2 * i], 4), round(uv[2 * i + 1], 4),
             round(nr[3 * i], 3), round(nr[3 * i + 1], 3), round(nr[3 * i + 2], 3)) for i in range(n)]


def count_verts(o):
    return len(set(vert_keys(o.data)))


def keep_faces(o, keep, name):
    """a copy of o with only the faces whose index is in `keep`"""
    p = o.copy()
    p.data = o.data.copy()
    p.name = name
    bpy.context.scene.collection.objects.link(p)
    bm = bmesh.new()
    bm.from_mesh(p.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keep], context="FACES")
    bm.to_mesh(p.data)
    bm.free()
    return p


def unify_uv_name(o):
    if o.data.uv_layers:
        o.data.uv_layers[0].name = "UVMap"     # join matches UV maps by name


if nif.get("merge", True) and len(wanted) > 1:
    groups = {}
    for n in wanted:
        groups.setdefault(same[n], []).append(n)
    before = len(wanted)
    for key, names in groups.items():
        if len(names) < 2:
            continue
        # fill batches up to the vertex budget, then join each batch into its first object
        batches, cur, cur_v = [], [], 0
        for n in names:
            v = count_verts(objs[n])
            if cur and cur_v + v > VBUDGET:
                batches.append(cur)
                cur, cur_v = [], 0
            cur.append(n)
            cur_v += v
        batches.append(cur)
        for bi, batch in enumerate(batches):
            if len(batch) < 2:
                continue
            obs = [objs[n] for n in batch]
            for ob in obs:
                unify_uv_name(ob)
                if ob.name not in bpy.context.view_layer.objects:
                    bpy.context.scene.collection.objects.link(ob)
            target = obs[0]
            info = wanted[target.name]
            with bpy.context.temp_override(active_object=target, object=target,
                                           selected_objects=obs, selected_editable_objects=obs):
                bpy.ops.object.join()
            mats = list(target.data.materials)
            for poly in target.data.polygons:
                poly.material_index = 0
            while len(target.data.materials) > 1:
                target.data.materials.pop(index=len(target.data.materials) - 1)
            base = os.path.splitext(key[0].split("\\")[-1])[0] or str(key[3]).split(":")[-1].split("\\")[-1] or "shape"
            target.name = f"{base}_{bi + 1}" if len(batches) > 1 else base
            for n in batch:
                wanted.pop(n, None)
                same.pop(n, None)
            wanted[target.name] = info
            same[target.name] = key
    log(f"merged shapes that share a material: {before} -> {len(wanted)} "
        "(set merge = false under [nif] to keep them apart)")

for n in list(wanted):
    o = objs[n]
    keys = vert_keys(o.data)
    if len(set(keys)) <= 65000:
        continue
    chunk_of, chunk, seen = [], 0, set()
    for poly in o.data.polygons:
        k = {keys[i] for i in poly.loop_indices}
        if seen and len(seen) + len(k - seen) > VBUDGET:
            chunk += 1
            seen = set()
        seen.update(k)
        chunk_of.append(chunk)
    log(f"{n}: about {len(set(keys))} vertices, more than a game shape holds: cut into {chunk + 1} pieces")
    info, key = wanted.pop(n), same.pop(n)
    for c in range(chunk + 1):
        keep = {i for i, ci in enumerate(chunk_of) if ci == c}
        piece = keep_faces(o, keep, f"{n}_part{c + 1}")
        piece.parent = root
        piece.matrix_parent_inverse = Matrix.Identity(4)
        wanted[piece.name] = info
        same[piece.name] = key
    objs.remove(o)

# ------------------------------------------------------------------ BSXFlags
bsx = objs.get("BSXFlags:BSX")
if bsx is None:
    bsx = objs.new("BSXFlags:BSX", None)
    bpy.context.scene.collection.objects.link(bsx)
bsx.parent = root
bsx.matrix_world = Matrix.Identity(4)
if BOATS:                             # 706, as every Fusion Vehicles model
    nif["bsx"] = "HAVOC | DYNAMIC | ARTICULATED | EXTERNAL_EMIT"
    if not COL_NAME:
        fail(f"{VK}: a {VK} needs a collision (set Collision to auto in the Model section)")
if have_pyn:
    bsx.pyn_bsxflags.value = nif.get("bsx", "HAVOC | ARTICULATED")
    bsx.pyn_bsxflags.name = "BSX"     # PyNifly names the block from this; blank crashes its DLL
log("BSXFlags", nif.get("bsx", "HAVOC | ARTICULATED"))

# ------------------------------------------------------------------ collision
col = None
if COL_NAME:
    col = objs.get(COL_NAME)
    if col is None:
        fail(f"collision object '{COL_NAME}' not found")
    else:
        if BOATS:
            # a boat's body is one convex hull of the hull up to its top, as Fusion Vehicles asks (a mesh
            # collision can't move), whether the collision is auto or an object of your blend
            import bmesh

            def _hull(cos):
                hb = bmesh.new()
                for co in cos:
                    hb.verts.new(co)
                res = bmesh.ops.convex_hull(hb, input=list(hb.verts))
                gone = list(dict.fromkeys(g for g in res["geom_interior"] + res["geom_unused"]
                                          if isinstance(g, bmesh.types.BMVert)))
                if gone:
                    bmesh.ops.delete(hb, geom=gone, context="VERTS")
                return hb
            _me = evaluated_mesh(col)
            cos = [col.matrix_world @ v.co for v in _me.vertices]
            bpy.data.meshes.remove(_me)
            n_all = len(cos)
            if len(cos) > 40000:                  # the hull of a fair sample is the same shape, much sooner
                cos = cos[::len(cos) // 40000 + 1] + [max(cos, key=lambda c: c[i] * sg) for i in range(3)
                                                       for sg in (1, -1)]
            _pin = {}                            # missile pods out to the side: the hull stops inboard of them too
            for pts_ in HELI_MISSILE_PODS.values():
                xs_ = [(shift @ v).x for v in pts_]
                if xs_ and min(xs_) > 0:
                    _pin["R"] = min(_pin.get("R", 1e9), min(xs_))
                elif xs_ and max(xs_) < 0:
                    _pin["L"] = max(_pin.get("L", -1e9), max(xs_))
            if HELI and (HELI_GUN_SIDE or ("R" in _pin and "L" in _pin)):
                # twin side guns: the body's hull stops inboard of them, so their rounds don't start inside it
                # and hit the helicopter (the pods, plank ends and anything else out there are left out of it)
                _in = {}
                for gn, sd in HELI_GUN_SIDE.items():
                    if objs.get(gn) is None:
                        continue
                    for v in objs[gn].data.vertices:            # the shapes are in the nif's frame by now
                        x_ = (objs[gn].matrix_world @ v.co).x
                        _in[sd] = min(_in.get(sd, 1e9), x_) if sd == "R" else max(_in.get(sd, -1e9), x_)
                for sd_, x_ in _pin.items():
                    _in[sd_] = min(_in.get(sd_, 1e9), x_) if sd_ == "R" else max(_in.get(sd_, -1e9), x_)
                if "R" in _in and "L" in _in:
                    n0 = len(cos)
                    m_ = 0.05 * (_in["R"] - _in["L"])
                    cos = [c for c in cos if _in["L"] + m_ < (shift @ c).x < _in["R"] - m_] or cos
                    log(f"{VK}: collision stops inboard of the side {'guns' if HELI_GUN_SIDE else 'missile pods'} ({n0 - len(cos)} of {n0} points left out), "
                        "so what they fire starts outside it")
            if BOAT_ZCUT is not None:
                cos = [c for c in cos if c.z <= BOAT_ZCUT + 1e-6] or cos
            if CAR_ZCUT is not None:      # the body above the axles: the tyres carry it, nothing low scrapes
                cos = [c for c in cos if c.z >= CAR_ZCUT - 1e-6] or cos
            if HELI:
                HELI_HULL = [shift @ c for c in cos]
            hb = _hull(cos)
            want = 120                                 # Havok takes at most 255 points in a hull
            while len(hb.verts) > 250 or (len(hb.verts) > want and want == 120):
                pts_ = [v.co.copy() for v in hb.verts]
                step = len(pts_) / want
                pts_ = [pts_[int(i * step)] for i in range(want)]
                hb.free()
                hb = _hull(pts_)
                want = max(16, int(want * 0.8))
            hme = bpy.data.meshes.new(col.name + "_hull")
            hb.to_mesh(hme)
            hb.free()
            col.modifiers.clear()
            col.parent = None
            for ch in list(col.children):             # other shapes of an imported collision: not exported
                if ch.get("pynCollisionShapeType"):
                    del ch["pynCollisionShapeType"]
            col.data = hme
            col.matrix_world = Matrix.Identity(4)
            log(f"{VK}: collision {col.name}: one convex hull of the " + ("body above the axles (the wheels "
                "and anything lower left out, as Fusion Vehicles asks)" if CAR else
                "body above the landing gear (the gear left out)" if PLANE else
                "body (the rotors left out)" if HELI else "hull")
                + f", {len(hme.vertices)} points (from {n_all})")
        bake_transform(col)
        col.parent = None
        col["pynRigidBody"] = "bhkPhysicsSystem"
        col["pynCollisionBlockname"] = "bhkNPCollisionObject"
        col["pynCollisionShapeType"] = nif.get("collision_shape", "compressed_mesh")
        col["pynCollisionBodyID"] = 0
        if col.rigid_body is None:
            if bpy.context.scene.rigidbody_world is None:
                bpy.ops.rigidbody.world_add()
            with bpy.context.temp_override(object=col, active_object=col, selected_objects=[col]):
                bpy.ops.rigidbody.object_add(type="PASSIVE")
        col.rigid_body.collision_shape = "MESH"
        if BOATS:
            # as Fusion Vehicles' own models: a keyframed body with a motion on the ANIMSTATIC layer (2);
            # the vehicle plugin sets its mass from the catalog
            col["pynCollisionShapeType"] = "polytope"
            col.rigid_body.type = "ACTIVE"
            col.rigid_body.kinematic = True
            col.rigid_body.mass = 1000.0
            try:
                col.pyn_fo4phys.filter_hex = "2"
            except AttributeError:
                fail("this PyNifly can't set a collision's layer (update PyNifly)")
            log(f"{VK}: collision on the ANIMSTATIC layer, a moving (keyframed) body")
        for c in list(root.constraints):
            root.constraints.remove(c)
        c = root.constraints.new("COPY_TRANSFORMS")
        c.name = "bhkCollisionConstraint"
        c.target = col
        log("collision", col.name, f"{len(col.data.vertices)} verts")

# object bounds (game units) for the plugin stage: statics need them for placement and menu icons
import json
pts = [tuple(v.co) for n in wanted for v in objs[n].data.vertices]
if pts:
    lo = [math.floor(min(p[i] for p in pts)) for i in range(3)]
    hi = [math.ceil(max(p[i] for p in pts)) for i in range(3)]
    bdir = os.path.join(BUILD, "_work")
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, "bounds.json"), "w") as f:
        _bk = {nif["output"].replace("/", "\\").lower(): lo + hi}
        if BOB:
            _bk[BOB_OUTPUT.replace("/", "\\").lower()] = lo + hi
        json.dump(_bk, f)
    log("bounds", lo, hi)
    dims = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    log("size in game: " + " x ".join(f"{d / 70:.2f}" for d in dims) + " m (70 game units = 1 m)")
    if SCALE != 1.0:
        log("size in your blend before scale: " + " x ".join(f"{d / SCALE:.4g}" for d in dims) + " units")
    log("to get a width of W meters, set Scale = W x 70 / " + f"{dims[0] / SCALE:.4g}")
    if DOORS and not 1.5 * 70 <= dims[2] <= 8 * 70 and dims[2] > 0:   # a door you can't walk through
        sug = 2.1 * 70 / (dims[2] / SCALE)
        log(f"!! warning: the door is {dims[2] / 70:.2f} m tall; a doorway is about 2.1 m (vanilla doors "
            f"2.4 m). Set Scale to about {sug:.3g} (Scale is under the Model section) and build again")

import re
# ------------------------------------------------------------------ furniture markers
# Where a character sits: empties named Seat (Seat, Seat.001...) in your blend, else seats
# spread evenly along the model. Facing = which side people sit facing out of:
# -Y is the side you see in Blender's Front view (numpad 1).
HEADING = {"-Y": math.pi, "+Y": 0.0, "+X": -math.pi / 2, "-X": math.pi / 2}
mkey = nif["output"].replace("/", "\\").lower()
furn = [ob for ob in cfg.get("plugin", {}).get("objects", [])
        if ob.get("type") in ("furniture", "bed") and str(ob.get("model", "")).replace("/", "\\").lower() == mkey]
markers = []                                   # (x, y, z, heading) in game units / radians
is_bed = False
if furn and pts:
    fob = furn[0]
    is_bed = fob.get("type") == "bed"
    # beds: Facing = the head end (pillow side); default the back, +Y
    facing = str(fob.get("facing", "+Y" if is_bed else "-Y")).upper()
    if facing not in HEADING:
        fail(f"furniture facing '{facing}': use one of {', '.join(HEADING)}")
        facing = "-Y"
    head = HEADING[facing]
    if is_bed:
        # lying down turns the body 90 degrees from the way the marker faces (seen in game:
        # heading 0 had a settler lying across a bed whose head end was +Y)
        head = (head + math.pi / 2) % (2 * math.pi)
    seat_objs = sorted((o for o in objs if o.type == "EMPTY"
                        and re.match(r"^(bed|seat)([ ._-]?\d+)?$", o.name, re.I)),
                       key=lambda o: o.name)
    if seat_objs:
        for o in seat_objs:
            m = shift @ o.matrix_world
            p = m.translation
            markers.append((p.x, p.y, lo[2] if abs(p.z - lo[2]) < 0.05 * (hi[2] - lo[2]) else p.z,
                            (head + m.to_euler().z) % (2 * math.pi)))
        log(f"furniture: {len(markers)} {'sleeper' if is_bed else 'seat'}(s) from your empties, "
            f"{'head end' if is_bed else 'facing'} {facing}")
    else:
        n = max(1, int(fob.get("seats", 1) or 1))
        along = 0 if facing in ("-Y", "+Y") else 1          # seats side by side across the front
        other = 1 - along
        cx = [(lo[i] + hi[i]) / 2 for i in range(3)]
        for i in range(n):
            p = list(cx)
            p[along] = lo[along] + (i + 0.5) * (hi[along] - lo[along]) / n
            markers.append((p[0], p[1], float(lo[2]), head))
        if is_bed:
            log(f"bed: {n} sleeper(s) side by side along {'XY'[along]}, head end {facing} "
                "(add empties named Bed in Blender to place them yourself)")
        else:
            log(f"furniture: {n} seat(s) spread along {'XY'[along]}, facing {facing} "
                "(add empties named Seat in Blender to place them yourself)")
    for i, (x, y, z, h) in enumerate(markers):
        log(f"  seat {i}: at {x:.1f}, {y:.1f}, {z:.1f}, heading {math.degrees(h):.0f} deg")
    if len(markers) > 22:
        fail(f"furniture: {len(markers)} seats; the game allows at most 22")
    bdir = os.path.join(BUILD, "_work")
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, "markers.json"), "w") as f:
        json.dump({mkey: [[round(v, 3) for v in mk] for mk in markers],
                   "_auto": [mkey] if not seat_objs else []}, f)
elif furn:
    fail("furniture: nothing to put seats on")
def _seat_adjust():
    """Seat adjust (cm): up, right, forward (negative = down, left, back) -> game units.
    Empty up: helicopters -13 cm (tight cockpits: the head clears the canopy), planes -20 cm
    (a fighter's seat is reclined deep under the canopy), others 0"""
    b = BOATS[0] if BOATS else {}

    def cm(key, default):
        v = b.get(key, "")
        try:
            return float(v) if str(v).strip() != "" else default
        except ValueError:
            return default
    up_default = -float(b["seat_lower"]) if str(b.get("seat_lower", "")).strip() not in ("",) else (-20.0 if PLANE else -13.0 if HELI else 0.0)
    return tuple(cm(k, d) / 100 * 70 for k, d in (("seat_right", 0.0), ("seat_forward", 0.0), ("seat_up", up_default)))


SEAT_ADJ = _seat_adjust()
SIT_DROP = 30.0     # a seated character's seat is this far above the chair marker (vanilla chairs, the vehicles' seats)
SHOULDER_UP = 42.0  # a seated character's shoulders above the cushion, game units
SHOULDER_HALF = 12.0
ARM_REACH = 39.0    # shoulder to the middle of a gripping hand, at the 95% stretch Fusion Vehicles allows
SEAT_EDGE = 4.0     # keep the marker this far behind the cushion's front edge


def _boat_tree():
    """a BVH of the shapes as they go in the nif (for looking down at seats)"""
    from mathutils.bvhtree import BVHTree
    V, P = [], []
    for n in wanted:
        me = objs[n].data
        mw = objs[n].matrix_world
        b = len(V)
        V += [mw @ v.co for v in me.vertices]
        P += [[b + i for i in pg.vertices] for pg in me.polygons]
    return BVHTree.FromPolygons(V, P)


def _find_boat_seat(half_length, hull_top):
    """the driver's marker: looks down the boat's middle for a seat (an upward surface 20 to 60 units over the
    deck), starting a little behind centre; the marker goes SIT_DROP under the cushion, as for a chair"""
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    V, P = [], []
    for n in wanted:
        me = objs[n].data
        b = len(V)
        V += [v.co.copy() for v in me.vertices]
        P += [[b + i for i in pg.vertices] for pg in me.polygons]
    if not P:
        return (0.0, round(-0.2 * half_length, 1), round(0.4 * hull_top, 1))
    tree = BVHTree.FromPolygons(V, P)
    top = max(v.z for v in V) + 10

    def ups(x, y):
        """the upward-facing surfaces straight under (x, y), top first"""
        out, z = [], top
        for _ in range(40):
            hit = tree.ray_cast(Vector((x, y, z)), Vector((0, 0, -1)))
            if hit[0] is None:
                break
            if hit[1].z > 0.5:
                out.append(hit[0].z)
            z = hit[0].z - 0.05
        return out

    y0 = -0.2 * half_length
    for k in range(0, 41):                       # from the guess outwards, behind it first
        y = y0 - (k + 1) // 2 * 0.02 * half_length * (1 if k % 2 else -1)
        hs = ups(0.0, y)
        if len(hs) < 2:
            continue
        deck = min(h for h in hs if h > 0.05 * hull_top) if any(h > 0.05 * hull_top for h in hs) else hs[-1]
        seats = [h for h in hs if 20 <= h - deck <= 60]
        if seats:
            s = max(seats)
            seat = (0.0, round(y, 1), round(s - SIT_DROP, 1))
            log(f"{VK}: the driver sits on the seat at {seat[0]:.1f}, {seat[1]:.1f} (cushion {s:.1f}, deck {deck:.1f}, "
                f"marker {seat[2]:.1f}); add an empty named Seat in Blender to place them yourself")
            return seat
    hs = ups(0.0, y0)
    deck = hs[-1] if hs else 0.4 * hull_top - 15
    seat = (0.0, round(y0, 1), round(deck + 15, 1))
    log(f"{VK}: no seat found down the middle; the driver sits at {seat[0]:.1f}, {seat[1]:.1f}, {seat[2]:.1f}, as on a "
        "chair standing on the deck; add an empty named Seat in Blender, at the seat, to place them yourself")
    return seat


def _deck_spots(tree, seat, half_beam, half_length, lo, hi, most):
    """where followers stand on a boat's deck: open floor at the driver's deck height, inside the hull, with
    headroom and elbow room, nearest the driver first, at least 45 units apart (a person's room)"""
    from mathutils import Vector
    cush = seat[2] + SIT_DROP
    top = hi[2] + 10

    def floor_at(x, y, z0):
        z = z0
        for _ in range(30):                          # the first surface facing up (not a tube's underside)
            hit = tree.ray_cast(Vector((x, y, z)), Vector((0, 0, -1)))
            if hit[0] is None:
                return None
            if hit[1].z > 0.7:
                return hit[0].z
            z = hit[0].z - 0.05
        return None

    deck = None                                      # the driver's deck: the floor just ahead of the seat
    for dy in (25, 35, 15, 45):
        deck = floor_at(seat[0], seat[1] + dy, cush - 8)
        if deck is not None and cush - deck < 80:
            break
        deck = None
    if deck is None:
        return [], None
    spots = []
    step = 6.0
    ny, nx = int(half_length / step), int(half_beam / step)
    for iy in range(-ny, ny + 1):
        for ix in range(-nx, nx + 1):
            x, y = ix * step, iy * step
            if abs(x) > 0.85 * half_beam or abs(y) > 0.9 * half_length:
                continue
            f = floor_at(x, y, top)
            if f is None or not (deck - 12 <= f <= deck + 15):
                continue                             # under a console or seat, on the tubes, or no floor
            up = tree.ray_cast(Vector((x, y, f + 2)), Vector((0, 0, 1)), 110)
            if up[0] is not None:
                continue                             # a canopy, a seat or a console over it
            mid = Vector((x, y, f + 40))
            if any(tree.ray_cast(mid, Vector(d), 16)[0] is not None
                   for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))):
                continue                             # no room to stand: a wall, the console, the tubes
            spots.append((x, y, f))
    if os.environ.get("FORGE_DECKMAP"):
        ok = {(round(p[0]), round(p[1])) for p in spots}
        for iy in range(ny, -ny - 1, -2):
            print("DECK %5d " % (iy * step) + "".join("#" if (round(ix * step), round(iy * step)) in ok else
                  ("D" if abs(ix * step - seat[0]) < 4 and abs(iy * step - seat[1]) < 4 else ".")
                  for ix in range(-nx, nx + 1)))
    driver = Vector((seat[0], seat[1], 0))
    spots.sort(key=lambda p: (Vector((p[0], p[1], 0)) - driver).length)
    at = {(round(p[0], 1), round(p[1], 1)): p for p in spots}
    out = []

    def fits(p):
        v = Vector((p[0], p[1], 0))
        return (v - driver).length >= 40 and all((v - Vector((q[0], q[1], 0))).length >= 45 for q in out)

    for p in spots:                                  # mirrored pairs first, one each side of the boat
        if len(out) + 2 > most:
            break
        m = at.get((round(-p[0], 1), round(p[1], 1)))
        if m is None or abs(p[0]) < 20 or not fits(p):
            continue
        out.append(p)
        if fits(m):
            out.append(m)
        else:
            out.pop()
    for p in spots:                                  # then single spots, if places are left
        if len(out) >= most:
            break
        if fits(p):
            out.append(p)
    return out, deck


def _find_car_seat(half_beam, half_length):
    """the driver's marker in a vehicle: behind the steering wheel, on the cushion (the highest upward
    surface 12 to 60 units under the wheel's centre); with no steering wheel, the front left seat"""
    tree = _boat_tree()
    top = hi[2] + 10

    def ups(x, y):
        out, z = [], top
        for _ in range(40):
            hit = tree.ray_cast(Vector((x, y, z)), Vector((0, 0, -1)))
            if hit[0] is None:
                break
            if hit[1].z > 0.5:
                out.append(hit[0].z)
            z = hit[0].z - 0.05
        return out
    st = next((bp for bp in BOAT_PARTS.values() if bp["kind"] == "steer"), None)
    if st:
        px, py, pz = st["pivot"]
    else:
        px, py, pz = -0.45 * half_beam, 0.25 * half_length, lo[2] + 0.6 * (hi[2] - lo[2])
    best = []                                    # (y, cushion z) behind the wheel, within about a metre
    for k in range(32):
        y = py - 12 - 2 * k
        hs = [h for h in ups(px, y) if pz - 60 <= h <= pz - 12]
        if hs:
            best.append((y, max(hs)))
    if best:
        zmax = max(z for _, z in best)
        run = sorted((y for y, z in best if z >= zmax - 3), reverse=True)
        front_edge = ya = run[0]
        for y in run[1:]:                         # the cushion: back from its front edge, without a gap
            if ya - y > 4.5 or front_edge - y > 60:
                break
            ya = y
        seat = (round(px, 1), round(ya + 0.35 * (front_edge - ya), 1), round(zmax - SIT_DROP, 1))
        log(f"vehicle: the driver sits on the seat at {seat[0]:.1f}, {seat[1]:.1f} (cushion {zmax:.1f}, marker "
            f"{seat[2]:.1f}), behind " + ("the steering wheel" if st else "the front left") +
            "; add an empty named Seat in Blender, on the cushion, to place them yourself")
        return seat
    seat = (round(px, 1), round(py - 45, 1), round(pz - 30 - SIT_DROP, 1))
    log(f"vehicle: no seat found behind the steering wheel; the driver sits at {seat[0]:.1f}, {seat[1]:.1f}, "
        f"{seat[2]:.1f}; add an empty named Seat in Blender, on the cushion, to place them yourself")
    return seat


def _volume_centre(o):
    """the centre of a closed mesh's volume (the collision hull's), in its object's space; None if none"""
    if o is None or o.type != "MESH" or not o.data.polygons:
        return None
    me = o.data
    vol, c = 0.0, [0.0, 0.0, 0.0]
    for poly in me.polygons:
        vs = [me.vertices[i].co for i in poly.vertices]
        for i in range(1, len(vs) - 1):
            a, b, d = vs[0], vs[i], vs[i + 1]
            v6 = a.dot(b.cross(d))                 # six times the tetrahedron's (origin, a, b, d) volume
            vol += v6
            for k in range(3):
                c[k] += v6 * (a[k] + b[k] + d[k])
    if abs(vol) < 1e-6:
        return None
    return tuple(ck / (4.0 * vol) for ck in c)


boat_objs = []
if BOATS and pts:
    bob = BOATS[0]
    # measured in game units with the boat as it goes in the nif (bow +Y, keel at 0)
    _hv = [p for p in pts if BOAT_ZCUT is None or p[2] <= (BOAT_ZCUT * SCALE + dz) + 1e-3]
    if HELI:                                     # the body's size, not the rotor disc's
        _hv = [tuple(v.co) for n in wanted if objs[n].get("forge_moving") not in (201, 202, 401, 402, 411, 412)
               for v in objs[n].data.vertices] or _hv
    hull_top = (BOAT_ZCUT * SCALE + dz) if BOAT_ZCUT is not None else hi[2]
    half_beam = max(abs(p[0]) for p in _hv)
    half_length = max(abs(p[1]) for p in _hv)
    draft = max(8.0, round(0.35 * hull_top, 1))
    seat_e = sorted((o for o in objs if o.type == "EMPTY"
                     and re.match(r"^(seat|helm|driver)([ ._-]?\d+)?$", o.name, re.I)), key=lambda o: o.name)
    if seat_e:
        sp = (shift @ seat_e[0].matrix_world).translation
        seat = (sp.x, sp.y, sp.z - SIT_DROP)
        log(f"{VK}: the driver sits on your {seat_e[0].name} empty (put it on the cushion): marker {seat[0]:.1f}, "
            f"{seat[1]:.1f}, {seat[2]:.1f}")
        if HELI and HELI_SEATS:
            # the other parts named Seat stay followers' places (the one under your empty is yours)
            _os = []
            for sp_ in HELI_SEATS:
                vs_ = sp_["verts"]
                c_ = [(min(v[i] for v in vs_) + max(v[i] for v in vs_)) / 2 for i in range(3)]
                up_ = [c for c, nm_ in sp_["faces"] if nm_.z > 0.6]
                z_ = max(c.z for c in up_) if up_ else c_[2]
                _os.append((math.hypot(c_[0] - seat[0], c_[1] - seat[1]), dict(name=sp_["name"], at=(c_[0], c_[1], z_ - SIT_DROP))))
            _os.sort(key=lambda t: t[0])
            HELI_SEATS[:] = [d_ for _, d_ in _os[1:]]
    elif CAR:
        seat = _find_car_seat(half_beam, half_length)
    elif HELI and HELI_SEATS:
        # each part named Seat: the cushion is the top of the upward faces in its front half (the backrest
        # stands at the back); the front-most seat is the pilot's, the others followers'
        def _cushion(sp):
            vs = sp["verts"]
            x0, x1 = min(v.x for v in vs), max(v.x for v in vs)
            y0, y1 = min(v.y for v in vs), max(v.y for v in vs)
            cx = (x0 + x1) / 2
            up = [c for c, nm_ in sp["faces"] if nm_.z > 0.6 and abs(c.x - cx) < 0.35 * (x1 - x0)
                  and c.y >= (y0 + y1) / 2]
            z = max(c.z for c in up) if up else min(v.z for v in vs) + 0.45 * (max(v.z for v in vs) - min(v.z for v in vs))
            return (round(cx, 1), round(y0 + 0.45 * (y1 - y0), 1), round(z, 1))
        _cs = sorted((_cushion(sp) + (sp["name"],) for sp in HELI_SEATS), key=lambda c: -c[1])
        # tandem (a narrow cockpit, seats one behind the other, as attack helicopters): the pilot flies from
        # the back and a follower takes the gunner's seat in front; side by side: the pilot on the left and
        # a follower on their right
        f0 = _cs[0]
        _cw = [abs(p_[0]) for p_ in _hv if abs(p_[1] - f0[1]) < 30 and f0[2] < p_[2] < f0[2] + 60]
        # (most of the points: a pylon or pod level with the seat isn't the cockpit's side)
        cockpit_half = sorted(_cw)[int(0.95 * (len(_cw) - 1))] if _cw else half_beam
        side = [c for c in _cs[1:] if abs(c[1] - f0[1]) < 30 and abs(c[0] - f0[0]) > 30]
        behind = [c for c in _cs[1:] if c[1] < f0[1] - 30]
        if side:                                      # two seats side by side: left one the pilot's
            pil, fol = sorted([f0, side[0]], key=lambda c: c[0])
            how = "side by side: you on the left, a follower on your right"
        elif behind:                                  # two seats one behind the other
            pil, fol = behind[0], f0
            how = "one behind the other: you fly from the back, a follower in the front (gunner's) seat"
        elif abs(f0[0]) > 15:                         # one seat found off the middle: its pair mirrors it
            pil = (-abs(f0[0]), f0[1], f0[2], f0[3])
            fol = (abs(f0[0]), f0[1], f0[2], f0[3] + " (mirrored)")
            how = "side by side: you on the left, a follower on your right"
        elif cockpit_half < 70:                       # narrow: the other seat is in front or behind
            # which way: the canopy covers both seats, so the other one is where more of it is (none: behind)
            _gl = [g_ for g_ in HELI_GLASS if f0[2] < g_[2] < f0[2] + 90 and abs(g_[1] - f0[1]) < 300 and abs(g_[0] - f0[0]) < 2 * cockpit_half]
            if _gl:
                ahead = max(g_[1] for g_ in _gl) - f0[1]
                aft = f0[1] - min(g_[1] for g_ in _gl)
                sgn = 1 if ahead > aft else -1
                why = (f"the canopy reaches {ahead / 70:.1f} m ahead of {f0[3]} and {aft / 70:.1f} m behind it")
            else:
                sgn, why = -1, "no glass found over the cockpit"
            # the other seat is under the canopy, its cushion clear of the canopy's end
            y_in = (min(g_[1] for g_ in _gl) + 25, max(g_[1] for g_ in _gl) - 50) if _gl else (f0[1] - 130, f0[1] + 130)
            tree = _boat_tree()
            run, found = [], None
            for k in range(12, 36):                   # look down for a cushion level with this one
                y = f0[1] + sgn * 5 * k
                if not y_in[0] <= y <= y_in[1]:
                    if len(run) >= 4:
                        found = run
                    break
                hit = tree.ray_cast(Vector((f0[0], y, f0[2] + 70)), Vector((0, 0, -1)))
                ok_ = hit[0] is not None and hit[1].z > 0.7 and f0[2] - 45 <= hit[0].z <= f0[2] + 45
                if ok_ and (not run or abs(hit[0].z - run[-1][1]) < 6):
                    run.append((y, hit[0].z))
                else:
                    if len(run) >= 4:
                        found = run
                        break
                    run = [(y, hit[0].z)] if ok_ else []
            found = found or (run if len(run) >= 4 else None)
            where = "in front" if sgn > 0 else "behind"
            if found:
                other = (f0[0], round(sum(r_[0] for r_ in found) / len(found), 1), round(max(r_[1] for r_ in found), 1),
                         f"the seat {where}")
            else:                                     # 1.2 m apart, the back seat 0.3 m higher, as attack helicopters
                other = (f0[0], round(f0[1] + sgn * 85, 1), round(f0[2] - sgn * 20, 1),
                         f"{where}, estimated (no seat modelled there: 1.2 m {where} and {0.3:.1f} m "
                         f"{'lower' if sgn > 0 else 'higher'})")
            pil, fol = (f0, other) if sgn > 0 else (other, f0)
            how = (f"one behind the other (the cockpit is {2 * cockpit_half / 70:.2f} m wide; {why}): you fly from "
                   "the back, a follower in the front (gunner's) seat")
        else:                                         # one seat in the middle of a wide cabin
            pil = f0
            fol = (round(f0[0] + 45, 1), f0[1], f0[2], "beside you")
            how = "a follower on your right"
        seat = (pil[0], pil[1], pil[2] - SIT_DROP)
        log(f"{VK}: seats {how}. Pilot: {pil[3]} (cushion {pil[2]:.1f}), marker {seat[0]:.1f}, {seat[1]:.1f}, "
            f"{seat[2]:.1f}; follower: {fol[3]} at {fol[0]:.1f}, {fol[1]:.1f}. Empties named Seat and Passenger "
            "on the cushions place them yourself")
        HELI_SEATS[:] = [dict(name=fol[3], at=(fol[0], fol[1], fol[2] - SIT_DROP))] + \
            [dict(name=c[3], at=(c[0], c[1], c[2] - SIT_DROP)) for c in _cs[1:] if c not in (pil, fol)]
    elif PLANE and HELI_GLASS:
        # under the canopy: looking down its middle, the rearmost flat run below the canopy's sill is the
        # cushion (a fighter's pilot sits at the back of the cockpit; the floor under the panel is ahead)
        tree = _boat_tree()
        _cg = [g_ for g_ in HELI_GLASS if abs(g_[0]) < 0.12 * half_beam] or HELI_GLASS
        gy0, gy1 = min(g_[1] for g_ in _cg), max(g_[1] for g_ in _cg)
        gz0 = min(g_[2] for g_ in _cg)
        step = 3.5                                     # 5 cm
        hits, y = [], gy0
        while y <= gy1:
            col_ = [g_[2] for g_ in _cg if abs(g_[1] - y) < 10]
            z_ = (max(col_) if col_ else max(g_[2] for g_ in _cg)) - 1.0
            hz = None
            for _ in range(8):                         # past the canopy's own inside and anything facing down
                h_ = tree.ray_cast(Vector((0.0, y, z_)), Vector((0, 0, -1)))
                if h_[0] is None:
                    break
                if h_[1].z > 0.6:
                    hz = (h_[0].z, h_[1].z)
                    break
                z_ = h_[0].z - 0.05
            hits.append((y, hz))
            y += step
        runs, cur = [], []
        for y_, hz in hits:
            ok_ = hz is not None and hz[1] > 0.9 and hz[0] < gz0 and (not cur or abs(hz[0] - cur[-1][1]) < 2.0)
            if ok_:
                cur.append((y_, hz[0]))
            else:
                if len(cur) >= 4:
                    runs.append(cur)
                cur = [(y_, hz[0])] if hz is not None and hz[1] > 0.9 and hz[0] < gz0 else []
        if len(cur) >= 4:
            runs.append(cur)
        if runs:
            run = min(runs, key=lambda r_: r_[0][0])
            cy_ = sum(r_[0] for r_ in run) / len(run)
            seat = (0.0, round(cy_, 1), round(max(r_[1] for r_ in run) - SIT_DROP, 1))
            log(f"plane: the pilot sits on the seat found under the canopy (cushion {seat[2] + SIT_DROP:.1f}, "
                f"{(run[-1][0] - run[0][0] + step) / 70:.2f} m deep): marker {seat[0]:.1f}, {seat[1]:.1f}, {seat[2]:.1f}. "
                "An empty named Seat on the cushion places them yourself")
        else:
            seat = (0.0, round((gy0 + gy1) / 2, 1), round(gz0 - 45 - SIT_DROP, 1))
            log(f"plane: no seat found under the canopy: the pilot sits at {seat[0]:.1f}, {seat[1]:.1f}, {seat[2]:.1f}; "
                "add an empty named Seat in Blender, on the cushion, to place them yourself")
        HELI_SEATS[:] = []
    elif HELI:
        seat = (0.0, round(0.3 * half_length, 1), round(lo[2] + 0.3 * (hi[2] - lo[2]), 1))
        log(f"{VK}: no part named Seat: the pilot sits at {seat[0]:.1f}, {seat[1]:.1f}, {seat[2]:.1f}; add "
            "an empty named Seat in Blender, on the cushion, to place them yourself")
        HELI_SEATS[:] = [dict(name="beside you", at=(seat[0] + 45, seat[1], seat[2]))]
    else:
        seat = _find_boat_seat(half_length, hull_top)
    if any(SEAT_ADJ):
        # Seat adjust: the driver moved up/down, left/right, forward/back; riders up/down with them
        seat = tuple(round(a + d, 1) for a, d in zip(seat, SEAT_ADJ))
        for h_ in HELI_SEATS:
            h_["at"] = (h_["at"][0], h_["at"][1], h_["at"][2] + SEAT_ADJ[2])
        _words = [f"{abs(v) / 70 * 100:.0f} cm {(pos if v > 0 else neg)}" for v, pos, neg in
                  zip((SEAT_ADJ[2], SEAT_ADJ[0], SEAT_ADJ[1]), ("up", "right", "forward"), ("down", "left", "back")) if v]
        log(f"{VK}: seat moved {', '.join(_words)} (Seat adjust"
            + (("; a plane's cockpit: 20 cm down, deep under the canopy" if PLANE else
                "; a helicopter's tight cockpit: 13 cm down, so heads clear the canopy") if HELI and
               str((BOATS[0] if BOATS else {}).get("seat_up", "")).strip() == "" else "") + ")")
    markers = [(seat[0], seat[1], seat[2], 0.0)]          # facing the bow
    bdir = os.path.join(BUILD, "_work")
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, "markers.json"), "w") as f:
        json.dump({mkey: [[round(v, 3) for v in mk] for mk in markers], "_auto": []}, f)
    # four empty wheel nodes at the hull's corners: boats have no wheels, but Fusion Vehicles needs them
    heli_wheels = []
    plane_wheels = []
    if PLANE and PLANE_GEAR:
        # a wheel under each leg of the landing gear: the lowest points of the gear, in groups; the tyre's
        # size from the gear around it. The front one steers, the others hold the brakes
        gz_ = min(p_.z for p_ in PLANE_GEAR)
        gh_ = max(p_.z for p_ in PLANE_GEAR) - gz_
        low_ = [p_ for p_ in PLANE_GEAR if p_.z <= gz_ + max(14.0, 0.15 * gh_)]
        cls_ = []
        for p_ in low_:
            near_ = [c_ for c_ in cls_ if any(math.hypot(q_.x - p_.x, q_.y - p_.y) < 25 for q_ in c_)]
            for c_ in near_:
                cls_.remove(c_)
            cls_.append(sum(near_, []) + [p_])
        legs = []
        for c_ in cls_:
            cx_, cy_ = sum(p_.x for p_ in c_) / len(c_), sum(p_.y for p_ in c_) / len(c_)
            z0_ = min(p_.z for p_ in c_)
            colm = [p_ for p_ in PLANE_GEAR if math.hypot(p_.x - cx_, p_.y - cy_) < 40 and p_.z < z0_ + 80]
            ry = (max(p_.y for p_ in colm) - min(p_.y for p_ in colm)) / 2
            rad_ = min(50.0, max(10.0, ry))
            wid_ = min(40.0, max(7.0, max(p_.x for p_ in colm) - min(p_.x for p_ in colm)))
            legs.append(dict(hub=[round(cx_, 1), round(cy_, 1), round(z0_ + rad_, 1)], radius=rad_, width=wid_))
        legs.sort(key=lambda l_: -l_["hub"][1])
        if len(legs) >= 3:
            nose, rest = legs[0], legs[1:]
            names = [("WheelN", nose, 0)]
            side_l = sorted([l_ for l_ in rest if l_["hub"][0] < 0], key=lambda l_: l_["hub"][0])
            side_r = sorted([l_ for l_ in rest if l_["hub"][0] >= 0], key=lambda l_: -l_["hub"][0])
            for tag, lst in (("L", side_l), ("R", side_r)):
                for k_, l_ in enumerate(lst):
                    names.append((f"Wheel{tag}" + (str(k_ + 1) if len(lst) > 1 else ""), l_, 1))
            for nm, l_, axle in names:
                o = objs.get(nm)
                if o is not None:
                    objs.remove(o)
                e = objs.new(nm, None)
                bpy.context.scene.collection.objects.link(e)
                e.parent = root
                e.location = tuple(l_["hub"])
                boat_objs.append(e)
                plane_wheels.append(dict(node=nm, axle=axle, steers=axle == 0, handbrake=axle == 1, hub=l_["hub"],
                                         radius=round(l_["radius"] * 0.0142875, 3), width=round(l_["width"] * 0.0142875, 3)))
            log("plane: wheels under the landing gear: " + "; ".join(
                f"{w_['node']} at {', '.join(f'{c:.1f}' for c in w_['hub'])}, {2 * w_['radius']:.2f} m across"
                + (", steers" if w_["steers"] else ", brakes") for w_ in plane_wheels))
        else:
            log(f"plane: !! found {len(legs)} wheel(s) under the landing gear, not three or more: it stands on wheel "
                "nodes at its lowest corners instead. Name the gear's parts Gear or Landing")
    if PLANE and not plane_wheels:
        log("plane: no landing gear (parts named Gear or Landing): it stands on wheel nodes at its lowest corners, "
            "and nothing folds away in flight")
    if HELI and not plane_wheels:
        # where it stands: the lowest parts (skids or wheels), four wheel nodes at their corners for Fusion
        # Vehicles' landing physics (empty: a wheel's radius under each, the ground is under the skid)
        _bz0 = min(p[2] for p in _hv)
        _bz1 = max(p[2] for p in _hv)
        _low = [p for p in _hv if p[2] <= _bz0 + 0.04 * (_bz1 - _bz0)]
        _wx = max(abs(p[0]) for p in _low)
        _wy0, _wy1 = min(p[1] for p in _low), max(p[1] for p in _low)
        if _wx < 0.15 * half_beam:               # one skid or a single row of wheels: steady it
            _wx = 0.5 * half_beam
        _wr = 14.0                                 # 0.2 m
        _yf = _wy1 - 0.1 * (_wy1 - _wy0)
        _yr = _wy0 + 0.1 * (_wy1 - _wy0)
        # it must stand with its weight between the front and back wheel nodes, or it tips over once it
        # lands (it stands flat when placed: the physics only take over after a flight). The weight's
        # centre is the middle of the collision's volume, which a long tail boom pulls back behind the skids
        _cm = _volume_centre(objs.get(COL_NAME))
        if _cm is not None:
            _gap = max(30.0, 0.25 * (_yf - _yr))
            _why = ""
            # the physics may take the weight at the origin (the body's middle) rather than the hull's centre:
            # the wheel nodes go round both
            _ylo, _yhi = min(_cm[1], 0.0), max(_cm[1], 0.0)
            if _ylo - _gap < _yr:
                _yr = _ylo - _gap
                _why = "back"
            if _yhi + _gap > _yf:
                _yf = _yhi + _gap
                _why = (_why + " and " if _why else "") + "front"
            if _why:
                log(f"{VK}: its weight's centre (y {_cm[1]:.1f}) is past the skids, so the {_why} wheel "
                    f"nodes go further out (y {_yf:.1f} and {_yr:.1f}): it lands flat instead of tipping")
        for nm, sx, sy in (("WheelFL", -1, 1), ("WheelFR", 1, 1), ("WheelRL", -1, -1), ("WheelRR", 1, -1)):
            o = objs.get(nm)
            if o is not None:
                objs.remove(o)
            e = objs.new(nm, None)
            bpy.context.scene.collection.objects.link(e)
            e.parent = root
            yy = _yf if sy > 0 else _yr
            e.location = (round(sx * 0.9 * _wx, 1), round(yy, 1), round(_bz0 + _wr, 1))
            boat_objs.append(e)
            heli_wheels.append(dict(node=nm, axle=0 if sy > 0 else 1, handbrake=sy < 0,
                                    hub=[round(c, 1) for c in e.location]))
        log(f"{VK}: stands on its lowest parts: wheel nodes at x ±{0.9 * _wx:.1f}, y {heli_wheels[0]['hub'][1]:.1f} "
            f"and {heli_wheels[2]['hub'][1]:.1f}, a 0.2 m wheel's height over the bottom ({_bz0:.1f})")
    for nm, sx, sy in (() if CAR or HELI else (("BoatWheelFL", -1, 1), ("BoatWheelFR", 1, 1), ("BoatWheelRL", -1, -1),
                                       ("BoatWheelRR", 1, -1))):
        o = objs.get(nm)
        if o is not None:
            objs.remove(o)
        e = objs.new(nm, None)
        bpy.context.scene.collection.objects.link(e)
        e.location = (round(sx * 0.6 * half_beam, 1), round(sy * 0.6 * half_length, 1), round(draft, 1))
        boat_objs.append(e)
    # the steering wheel and propellers: each in its node at its pivot, for Fusion Vehicles to turn
    steering, props = None, []

    def _part_node(name, pid, piv):
        shp = [n for n in wanted if objs[n].get("forge_moving") == pid]
        if not shp:
            return None, []
        old = objs.get(name)
        if old is not None and old.name in wanted:   # a part named like its node (SteeringWheel, WheelFL)
            old.name = name + "_Mesh"
            wanted[old.name] = wanted.pop(name)
            shp = [old.name if x == name else x for x in shp]
        elif old is not None:
            objs.remove(old)
        node = objs.new(name, None)
        bpy.context.scene.collection.objects.link(node)
        node.parent = root
        node.location = piv
        vs = []
        for n in shp:
            o = objs[n]
            o.data.transform(Matrix.Translation(tuple(-c for c in piv)) @ o.matrix_world)
            o.parent = node
            o.matrix_parent_inverse = Matrix.Identity(4)
            o.matrix_basis = Matrix.Identity(4)
            vs += [v.co.copy() for v in o.data.vertices]
        boat_objs.append(node)
        return node, vs

    def _thin_axis(vs):
        """the direction the part is thinnest in (a wheel's or propeller's turning axis), pointing forward"""
        import numpy as np
        a = np.array([tuple(v) for v in vs], float)
        a -= a.mean(0)
        w, vec = np.linalg.eigh(a.T @ a)
        ax = Vector(tuple(vec[:, 0]))
        if ax.y < 0 or (abs(ax.y) < 1e-6 and ax.z > 0):
            ax = -ax
        # small sideways leanings come from knobs and blade pitch, not the shaft: square them off
        ax = Vector(tuple(0.0 if abs(c) < 0.12 else c for c in ax.normalized()))
        return ax.normalized()

    for pid, bp in sorted(BOAT_PARTS.items()):
        if bp["kind"] == "steer":
            node, vs = _part_node("SteeringWheel", pid, bp["pivot"])
            if node is None:
                continue
            ax = _thin_axis(vs)
            up = Vector((0, 0, 1)) - ax * ax.z
            up = up.normalized() if up.length > 1e-6 else Vector((0, 1, 0))
            rt = ax.cross(up).normalized()
            rad = max((v - ax * v.dot(ax)).length for v in vs) * 0.92
            hand = lambda sgn: [round(c, 1) for c in (rt * (sgn * math.cos(math.radians(20)) * rad)
                                                       + up * (math.sin(math.radians(20)) * rad))]
            steering = dict(node="SteeringWheel", axis=[round(c, 3) for c in ax], turn_deg=90.0,
                            left_hand=hand(-1), right_hand=hand(1))
            log(f"{VK}: steering wheel {bp['src']} turns in node SteeringWheel at "
                f"{', '.join(f'{c:.1f}' for c in bp['pivot'])} ({bp['how']}), about "
                f"{', '.join(f'{c:.2f}' for c in ax)}; rim radius {rad / 0.92:.1f}, hands at 10 and 2 o'clock")
            # Fusion Vehicles leans the driver forward from the waist when the arms can't reach the
            # rim (they hunch over the console): slide them forward on the cushion until they reach
            piv = Vector(bp["pivot"])
            hands = [piv + Vector(steering["left_hand"]), piv + Vector(steering["right_hand"])]

            def short(sx, sy):
                sh_z = seat[2] + SIT_DROP + SHOULDER_UP
                return max((h - Vector((sx + sg * SHOULDER_HALF, sy + 2.0, sh_z))).length
                           for h, sg in zip(hands, (-1, 1))) - ARM_REACH
            gap = short(seat[0], seat[1])
            if gap > 0:
                cushion = seat[2] + SIT_DROP
                tree = _boat_tree()
                y = seat[1]
                while short(seat[0], y) > 0:
                    hit = tree.ray_cast(Vector((seat[0], y + 1.0 + SEAT_EDGE, cushion + 20)), Vector((0, 0, -1)))
                    if hit[0] is None or abs(hit[0].z - cushion) > 4 or y + 1.0 - seat[1] > 40:
                        break                           # the cushion's front edge
                    y += 1.0
                if y > seat[1]:
                    log(f"{VK}: the wheel was {gap / 70:.2f} m out of the driver's reach: they sit "
                        f"{(y - seat[1]) / 70:.2f} m further forward on the seat (y {y:.1f})")
                    seat = (seat[0], round(y, 1), seat[2])
                    markers[0] = (seat[0], seat[1], seat[2], 0.0)
                    with open(os.path.join(bdir, "markers.json"), "w") as f:
                        json.dump({mkey: [[round(v, 3) for v in mk] for mk in markers], "_auto": []}, f)
                left = short(seat[0], seat[1])
                if left > 0:
                    log(f"{VK}: !! the wheel is still {left / 70:.2f} m out of the driver's reach: in game they'll "
                        "lean forward to hold it. Bring the wheel nearer the seat in Blender (or the seat nearer)")
    pp = [(pid, bp) for pid, bp in sorted(BOAT_PARTS.items()) if bp["kind"] == "prop"]
    for k, (pid, bp) in enumerate(sorted(pp, key=lambda q: q[1]["pivot"][0])):
        name = ("B21Veh_Propeller" if len(pp) == 1 else
                ("B21Veh_PropellerL", "B21Veh_PropellerR")[k] if len(pp) == 2 else f"B21Veh_Propeller{k + 1}")
        node, vs = _part_node(name, pid, bp["pivot"])
        if node is None:
            continue
        props.append(dict(node=name, pivot=[round(c, 1) for c in bp["pivot"]], axis=[round(c, 3) for c in _thin_axis(vs)]))
        log(f"{VK}: propeller {bp['src']} spins in node {name} at {', '.join(f'{c:.1f}' for c in bp['pivot'])} ({bp['how']})")
    rotors, stick = [], None
    for pid, bp in sorted(BOAT_PARTS.items()):
        if bp["kind"] == "rotor":
            name = "RotorMain" if bp["role"] == "main" else "RotorTail"
            node, vs = _part_node(name, pid, bp["pivot"])
            if node is None:
                continue
            ax = Vector((0.0, 0.0, 1.0)) if bp["role"] == "main" else _thin_axis(vs)
            if bp["role"] == "tail":
                # a tail rotor always turns about the side-to-side axis; its shape can't always tell (a two-bladed
                # one standing upright is as thin along the helicopter as across it)
                ax = Vector((1.0 if ax.x >= 0 else -1.0, 0.0, 0.0))
            rad = max((v - ax * v.dot(ax)).length for v in vs)
            # the blades: runs of directions round the hub where the outer half of the rotor has vertices
            u_ = Vector((0, 1, 0)) if abs(ax.y) < 0.9 else Vector((1, 0, 0))
            u_ = (u_ - ax * u_.dot(ax)).normalized()
            w_ = ax.cross(u_)
            bins = [False] * 90
            for v in vs:
                q_ = v - ax * v.dot(ax)
                if q_.length > 0.5 * rad:
                    bins[int((math.degrees(math.atan2(q_.dot(w_), q_.dot(u_))) % 360) / 4) % 90] = True
            for i in range(90):                    # a blade with a gap in it (holes, a cuff) is still one
                if not bins[i] and bins[i - 1] and bins[(i + 1) % 90]:
                    bins[i] = True
            blades = sum(1 for i in range(90) if bins[i] and not bins[i - 1])
            if not 2 <= blades <= 8:
                blades = 4 if all(bins) or not any(bins) else max(2, min(8, blades))
            rotors.append(dict(node=name, axis=[round(c, 3) for c in ax], pivot=[round(c, 1) for c in bp["pivot"]],
                               radius=round(rad, 1), blades=blades))
            log(f"{VK}: {bp['role']} rotor ({', '.join(dict.fromkeys(bp['src']))[:100]}) spins in node {name} at "
                f"{', '.join(f'{c:.1f}' for c in bp['pivot'])} ({bp['how']}), about {', '.join(f'{c:.2f}' for c in ax)}; "
                f"{2 * rad / 70:.1f} m across, {blades} blades")
        elif bp["kind"] == "stick":
            node, vs = _part_node("Stick", pid, bp["pivot"])
            if node is None:
                continue
            h = bp["top"] - bp["pivot"][2]
            far = math.hypot(bp["pivot"][0] - seat[0], bp["pivot"][1] - seat[1])
            if far > 70:
                log(f"{VK}: flight stick {bp['src']} is at another seat ({far / 70:.1f} m from the pilot's): it stays "
                    "put and the pilot's hands stay where the sitting animation puts them. Name the pilot's stick Stick")
                continue
            dx = bp["pivot"][0] - seat[0]
            if abs(dx) > 12:
                # a side stick (beside the pilot, not between the knees): the hand on its side holds it and
                # the other rests as far out on the other side, on the collective; both hands on a stick
                # off to one side would twist the pilot out of the cockpit
                top = [0.0, 0.0, round(h * 0.85, 1)]
                rest = [round(-2 * dx, 1), -6.0, round(h * 0.45, 1)]
                lh, rh = (rest, top) if dx > 0 else (top, rest)
                how = (f"a side stick {abs(dx) / 70:.2f} m to the pilot's {'right' if dx > 0 else 'left'}: "
                       f"the {'right' if dx > 0 else 'left'} hand on it, the other on the collective")
            else:
                def _on_stick(f_):
                    # the stick's middle at that height: a bent or leaning stick's grip isn't straight above its foot
                    zt = f_ * h
                    near = [v for v in vs if abs(v.z - zt) < 0.08 * h] or vs
                    return [round(sum(v.x for v in near) / len(near), 1), round(sum(v.y for v in near) / len(near), 1),
                            round(zt, 1)]
                lh, rh = _on_stick(0.6), _on_stick(0.92)
                how = "the pilot's hands on it"
            stick = dict(node="Stick", axis=[0.0, 1.0, 0.0], turn_deg=10.0, pitch_deg=10.0,
                         left_hand=lh, right_hand=rh,
                         left_grip=[0.0, 0.0, -1.0], right_grip=[0.0, 0.0, -1.0], grip_radius=1.5)
            log(f"{VK}: flight stick {bp['src']} tilts in node Stick at {', '.join(f'{c:.1f}' for c in bp['pivot'])} "
                f"({bp['how']}), {h / 70:.2f} m tall; {how}")
    gun = None
    gp = BOAT_PARTS.get(205) or BOAT_PARTS.get(204)
    ge_ = sorted((o for o in objs if o.type == "EMPTY" and _GUN_EMPTY_RE.match(o.name)), key=lambda o: o.name) if HELI else []
    if ge_:
        # guns at your Gun empties (a cannon inside the body, as a jet's): fixed, firing straight along the nose
        mzs = []
        for i_, e_ in enumerate(ge_, 1):
            tip = tuple(shift @ e_.matrix_world.translation)
            nm_ = "GunMuzzle" if len(ge_) == 1 else f"GunMuzzle{i_}"
            old = objs.get(nm_)
            if old is not None:
                objs.remove(old)
            mz = objs.new(nm_, None)
            bpy.context.scene.collection.objects.link(mz)
            mz.parent = root
            mz.location = tip
            boat_objs.append(mz)
            mzs.append(dict(node=nm_))
            log(f"{VK}: gun at your empty {e_.name}: fires from {nm_} at {', '.join(f'{c:.1f}' for c in tip)}, "
                "fixed along the nose")
        gun = dict(muzzles=mzs, fixed=True, src=[e_.name for e_ in ge_])
    elif HELI and HELI_GUN_SIDE:
        # twin fixed guns: each side's barrels spin in their own node; the muzzles, fixed to the body at the
        # barrels' tips, fire in turn toward where you look, within a few degrees of straight ahead
        mzs = []
        for pid, sd in ((206, "R"), (207, "L")):
            bb = BOAT_PARTS.get(pid)
            sp_piv = tuple((bb["lo"][i] + bb["hi"][i]) / 2 for i in range(3)) if bb else None
            spin = _part_node(f"GunSpin{sd}", pid, sp_piv)[0] if bb else None
            src = [n for n, v in HELI_GUN_SIDE.items() if v == sd]
            if bb is None:                         # no Barrel part: the muzzle at the gun's front
                ws = [shift @ (objs[n].matrix_world @ v.co) for n in src if objs.get(n) for v in objs[n].data.vertices]
                if not ws:
                    continue
                bb = dict(lo=[min(w[i] for w in ws) for i in range(3)], hi=[max(w[i] for w in ws) for i in range(3)])
            tip = ((bb["lo"][0] + bb["hi"][0]) / 2, bb["hi"][1] + 3, (bb["lo"][2] + bb["hi"][2]) / 2)
            old = objs.get(f"GunMuzzle{sd}")
            if old is not None:
                objs.remove(old)
            mz = objs.new(f"GunMuzzle{sd}", None)
            bpy.context.scene.collection.objects.link(mz)
            mz.parent = root
            mz.location = tip
            boat_objs.append(mz)
            mzs.append(dict(node=f"GunMuzzle{sd}", **({"spins": f"GunSpin{sd}"} if spin is not None else {})))
            log(f"{VK}: {'right' if sd == 'R' else 'left'} gun fires from GunMuzzle{sd} at "
                f"{', '.join(f'{c:.1f}' for c in tip)}" + (f"; its barrels spin in GunSpin{sd}" if spin is not None else ""))
        if mzs:
            gun = dict(muzzles=mzs, fixed=True, src=sorted(HELI_GUN_SIDE))
    elif HELI and gp:
        # the gun: GunAim at the turret's middle turns to the aim; GunSpin (the barrels) under it at their axis;
        # GunMuzzle at the barrels' tip, where the shots come from
        aim_piv = tuple(gp["pivot"])
        aim_node, _ = _part_node("GunAim", 205, aim_piv) if 205 in BOAT_PARTS else (None, [])
        if aim_node is None:
            aim_node = objs.new("GunAim", None)
            bpy.context.scene.collection.objects.link(aim_node)
            aim_node.parent = root
            aim_node.location = aim_piv
            boat_objs.append(aim_node)
        tip_src = BOAT_PARTS.get(204) or gp
        spin = None
        if 204 in BOAT_PARTS:
            bb = BOAT_PARTS[204]
            sp_piv = ((bb["lo"][0] + bb["hi"][0]) / 2, (bb["lo"][1] + bb["hi"][1]) / 2, (bb["lo"][2] + bb["hi"][2]) / 2)
            spin, _ = _part_node("GunSpin", 204, sp_piv)
            if spin is not None:
                spin.parent = aim_node
                spin.location = tuple(a_ - b_ for a_, b_ in zip(sp_piv, aim_piv))
            ext = [bb["hi"][i] - bb["lo"][i] for i in range(3)]
            if ext[1] < max(ext[0], ext[2]):
                log(f"{VK}: !! the barrels don't point forward (+Y) in the model: Fusion Vehicles spins them "
                    "about Y, so they'll wobble. Turn the gun to face forward in Blender")
        tip = ((tip_src["lo"][0] + tip_src["hi"][0]) / 2, tip_src["hi"][1], (tip_src["lo"][2] + tip_src["hi"][2]) / 2)
        old = objs.get("GunMuzzle")
        if old is not None:
            objs.remove(old)
        mz = objs.new("GunMuzzle", None)
        bpy.context.scene.collection.objects.link(mz)
        mz.parent = aim_node
        mz.location = tuple(a_ - b_ for a_, b_ in zip(tip, aim_piv))
        boat_objs.append(mz)
        gun = dict(muzzle="GunMuzzle", aims="GunAim", spins="GunSpin" if spin is not None else None,
                   src=(BOAT_PARTS.get(205) or {}).get("src", []) + (BOAT_PARTS.get(204) or {}).get("src", []))
        log(f"{VK}: gun ({', '.join(gun['src'])[:100]}) aims in node GunAim at {', '.join(f'{c:.1f}' for c in aim_piv)}"
            + ("; its barrels spin in GunSpin while it fires" if spin is not None else "")
            + f"; it fires from GunMuzzle at {', '.join(f'{c:.1f}' for c in tip)}")
    missiles = []
    if HELI:
        # missiles: from your Missile empties (one per tube or pod, at its mouth), else from the front of the parts
        # named Missile, Rocket, Hellfire or Pod, one launcher each side
        me_ = sorted((o for o in objs if o.type == "EMPTY" and _MISSILE_EMPTY_RE.match(o.name)), key=lambda o: o.name)
        tips, how = [], ""
        if me_:
            tips = [tuple(shift @ o.matrix_world.translation) for o in me_]
            how = f"your empties {', '.join(o.name for o in me_)}"
        elif HELI_MISSILE_PODS:
            sides = {}
            for pts_ in HELI_MISSILE_PODS.values():
                ws = [shift @ v for v in pts_]
                if ws:
                    cx_ = sum(w.x for w in ws) / len(ws)
                    sides.setdefault("R" if cx_ > 0 else "L" if cx_ < 0 else "C", []).extend(ws)
            for sd in sorted(sides):
                ws = sides[sd]
                tips.append(((min(w.x for w in ws) + max(w.x for w in ws)) / 2, max(w.y for w in ws) + 4,
                             (min(w.z for w in ws) + max(w.z for w in ws)) / 2))
            how = f"the front of {', '.join(sorted(HELI_MISSILE_PODS))[:100]}"
        # a missile starts ahead of the collision beside it: in a banked turn the model leans while the collision
        # doesn't quite follow, and a pod's mouth only just outside the hull can swing inside it for a moment, the
        # missile hitting the helicopter. The hull points out to the side (at least 40% of the way out to the pod) are
        # what's beside it: the stub wings and the fuselage's sides, not the nose
        moved = []
        hull_lo = min((h.z for h in HELI_HULL), default=None)
        dropped = []
        for i, tip in enumerate(tips):
            if PLANE and hull_lo is not None and tip[2] < hull_lo + 10:
                # under the body (a plane's weapon bay). A missile flies straight along the nose at three times the
                # plane's top speed, but a turning jet flies at an angle of attack, sliding belly first: seen from
                # the plane, the missile climbs toward the belly as it passes under the front half. At 25 degrees
                # (a hard pull) it climbs 1 unit in 5 of its way forward. Start it low enough that this line stays
                # under the collision all the way past the nose (in the air the gear is up: nothing under it to hit)
                k_ = math.sin(math.radians(25)) / (3 - math.cos(math.radians(25)))
                ahead = [h for h in HELI_HULL if h.y > tip[1] and abs(h.x - tip[0]) < 60]
                want_z = min([h.z - (h.y - tip[1]) * k_ for h in ahead] + [hull_lo]) - 20
                if want_z < 4.0:
                    # not that much room under it: start it in front of the nose instead, where nothing is ahead
                    front = max(h.y for h in HELI_HULL)
                    nose_lo = min((h.z for h in HELI_HULL if h.y > front - 80), default=hull_lo)
                    tips[i] = (tip[0] * 0.5, front + 40, max(nose_lo - 20, 4.0))
                    dropped.append(f"(in front of the nose)")
                    continue
                if tip[2] > want_z:
                    dropped.append(f"{tip[2] - want_z:.0f} units lower")
                    tips[i] = (tip[0], tip[1], want_z)
                continue
            if hull_lo is not None and tip[2] < hull_lo - 3:
                continue                       # under the body: already clear of it
            band = [h for h in HELI_HULL if abs(h.x) >= 0.4 * abs(tip[0]) and (h.x > 0) == (tip[0] > 0)]
            front = max((h.y for h in band), default=None)
            if front is not None and abs(tip[0]) > 1 and tip[1] < front + 40:
                moved.append(f"{front + 40 - tip[1]:.0f}")
                tips[i] = (tip[0], front + 40, tip[2])
        if dropped:
            log(f"{VK}: missiles start {', '.join(dropped)}: a turning jet slides belly first onto what it fires, so "
                f"they start low enough to pass under the collision (its bottom at {hull_lo:.1f}) all the way past the nose")
        if moved:
            log(f"{VK}: missiles start {'/'.join(moved)} units further forward, ahead of the collision beside "
                f"the pods, so a banked turn doesn't fire them into the {VK}")
        for i, tip in enumerate(tips):
            nm = f"MissileMuzzle{i + 1}"
            old = objs.get(nm)
            if old is not None:
                objs.remove(old)
            mz = objs.new(nm, None)
            bpy.context.scene.collection.objects.link(mz)
            mz.parent = root
            mz.location = tip
            boat_objs.append(mz)
            missiles.append(nm)
        if missiles:
            log(f"{VK}: missiles fire from {', '.join(missiles)} ({how}): "
                + "; ".join(', '.join(f'{c:.1f}' for c in t) for t in tips))
    gear_nodes, nozzles, bay_nodes = [], [], []
    if PLANE:
        for pid, nm in ((401, "GearDown"), (402, "GearDoors")):
            node, vs = _part_node(nm, pid, (0.0, 0.0, 0.0))
            if node is not None:
                gear_nodes.append(dict(node=nm, closes=pid == 402))
                log(f"plane: {', '.join(BOAT_PARTS[pid]['src'])[:120]} in node {nm}: "
                    + ("shown only once the gear is up (its doors)" if pid == 402 else "hidden once the gear is up"))
        # weapons bay doors: each turns about its hinge (its top edge, along the body) from open, as modelled, to
        # shut, lying flat toward the middle of the belly, as the gear goes up; a turn and place for each end
        for pid, nm in ((411, "BayDoorL"), (412, "BayDoorR")):
            bp_ = BOAT_PARTS.get(pid)
            if not bp_ or not bp_["pts"]:
                continue
            pts_ = bp_["pts"]
            ztop_ = max(w.z for w in pts_)
            top_ = [w for w in pts_ if w.z > ztop_ - 1.0]
            hx_ = sum(w.x for w in top_) / len(top_)
            hy_ = (min(w.y for w in pts_) + max(w.y for w in pts_)) / 2
            far_ = max(pts_, key=lambda w: (w.x - hx_) ** 2 + (w.z - ztop_) ** 2)    # its free edge
            now_ = math.atan2(far_.z - ztop_, far_.x - hx_)
            want_ = 0.0 if hx_ < 0 else math.pi           # flat, toward the middle
            d_ = (want_ - now_ + math.pi) % (2 * math.pi) - math.pi
            th_ = -d_                                      # right-handed about +Y turns the x-z angle by -th
            piv_ = (round(hx_, 2), round(hy_, 2), round(ztop_, 2))
            node, vs = _part_node(nm, pid, piv_)
            if node is not None and BAY_WITH_MISSILES:
                # Fusion Vehicles' own bay doors (plane bay_doors): shut in the nif, they turn deg about their hinge
                # (the node's origin) to open while a 'bay' weapon (the missiles) is selected in the air
                node.rotation_mode = "QUATERNION"
                node.rotation_quaternion = (math.cos(th_ / 2), 0.0, math.sin(th_ / 2), 0.0)
                bay_nodes.append(dict(node=nm, axis=[0.0, 1.0, 0.0], deg=round(-math.degrees(th_), 2)))
            elif node is not None:
                q_ = [0.0, round(math.sin(th_ / 2), 5), 0.0, round(math.cos(th_ / 2), 5)]
                gear_nodes.append(dict(node=nm, keys=[[0.0, 0.0, 0.0, 0.0, 1.0, *piv_], [1.0, *q_, *piv_]]))
            if node is not None:
                log(f"plane: weapons bay door {', '.join(bp_['src'])} in node {nm}, hinged at "
                    f"{', '.join(f'{c:.1f}' for c in piv_)}: swings {abs(math.degrees(th_)):.0f} deg "
                    + ("shut in the nif, open while missiles are selected in the air (Bay doors = missiles: Fusion "
                       "Vehicles' bay_doors)" if BAY_WITH_MISSILES
                       else "shut as the gear goes up, open again as it comes down"))
        # the jet flames: at your Nozzle (or Exhaust) empties, else at the back of the fuselage (the body's middle
        # quarter, its last few percent): two if it ends in a pair, else one in the middle
        flame_k = 1
        ne_ = sorted((o for o in objs if o.type == "EMPTY" and _NOZZLE_EMPTY_RE.match(o.name)), key=lambda o: o.name)
        if ne_:
            # an empty stretched wide (a flat, two-dimensional nozzle, as the F-22's): the game scales a flame
            # the same every way, so several smaller flames side by side across the empty's width make it flat
            for o in ne_:
                sz_ = o.empty_display_size
                cs_ = [shift @ (o.matrix_world @ Vector((a_ * sz_, b_ * sz_, c_ * sz_)))
                       for a_ in (-1, 1) for b_ in (-1, 1) for c_ in (-1, 1)]
                ctr_ = shift @ o.matrix_world.translation
                w_ = max(v_.x for v_ in cs_) - min(v_.x for v_ in cs_)
                h_ = max(v_.z for v_ in cs_) - min(v_.z for v_ in cs_)
                k_ = max(1, min(5, round(w_ / h_))) if h_ > 1e-3 else 1
                for i_ in range(k_):
                    x_ = ctr_.x - w_ / 2 + w_ * (i_ + 0.5) / k_ if k_ > 1 else ctr_.x
                    nozzles.append([round(x_, 1), round(ctr_.y, 1), round(ctr_.z, 1)])
                if k_ > 1:
                    flame_k = max(flame_k, k_)
            how_ = f"your empties {', '.join(o.name for o in ne_)}" + (
                f" ({flame_k} smaller flames side by side across each: the empties are stretched wide, a flat nozzle)"
                if flame_k > 1 else "")
        else:
            span_ = max(abs(p_[0]) for p_ in _hv)
            mid_ = [p_ for p_ in _hv if abs(p_[0]) < 0.25 * span_]
            y0_ = min(p_[1] for p_ in mid_)
            back_ = [p_ for p_ in mid_ if p_[1] < y0_ + 0.04 * (2 * half_length)]
            sides_ = {sd: [p_ for p_ in back_ if p_[0] * sd > 0.05 * span_] for sd in (1, -1)}
            if all(sides_.values()):
                for sd in (-1, 1):
                    ps_ = sides_[sd]
                    nozzles.append([round(sum(p_[0] for p_ in ps_) / len(ps_), 1), round(min(p_[1] for p_ in ps_), 1),
                                    round(sum(p_[2] for p_ in ps_) / len(ps_), 1)])
            else:
                nozzles.append([0.0, round(y0_, 1), round(sum(p_[2] for p_ in back_) / len(back_), 1)])
            how_ = "the back of the fuselage"
        log(f"plane: jet flames at {how_}: " + "; ".join(', '.join(f'{c:.1f}' for c in n_) for n_ in nozzles)
            + ". Empties named Nozzle at each exhaust place them yourself")
    if HELI and not stick:
        # no stick part (merged into the cockpit, as most models have it): an empty Stick node between the
        # pilot's knees all the same. Fusion Vehicles poses the pilot (hands on the controls, leaning and
        # tilting with the airframe) only when there's a stick; without one they sit bolt upright as it banks
        cush_ = seat[2] + SIT_DROP
        piv_ = (round(seat[0], 1), round(seat[1] + 28.0, 1), round(cush_ - 10.0, 1))
        node_ = objs.get("Stick")
        if node_ is not None:
            objs.remove(node_)
        node_ = objs.new("Stick", None)
        bpy.context.scene.collection.objects.link(node_)
        node_.parent = root
        node_.location = piv_
        boat_objs.append(node_)
        stick = dict(node="Stick", axis=[0.0, 1.0, 0.0], turn_deg=10.0, pitch_deg=10.0,
                     left_hand=[-1.5, 0.0, 18.0], right_hand=[0.0, 0.0, 27.6],
                     left_grip=[0.0, 0.0, -1.0], right_grip=[0.0, 0.0, -1.0], grip_radius=1.5)
        log(f"{VK}: no part named Stick or Cyclic: an empty Stick node between the pilot's knees at "
            f"{', '.join(f'{c:.1f}' for c in piv_)}, the hands on it, so the pilot tilts with the {VK}. "
            "Name the stick Stick to use the real one")
    if props:
        push = [round(sum(p["pivot"][i] for p in props) / len(props), 1) for i in range(3)]
    else:
        push = [0.0, round(lo[1] + 5, 1), 5.0]
    boat_lamps = None
    if not CAR:                                   # the headlight: from the lamp's lens, else from the bow
        node, vs = _part_node("B21Veh_Lens", 301, (0.0, 0.0, 0.0))
        if node is not None and vs:
            c = [round(sum(v[i] for v in vs) / len(vs), 1) for i in range(3)]
            c[1] = round(max(v.y for v in vs), 1)        # the front of the glass
            boat_lamps = [c]
            log(f"{VK}: headlight: {', '.join(n for n in wanted if objs[n].parent == node)} at "
                f"{c[0]:.1f}, {c[1]:.1f}, {c[2]:.1f}; it lights up with the headlights (R in Fusion Vehicles)")
        elif HELI:
            boat_lamps = [[0.0, round(max(p[1] for p in _hv) - 5, 1), round(min(p[2] for p in _hv) + 0.3 * (hull_top - lo[2]), 1)]]
            log(f"{VK}: headlight under the nose (no part named Headlight, Searchlight or Spotlight: "
                "nothing on the model lights up with it)")
        else:
            boat_lamps = [[0.0, round(hi[1] - 5, 1), round(hull_top + 10, 1)]]
            log(f"{VK}: headlight from the bow (no part named Headlight, Searchlight or Spotlight: "
                "nothing on the model lights up with it)")
    info = dict(half_beam=round(half_beam, 1), half_length=round(half_length, 1), draft=draft,
                hull_top=round(hull_top, 1), propeller=push,
                seat=[round(v, 2) for v in seat], height=hi[2] - lo[2])
    if boat_lamps:
        info["lamps"] = boat_lamps
    if HELI:
        info.update(heli=True, wheels=plane_wheels or heli_wheels, rotors=rotors)
        if PLANE:
            info.update(plane=True, gear=gear_nodes, bay_doors=bay_nodes, nozzles=nozzles, flame_size=round(5.0 / max(1, locals().get('flame_k', 1)) ** 0.5, 1))
        if gun:
            info["gun"] = {k: v for k, v in gun.items() if k != "src" and v}
        if missiles:
            info["missiles"] = missiles
        if stick:
            info["stick"] = stick
    if CAR:
        # each wheel in its node at its hub, named by where it is: WheelFL, WheelFR, WheelRL, WheelRR (more
        # axles: WheelM1L...; twin tyres: WheelRL1, WheelRL2); the front ones steer, the rear ones hold
        # the handbrake
        ws = []
        for w in WHEELS:
            cs = [shift @ Vector((x, y, z)) for x in (w["lo"].x, w["hi"].x) for y in (w["lo"].y, w["hi"].y)
                  for z in (w["lo"].z, w["hi"].z)]
            e = [max(c[k] for c in cs) - min(c[k] for c in cs) for k in range(3)]
            hub = Vector(tuple((max(c[k] for c in cs) + min(c[k] for c in cs)) / 2 for k in range(3)))
            ws.append(dict(pid=w["pid"], hub=hub, radius=max(e[1], e[2]) / 2, width=e[0]))
        ws.sort(key=lambda w: -w["hub"].y)
        rows_, rmin = [], min(w["radius"] for w in ws)
        for w in ws:
            if rows_ and rows_[-1][-1]["hub"].y - w["hub"].y <= rmin:
                rows_[-1].append(w)
            else:
                rows_.append([w])
        if len(rows_) < 2:
            fail("vehicle: its wheels are all side by side: it needs wheels at the front and at the back")
        car_wheels = []
        for ri, row in enumerate(rows_):
            tag = "F" if ri == 0 else "R" if ri == len(rows_) - 1 else f"M{ri}"
            sides = {"L": sorted([w for w in row if w["hub"].x < -0.25 * half_beam], key=lambda w: w["hub"].x),
                     "R": sorted([w for w in row if w["hub"].x > 0.25 * half_beam], key=lambda w: -w["hub"].x),
                     "": [w for w in row if abs(w["hub"].x) <= 0.25 * half_beam]}
            for sd, lst in sides.items():
                for k, w in enumerate(lst):
                    name = f"Wheel{tag}{sd}" + (str(k + 1) if len(lst) > 1 else "")
                    node, vs = _part_node(name, w["pid"], tuple(w["hub"]))
                    if node is None:
                        fail(f"vehicle: wheel {name} has no shape (are its parts in the Meshes table?)")
                        continue
                    car_wheels.append(dict(node=name, axle=0 if ri == 0 else 1, steers=ri == 0, handbrake=ri > 0,
                                           radius=round(w["radius"] * 0.0142875, 3), width=round(w["width"] * 0.0142875, 3),
                                           hub=[round(c, 1) for c in w["hub"]]))
                    log(f"vehicle: {name} at {', '.join(f'{c:.1f}' for c in w['hub'])}: "
                        f"{2 * w['radius'] / 70:.2f} m across, {w['width'] / 70:.2f} m wide"
                        + (", steers" if ri == 0 else ", handbrake"))
        # the lamps: headlamps in B21Veh_Lens (lit with the headlights), tail lamps in B21Veh_BrakeLens
        lamps = []
        for pid, nn in LENS_PIDS.items():
            node, vs = _part_node(nn, pid, (0.0, 0.0, 0.0))
            if node is not None and pid == 301:
                for side in ([v for v in vs if v.x < 0], [v for v in vs if v.x >= 0]):
                    if side:
                        lamps.append([round(sum(v.x for v in side) / len(side), 1), round(max(v.y for v in side), 1),
                                      round(sum(v.z for v in side) / len(side), 1)])
        if not lamps:                                  # the beam from the front corners
            zl = round(lo[2] + 0.4 * (hi[2] - lo[2]), 1)
            lamps = [[round(-0.6 * half_beam, 1), round(hi[1] - 2, 1), zl], [round(0.6 * half_beam, 1), round(hi[1] - 2, 1), zl]]
        # the roof over the driver's head (they duck under it); a passenger beside them
        tree = _boat_tree()
        cush = seat[2] + SIT_DROP
        hit = tree.ray_cast(Vector((seat[0], seat[1], cush + 20)), Vector((0, 0, 1)))
        # (the roof's own height in the model: Fusion Vehicles takes the seat's height off it itself)
        roof = round(hit[0].z, 1) if hit[0] is not None and hit[0].z - cush < 90 else None
        info = dict(car=True, wheels=car_wheels, lamps=lamps, seat=[round(v, 2) for v in seat],
                    half_beam=round(half_beam, 1), half_length=round(half_length, 1), height=round(hi[2] - lo[2], 1))
        if roof:
            info["roof"] = roof
        # the feet on the floor ahead of the seat, the legs as stretched as the seat is low (a buggy's
        # bucket seat against a chair's), for Fusion Vehicles to bend the legs to: else the sitting
        # animation's feet go through a floor that is higher than a chair's
        feet = []
        for sx in (-8.0, 8.0):
            f_ = None
            for k in range(12):
                hz = max(5.0, cush - (f_[2] if f_ else lo[2]))
                fy = seat[1] + math.sqrt(max(0.0, 51.0 ** 2 - min(hz, 50.0) ** 2))
                z_, hit = cush - 8, (None,)
                for _ in range(20):                          # the first surface facing up (not a tube's underside)
                    hit = tree.ray_cast(Vector((seat[0] + sx, fy, z_)), Vector((0, 0, -1)))
                    if hit[0] is None or hit[1].z > 0.5:
                        break
                    z_ = hit[0].z - 0.05
                if hit[0] is None or cush - hit[0].z > 70:
                    f_ = None
                    break
                nf = [round(seat[0] + sx, 1), round(fy, 1), round(hit[0].z + 3, 1)]
                if f_ and abs(nf[1] - f_[1]) < 0.5:
                    f_ = nf
                    break
                f_ = nf
            feet.append(f_)
        if all(feet):
            info["feet"] = feet
            log(f"{VK}: the driver's feet on the floor at {feet[0][1]:.1f} (y), {feet[0][2]:.1f} and {feet[1][2]:.1f} (z): "
                "their legs bend to them")
        else:
            log(f"{VK}: no floor found ahead of the seat: the driver's feet stay where the sitting animation puts them")
        if abs(seat[0]) > 8:
            info["passenger"] = [round(-2 * seat[0] * 0.0142875, 3), 0.0, 0.0]
    # followers' places: your Passenger / PassengerStand empties, else (boats) open deck around the driver
    fol_e = sorted((o for o in objs if o.type == "EMPTY"
                    and re.match(r"^passenger(stand)?([ ._-]?\d+)?$", o.name, re.I)), key=lambda o: o.name)
    try:
        fol_n = int(str(bob.get("followers", "") or "").strip()) if str(bob.get("followers", "") or "").strip() else None
    except ValueError:
        fail(f"{VK}: Followers '{bob.get('followers')}' isn't a whole number")
        fol_n = None
    k_ = 0.0142875
    if fol_n == 0:
        info.pop("passenger", None)
        log(f"{VK}: Followers 0: no followers ride along")
    elif fol_e:
        places = []
        for o in fol_e:
            pp = (shift @ o.matrix_world).translation
            stand = "stand" in o.name.lower()
            z = pp.z if stand else pp.z - SIT_DROP          # a sitter's origin goes under the cushion, as the driver's
            if not stand:
                z += SEAT_ADJ[2]                            # and up/down with the driver's Seat adjust
            # which way they face: the empty's own Y axis (its arrow in Blender's Front view), level
            d_ = (shift @ o.matrix_world).to_3x3() @ Vector((0.0, 1.0, 0.0))
            deg = round(math.degrees(math.atan2(d_.x, d_.y))) if d_.xy.length > 1e-6 else 0
            face = {} if abs(deg) <= 10 else {"faces_back": True} if abs(deg) >= 170 else {"facing_deg": deg}
            # child empties: Feet (where a sitter's soles go: legs over the side), Dog (where Dogmeat sits
            # when he takes this place)
            extra = {}
            for ch in o.children:
                cp = (shift @ ch.matrix_world).translation
                if re.match(r"^feet", ch.name, re.I) and not stand:
                    a_ = math.radians(deg)
                    lx, ly = -math.cos(a_), math.sin(a_)          # their left: the look (sin, cos) turned left
                    extra["footrest"] = {"left": [round(cp.x + 9 * lx, 1), round(cp.y + 9 * ly, 1), round(cp.z, 1)],
                                         "right": [round(cp.x - 9 * lx, 1), round(cp.y - 9 * ly, 1), round(cp.z, 1)]}
                elif re.match(r"^dog", ch.name, re.I):
                    extra["dog"] = [round(cp.x, 1), round(cp.y, 1), round(cp.z, 1)]
            places.append({"offset": [round((pp.x - seat[0]) * k_, 3), round((pp.y - seat[1]) * k_, 3),
                                      round((z - seat[2]) * k_, 3)], **({"stand": True} if stand else {}), **face, **extra})
        info.pop("passenger", None)
        info["followers"] = places[:fol_n] if fol_n else places
        log(f"{VK}: followers ride at your {len(info['followers'])} Passenger empt{'y' if len(info['followers']) == 1 else 'ies'}"
            + "".join(f"; {o.name} faces {'back' if p_.get('faces_back') else str(abs(p_['facing_deg'])) + chr(176) + (' right' if p_['facing_deg'] > 0 else ' left')}"
                      for o, p_ in zip(fol_e, places) if p_.get("faces_back") or p_.get("facing_deg")))
    elif HELI:
        if HELI_SEATS:
            info["followers"] = [{"offset": [round((h_["at"][0] - seat[0]) * k_, 3), round((h_["at"][1] - seat[1]) * k_, 3),
                                             round((h_["at"][2] - seat[2]) * k_, 3)]} for h_ in HELI_SEATS][:fol_n or None]
            log(f"{VK}: followers sit on the other seat(s): {', '.join(h_['name'] for h_ in HELI_SEATS)}")
        else:
            log(f"{VK}: no other part named Seat: no followers ride along; add empties named Passenger (on a "
                "cushion) or PassengerStand (on the floor) to give them places")
    elif not CAR:
        spots, deck = _deck_spots(_boat_tree(), seat, half_beam, half_length, lo, hi, fol_n or 4)
        if spots:
            info["followers"] = [{"offset": [round((x - seat[0]) * k_, 3), round((y - seat[1]) * k_, 3),
                                             round((z - seat[2]) * k_, 3)], "stand": True} for x, y, z in spots]
            log(f"{VK}: {len(spots)} follower{'s' if len(spots) > 1 else ''} stand on the deck (at {deck:.1f}): "
                + "; ".join(f"{x:.0f}, {y:.0f}" for x, y, z in spots)
                + ". Add empties named PassengerStand (on the deck) or Passenger (on a cushion) to place them yourself")
        else:
            log(f"{VK}: no open deck found for followers; add empties named PassengerStand (on the deck) or "
                "Passenger (on a cushion) to give them places")
    if steering:
        info["steering"] = steering
    if props:
        info["propeller_spin"] = props
    with open(os.path.join(bdir, "forge_boat.json"), "w") as f:
        json.dump({mkey: info}, f)
    if PLANE:
        log(f"plane: {2 * half_length / 70:.2f} m long, {2 * half_beam / 70:.2f} m across the wings; "
            f"{len(info['wheels'])} wheels" + (", landing gear that folds away" if gear_nodes else ""))
    elif HELI:
        log(f"{VK}: {2 * half_length / 70:.2f} m long, {2 * half_beam / 70:.2f} m wide (body), "
            f"{len(rotors)} rotor(s); Wheel nodes where it stands")
    elif CAR:
        log(f"vehicle: {2 * half_length / 70:.2f} m long, {2 * half_beam / 70:.2f} m wide, {(hi[2] - lo[2]) / 70:.2f} m "
            f"tall; {len(info['wheels'])} wheels" + (f"; roof {info['roof'] - seat[2] - SIT_DROP:.0f} units over the cushion" if info.get("roof") else
                                                       "; open top (no roof over the driver)")
            + ("; a passenger seat beside the driver" if info.get("passenger") else ""))
    else:
        log(f"{VK}: {2 * half_length / 70:.2f} m long, {2 * half_beam / 70:.2f} m wide, draft {draft / 70:.2f} m "
            "(how deep it sits); BoatWheelFL/FR/RL/RR nodes at the hull's corners")
marker_objs = []
for o in [o for o in objs if o.name.startswith("BSFurnitureMarkerNode")]:
    objs.remove(o)                             # old ones (e.g. imported from a nif) don't go along
for i, (x, y, z, h) in enumerate(markers):
    fm = objs.new("BSFurnitureMarkerNode", None)
    bpy.context.scene.collection.objects.link(fm)
    fm.empty_display_type = "SINGLE_ARROW"
    fm.location = (x, y, z)
    fm.rotation_euler = (0.0, 0.0, h)
    if have_pyn and hasattr(fm, "pyn_furniture"):
        fm.pyn_furniture.animation_type = "SLEEP" if is_bed else "SIT"
        fm.pyn_furniture.entry_points = "LEFT|RIGHT" if is_bed else ("FRONT|BEHIND|RIGHT|LEFT" if BOATS else "FRONT")
    fm["AnimationType"] = "SLEEP" if is_bed else "SIT"     # older PyNifly versions read these
    fm["EntryPoints"] = "LEFT|RIGHT" if is_bed else ("FRONT|BEHIND|RIGHT|LEFT" if BOATS else "FRONT")
    marker_objs.append(fm)

if errors:
    sys.exit(f"[nif] FAILED during setup ({len(errors)} problem(s))")
# every part must now sit exactly at the root: no leftover rotation/scale from old parents
for n in list(wanted) + ([col.name] if col else []):
    mw = objs[n].matrix_world
    off = max(abs(mw[i][j] - (1.0 if i == j else 0.0)) for i in range(4) for j in range(4))
    if off > 1e-4:
        fail(f"{n} still has a transform after setup (off by {off:.3g}); please report this")
if errors:
    sys.exit(f"[nif] FAILED during setup ({len(errors)} problem(s))")

if DRY:
    log("dry run: setup OK, nothing exported")
    sys.exit(0)

# ------------------------------------------------------------------ export
os.makedirs(os.path.dirname(OUT), exist_ok=True)
for o in bpy.context.view_layer.objects:
    o.select_set(False)
# Plain, unique shape names: PyNifly changes names with dots in them ("Cube.012"), and the check
# below finds the shapes again by name.
import re
renamed = {}
for n in list(wanted):
    clean_name = re.sub(r"[^A-Za-z0-9_]+", "_", n).strip("_") or "shape"
    cand, i = clean_name, 2
    while cand in renamed.values() or (cand != n and objs.get(cand) is not None):
        cand, i = f"{clean_name}_{i}", i + 1
    renamed[n] = cand
for n, new in renamed.items():
    if new != n:
        objs[n].name = new
        wanted[new] = wanted.pop(n)
# ------------------------------------------------------------------ light position
# the game puts a light record's light at a node named AttachLight in its mesh: an empty named
# Light in your blend, else just under a ceiling light / near the top of a floor or table lamp
light_objs = []
for o in [o for o in objs if o.name.startswith("AttachLight")]:
    objs.remove(o)
if LIGHTS and pts:
    le = [o for o in objs if o.type == "EMPTY" and re.match(r"^light([ ._-]?\d+)?$", o.name, re.I)]
    if le:
        lp = (shift @ le[0].matrix_world).translation
        where = "from your Light empty"
    else:
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        lp = (cx, cy, lo[2] - 2) if MOUNT == "ceiling" else (cx, cy, hi[2] - 0.15 * (hi[2] - lo[2]))
        where = "under the fixture" if MOUNT == "ceiling" else "near the top"
    al = objs.new("AttachLight", None)
    bpy.context.scene.collection.objects.link(al)
    al.location = tuple(lp)
    light_objs.append(al)
    log(f"light: at {lp[0]:.1f}, {lp[1]:.1f}, {lp[2]:.1f} ({where}; add an empty named Light to place it)")

anim_objs = []
if GLOW_DUPS:
    glowing = [n for n in wanted if str(wanted[n][0]).lower().endswith("_glow.bgsm")]
    if glowing:
        import json
        gnode = objs.new("GlowOn", None)
        bpy.context.scene.collection.objects.link(gnode)
        gnode.parent = root
        gnode.matrix_world = root.matrix_world.copy()
        for n in glowing:
            o = objs[n]
            mw = o.matrix_world.copy()
            o.parent = gnode
            o.matrix_world = mw
            # just over the plain part, so the two don't flicker through each other
            me = o.data
            size = max(o.dimensions) or 1.0
            push = 0.002 * size / max(max(o.scale), 1e-6)
            for v in me.vertices:
                v.co = v.co + v.normal * push
        for seq in ("On", "Off", "UnpoweredOn", "UnpoweredOff"):
            act = bpy.data.actions.new(seq)
            act["pynController"] = "NiControllerSequence"
            act.use_fake_user = True
            act.use_frame_range = True
            act.frame_start, act.frame_end = 1, 2
            for mk, fr in (("start", 1), ("end", 2)):
                act.pose_markers.new(mk).frame = fr
            if not gnode.animation_data:
                gnode.animation_data_create()
            gnode.animation_data.action = act
            gnode.hide_viewport = seq != "On"
            gnode.keyframe_insert("hide_viewport", frame=1)
            gnode.keyframe_insert("hide_viewport", frame=1.8)
            for lay in act.layers:
                for st in lay.strips:
                    for cb in st.channelbags:
                        for fc in cb.fcurves:
                            for kp in fc.keyframe_points:
                                kp.interpolation = "CONSTANT"
            sl = json.loads(gnode.get("pynActionSlots", "{}"))
            sl[seq] = gnode.animation_data.action_slot.name_display
            gnode["pynActionSlots"] = json.dumps(sl)
        gnode.animation_data.action = bpy.data.actions["On"]     # rest state: visible
        gnode.hide_viewport = False
        bg = objs.new("BSBehaviorGraphExtraData:BGED", None)
        bpy.context.scene.collection.objects.link(bg)
        bg.parent = root
        if have_pyn:
            bg.pyn_bsbehavior.name = "BGED"
            bg.pyn_bsbehavior.value = "GenericBehaviors\\WorkshopNoTransitions\\WorkshopNoTransitions.hkx"
            if "ANIMATED" not in bsx.pyn_bsxflags.value:
                bsx.pyn_bsxflags.value = "ANIMATED | " + bsx.pyn_bsxflags.value
        anim_objs = [gnode, bg]
        log(f"powered glow: {', '.join(glowing)} lights up only while the light is on "
            "(On/Off/UnpoweredOn/UnpoweredOff animations, as vanilla workshop lights; BSXFlags + ANIMATED)")

# ------------------------------------------------------------------ switch animations
# As the vanilla switch box (PowerSwitchbox01.nif): behaviour graph Workshop.hkx and 12 named
# animations. The moving part sits in a node, SwitchPivot, turned by Switch angle around X when
# off. Text keys play the vanilla switch sounds at SoundNode and tell the graph when it's done.
SEQ_NAMES = []
if SWITCHES and not errors:
    import json
    mov = [n for n in wanted if objs[n].get("forge_moving")]
    if not mov:
        fail("switch: the moving part isn't among the Meshes (add it to the Meshes table)")
    else:
        mv = [objs[n].matrix_world @ v.co for n in mov for v in objs[n].data.vertices]
        piv = tuple((min(v[i] for v in mv) + max(v[i] for v in mv)) / 2 for i in range(3))
        try:
            ang = math.radians(float(SWITCHES[0].get("switch_angle") or 30))
        except (TypeError, ValueError):
            fail(f"switch angle '{SWITCHES[0].get('switch_angle')}' isn't a number")
            ang = math.radians(30)
        pnode = objs.new("SwitchPivot", None)
        bpy.context.scene.collection.objects.link(pnode)
        pnode.parent = root
        pnode.location = piv
        pnode.rotation_mode = "XYZ"
        bpy.context.view_layer.update()
        for n in mov:                           # the part's own transform stays identity: its vertices
            o = objs[n]                         # move so the pivot is its origin
            o.data.transform(Matrix.Translation(tuple(-c for c in piv)) @ o.matrix_world)
            o.parent = pnode
            o.matrix_parent_inverse = Matrix.Identity(4)
            o.matrix_basis = Matrix.Identity(4)
        snode = objs.new("SoundNode", None)
        bpy.context.scene.collection.objects.link(snode)
        snode.parent = root
        snode.location = piv
        ON, OFF = 0.0, ang
        MOVE, DONE = 7, 10                      # frames (30 a second): flips in 0.2 s
        SEQS = {   # name: (rotation keys [(frame, angle)], markers [(name, frame)], last frame)
            "On": ([(1, ON), (3, ON)], [], 3),
            "Off": ([(1, OFF), (3, OFF)], [], 3),
            "UnpoweredOn": ([(1, ON), (3, ON)], [], 3),
            "UnpoweredOff": ([(1, OFF), (3, OFF)], [], 3),
        }
        for pre in ("", "Unpowered"):
            SEQS[pre + "TurningOff"] = ([(1, ON), (MOVE, OFF), (DONE, OFF)],
                                        [("SoundPlayAt.OBJSwitchPowerAOff.SoundNode", 1), ("IsOff", MOVE),
                                         ("TransitionComplete", DONE)], DONE)
            SEQS[pre + "TurningOn"] = ([(1, OFF), (MOVE, ON), (DONE, ON)],
                                       [("SoundPlayAt.OBJSwitchPowerAOn.SoundNode", 1), ("IsOn", MOVE),
                                        ("TransitionComplete", DONE)], DONE)
        for st in ("On", "Off"):
            for pw in ("PoweringUp", "PoweringDown"):
                a = ON if st == "On" else OFF
                SEQS[pw + st] = ([(1, a), (8, a)], [("TransitionComplete", 8)], 8)
        pnode.animation_data_create()
        slots = {}
        for seq, (keys, marks, last) in SEQS.items():
            act = bpy.data.actions.new(seq)
            act["pynController"] = "NiControllerSequence"
            act.use_fake_user = True
            act.use_frame_range = True
            act.frame_start, act.frame_end = 1, last
            act.pose_markers.new("start").frame = 1
            for mk, fr in marks:
                act.pose_markers.new(mk).frame = fr
            act.pose_markers.new("end").frame = last
            pnode.animation_data.action = act
            for fr, a in keys:
                pnode.rotation_euler = (a, 0.0, 0.0)
                pnode.location = piv
                pnode.keyframe_insert("rotation_euler", frame=fr)
                pnode.keyframe_insert("location", frame=fr)
            slots[seq] = pnode.animation_data.action_slot.name_display
            SEQ_NAMES.append(seq)
        pnode["pynActionSlots"] = json.dumps(slots)
        pnode.animation_data.action = bpy.data.actions["On"]
        pnode.rotation_euler = (ON, 0.0, 0.0)
        bpy.context.scene.frame_set(1)
        bpy.context.view_layer.update()
        bg = objs.new("BSBehaviorGraphExtraData:BGED", None)
        bpy.context.scene.collection.objects.link(bg)
        bg.parent = root
        if have_pyn:
            bg.pyn_bsbehavior.name = "BGED"
            bg.pyn_bsbehavior.value = "GenericBehaviors\\Workshop\\Workshop.hkx"
            if "ANIMATED" not in bsx.pyn_bsxflags.value:
                bsx.pyn_bsxflags.value = "ANIMATED | " + bsx.pyn_bsxflags.value
        # where wires attach (as the vanilla box: near the top, close to the wall) and how it sits on walls
        top = max(p[2] for p in pts)
        cps = []
        for nm, loc in (("P-WS-Snap", (0.0, lo[1] * 0.2, top - 0.12 * (top - lo[2]))),
                        ("P-WS-Autoplace", (0.0, 0.0, 0.0))):
            cp = objs.new("BSConnectPointParents::" + nm, None)
            bpy.context.scene.collection.objects.link(cp)
            cp.parent = None                 # parent "" = the root, as vanilla (a parent named
                                             # "<root>:ROOT" is a node the game can't find: no snapping)
            cp.location = loc
            cp["pynEditorMarker"] = False
            cps.append(cp)
        anim_objs += [pnode, snode, bg] + cps
        log(f"switch: {', '.join(mov)} turns {math.degrees(ang):.0f} deg around X at "
            f"{piv[0]:.1f}, {piv[1]:.1f}, {piv[2]:.1f} when off; {len(SEQS)} animations as the vanilla "
            "switch box (Workshop.hkx); wires attach at the top")

# ------------------------------------------------------------------ door animations
DOOR_REST = {}                                 # node name -> its rest location, for the check


def door_node(i, shp, piv):
    """node Door0i at piv holding the shapes shp (identity transforms in it: the vertices move)"""
    node = objs.new(f"Door{i:02d}", None)
    bpy.context.scene.collection.objects.link(node)
    node.parent = root
    node.location = piv
    node.rotation_mode = "XYZ"
    for n in shp:
        o = objs[n]
        o.data.transform(Matrix.Translation(tuple(-c for c in piv)) @ o.matrix_world)
        o.parent = node
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_basis = Matrix.Identity(4)
    DOOR_REST[node.name] = piv
    node.animation_data_create()
    return node


def _fcurves(act, slot):
    """the F-curves of one slot of an action (Blender 4.4+ layered actions, or the older kind)"""
    try:
        return [fc for l_ in act.layers for st in l_.strips for cb in st.channelbags
                if cb.slot == slot for fc in cb.fcurves]
    except AttributeError:
        return list(act.fcurves)


def door_keys(node, opening, nframes, closing=None, nclose=None):
    """Open (the keys in `opening`: [(frame, loc, rot)]) and Close (`closing`, or Open backwards) on
    the node, in actions shared by all the door nodes, each node its own slot. Rest pose: closed."""
    import json
    slots = {}
    if closing is None:
        closing, nclose = [(nframes + 1 - f, loc, rot) for f, loc, rot in opening], nframes
    for seq, keys, nf in (("Open", opening, nframes), ("Close", closing, nclose or nframes)):
        act = bpy.data.actions.get(seq)
        if act is None:
            act = bpy.data.actions.new(seq)
            act["pynController"] = "NiControllerSequence"
            act.use_fake_user = True
            act.use_frame_range = True
            act.frame_start, act.frame_end = 1, nf
            act.pose_markers.new("start").frame = 1
            act.pose_markers.new("end").frame = nf
        node.animation_data.action = act
        mine = next((sl for sl in act.slots if sl.name_display == node.name), None)
        if mine is None:
            mine = act.slots.new(id_type="OBJECT", name=node.name)
        node.animation_data.action_slot = mine
        for fr, loc, rot in sorted(keys, key=lambda k: k[0]):
            node.location, node.rotation_euler = loc, rot
            node.keyframe_insert("location", frame=fr)
            node.keyframe_insert("rotation_euler", frame=fr)
        slots[seq] = node.animation_data.action_slot.name_display
        if len(keys) > 2:                       # many keys along a path: straight between them
            for fc in _fcurves(act, node.animation_data.action_slot):
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
    node["pynActionSlots"] = json.dumps(slots)
    node.animation_data.action = bpy.data.actions["Open"]     # frame 1 of Open = closed: rest pose
    node.animation_data.action_slot = next(sl for sl in bpy.data.actions["Open"].slots
                                           if sl.name_display == node.name)
    node.location, node.rotation_euler = DOOR_REST[node.name], (0.0, 0.0, 0.0)
    anim_objs.append(node)


def door_collision(lc, node, piv, baked=False):
    """the collision lc, in the node's space, following the node (as vanilla door collisions)"""
    if not baked:
        bake_transform(lc)
    lc.data.transform(Matrix.Translation(tuple(-c for c in piv)))
    lc.matrix_world = Matrix.Translation(piv)
    lc["pynRigidBody"] = "bhkPhysicsSystem"
    lc["pynCollisionBlockname"] = "bhkNPCollisionObject"
    lc["pynCollisionShapeType"] = "compressed_mesh"
    lc["pynCollisionBodyID"] = 0
    if lc.rigid_body is None:
        if bpy.context.scene.rigidbody_world is None:
            bpy.ops.rigidbody.world_add()
        with bpy.context.temp_override(object=lc, active_object=lc, selected_objects=[lc]):
            bpy.ops.rigidbody.object_add(type="PASSIVE")
    # as the vanilla door's (Workshop_MetalMeshDoorSm01): a keyframed body (moved by the animation)
    # on the animated-static layer (2), its collision object synced to the node each update. A
    # plain static body there left the door's collision behind and the door didn't open in game.
    lc.rigid_body.type = "ACTIVE"
    lc.rigid_body.collision_shape = "MESH"
    lc.rigid_body.kinematic = True
    try:
        lc.pyn_fo4phys.filter_hex = "2"
        lc.pyn_fo4phys.material_hex = "00ff003f003fcd3e01024c3deeff7f7f"
        lc.pyn_collisionobj.flags = "SYNC_ON_UPDATE"
    except AttributeError:
        fail("this PyNifly can't set a door's collision as animated (update PyNifly)")
    c = lc.constraints.new("COPY_TRANSFORMS")
    c.name = "bhkCollisionConstraint"
    c.target = node


def by_height(o, z0, h, n):
    """face indices of o per horizontal band of height h from z0 (n bands), by face centre"""
    bands = [set() for _ in range(n)]
    mw = o.matrix_world
    for poly in o.data.polygons:
        cz = (mw @ poly.center).z
        bands[min(n - 1, max(0, int((cz - z0) / h)))].add(poly.index)
    return bands


if DOORS and LEAVES and not errors:
    dob = DOORS[0]
    motion = str(dob.get("door_motion", "swing") or "swing").lower()
    if motion not in ("swing", "slide", "lift", "garage", "animated"):
        fail(f"door motion '{motion}': use swing, slide, lift, garage or animated")
        motion = "swing"
    try:
        ang = math.radians(float(dob.get("open_angle") or 90))
    except (TypeError, ValueError):
        fail(f"open angle '{dob.get('open_angle')}' isn't a number")
        ang = math.radians(90)
    hinge1 = str(dob.get("hinge", "left") or "left").lower()
    OPEN_F = 25                                # frames (30 a second): opens in 0.8 s
    new_cols = []
    if motion == "garage":
        # As the vanilla garage door (DoorGarageDeco01.nif): horizontal panels that roll up, round a
        # curved track at the top of the opening and slide back flat under the ceiling, into the
        # building (+Y: away from you in Blender's Front view). Each panel: its own node, keyed along
        # the track; its collision moves with it.
        OPEN_F = 41                            # 1.3 s, as vanilla
        if len(LEAVES) == 1:                   # one part: cut it into panels
            shp = [n for n in wanted if objs[n].get("forge_moving") == 1]
            vv = [objs[n].matrix_world @ v.co for n in shp for v in objs[n].data.vertices]
            if not vv:
                fail("garage door: the door has no shapes in the Meshes table")
                shp = []
        else:
            shp = []
        panels = []                            # [(shape names, collision or None)], bottom first
        if shp:
            z0, z1 = min(v.z for v in vv), max(v.z for v in vv)
            try:
                npan = int(dob.get("panels") or 0)
            except (TypeError, ValueError):
                fail(f"garage door: panels '{dob.get('panels')}' isn't a whole number")
                npan = 0
            if npan <= 0:                      # vanilla panels are 48 units (0.7 m) tall
                npan = max(2, round((z1 - z0) / 48))
            ph = (z1 - z0) / npan
            panels = [([], None) for _ in range(npan)]
            for n in shp:
                o = objs[n]
                info, key = wanted.pop(n), same.pop(n, None)
                for k, keep in enumerate(by_height(o, z0, ph, npan)):
                    if not keep:
                        continue
                    piece = keep_faces(o, keep, f"{n}_panel{k + 1}")
                    piece.parent = root
                    piece.matrix_parent_inverse = Matrix.Identity(4)
                    piece["forge_moving"] = k + 1
                    wanted[piece.name] = info
                    if key is not None:
                        same[piece.name] = key
                    panels[k][0].append(piece.name)
                objs.remove(o)
            lc = LEAF_COLS.pop(1, None)
            if lc is not None:
                bake_transform(lc)
                lc.name = f"{ROOT}_DoorWhole_Collision"
                for k, keep in enumerate(by_height(lc, z0, ph, npan)):
                    if keep and panels[k][0]:
                        pc = keep_faces(lc, keep, f"{ROOT}_Door{k + 1:02d}_Collision")
                        panels[k] = (panels[k][0], pc)
                        LEAF_COLS[k + 1] = pc
                objs.remove(lc)
            panels = [p for p in panels if p[0]]
            log(f"garage door: cut into {len(panels)} panels of {ph / 70:.2f} m"
                + ("" if dob.get("panels") else " (set Panels to change)"))
        elif len(LEAVES) > 1:                  # the panels named: Moving part with ';' between them
            for i in range(1, len(LEAVES) + 1):
                ps = [n for n in wanted if objs[n].get("forge_moving") == i]
                if not ps:
                    fail(f"garage door panel {i} ({', '.join(sorted(LEAVES[i - 1]))}) has no shapes")
                    continue
                panels.append((ps, LEAF_COLS.get(i)))
            panels.sort(key=lambda p: min((objs[n].matrix_world @ v.co).z
                                          for n in p[0] for v in objs[n].data.vertices))
            LEAF_COLS = {i: p[1] for i, p in enumerate(panels, 1) if p[1] is not None}
        if panels:
            allv = [objs[n].matrix_world @ v.co for p in panels for n in p[0] for v in objs[n].data.vertices]
            H = max(v.z for v in allv)                         # top of the opening: the track bends here
            Z0 = min(v.z for v in allv)
            YC = (min(v.y for v in allv) + max(v.y for v in allv)) / 2
            XC = (min(v.x for v in allv) + max(v.x for v in allv)) / 2
            pan_h = (H - Z0) / len(panels)
            R = pan_h                                          # the track's bend, as vanilla
            TRAVEL = H - Z0                                    # the bottom edge rises to the top

            def track(s):
                """(y, z) of the point at distance s along the track (s = z up the opening)"""
                if s <= H:
                    return YC, s
                q, arc = s - H, math.pi / 2 * R
                if q <= arc:
                    f = q / R
                    return YC + R * (1 - math.cos(f)), H + R * math.sin(f)
                return YC + R + (q - arc), H + R

            def chord_end(sb, h):
                """the s whose point is h away from the point at sb (the panel's top edge)"""
                yb, zb = track(sb)
                a_, b_ = sb, sb + 2 * h
                for _ in range(40):
                    m_ = (a_ + b_) / 2
                    ym, zm = track(m_)
                    if math.hypot(ym - yb, zm - zb) < h:
                        a_ = m_
                    else:
                        b_ = m_
                return (a_ + b_) / 2

            for i, (ps, pc) in enumerate(panels, 1):
                pv = [objs[n].matrix_world @ v.co for n in ps for v in objs[n].data.vertices]
                b0, t0 = min(v.z for v in pv), max(v.z for v in pv)
                h = max(t0 - b0, 1.0)
                piv = (XC, YC, b0)
                node = door_node(i, ps, piv)
                keys = []
                for fr in range(1, OPEN_F + 1, 2):
                    u = (fr - 1) / (OPEN_F - 1)
                    u = u * u * (3 - 2 * u)                    # eases in and out
                    sb = b0 + u * TRAVEL
                    yb, zb = track(sb)
                    yt, zt = track(chord_end(sb, h))
                    keys.append((fr, (XC, yb, zb), (-math.atan2(yt - yb, zt - zb), 0.0, 0.0)))
                door_keys(node, keys, OPEN_F)
                if pc is not None:
                    door_collision(pc, node, piv, baked=True)
                    new_cols.append(pc)
                log(f"garage door panel {i} ({len(ps)} shape(s), {b0 / 70:.2f}-{t0 / 70:.2f} m up): rolls "
                    "up and back along the track" + ("; its collision moves with it" if pc else "; no collision"))
            log(f"garage door: the track bends at the top of the opening ({H / 70:.2f} m) and runs back "
                f"{(TRAVEL - pan_h) / 70:.2f} m under the ceiling, {(H + R) / 70:.2f} m up")
    if motion == "animated" and ANIM is not None:
        # the blend's own animation: each moving part its own node, keyed at every game frame with
        # where the animation puts it (in the nif's space: scaled and moved as the model)
        sh_inv = shift.inverted()
        for i, names in enumerate(LEAVES, 1):
            n0 = next(iter(names))
            shp = [n for n in wanted if objs[n].get("forge_moving") == i]
            if not shp:
                fail(f"door part {n0} has no shapes in the Meshes table")
                continue
            pv = [objs[n].matrix_world @ v.co for n in shp for v in objs[n].data.vertices]
            piv = tuple((min(v[k] for v in pv) + max(v[k] for v in pv)) / 2 for k in range(3))
            node = door_node(i, shp, piv)
            base = ANIM["rest"][n0].inverted() @ sh_inv @ Matrix.Translation(piv)

            def keys_of(samples):
                out, prev = [], None
                for k, sm in enumerate(samples, 1):
                    w = shift @ sm[n0] @ base
                    e = w.to_euler("XYZ", prev) if prev is not None else w.to_euler("XYZ")
                    prev = e
                    out.append((k, tuple(w.translation), tuple(e)))
                return out

            op = keys_of(ANIM["open"])
            cl = keys_of(ANIM["close"]) if ANIM["close"] else None
            door_keys(node, op, len(op), cl, len(cl) if cl else None)
            lc = LEAF_COLS.get(i)
            if lc is not None:
                door_collision(lc, node, piv)
                new_cols.append(lc)
            log(f"door part {i} ({n0}): moves as in the blend's animation"
                + ("; its collision moves with it" if lc is not None else "; no collision"))
    for i, names in enumerate(LEAVES if motion not in ("garage", "animated") else [], 1):
        shp = [n for n in wanted if objs[n].get("forge_moving") == i]
        if not shp:
            fail(f"door leaf {i} ({', '.join(sorted(names))}) has no shapes in the Meshes table")
            continue
        vv = [objs[n].matrix_world @ v.co for n in shp for v in objs[n].data.vertices]
        x0, x1 = min(v.x for v in vv), max(v.x for v in vv)
        y0, y1 = min(v.y for v in vv), max(v.y for v in vv)
        z0, z1 = min(v.z for v in vv), max(v.z for v in vv)
        # which side: a single leaf as set (Hinge), several: each on its own outer side
        left = (hinge1 != "right") if len(LEAVES) == 1 else ((x0 + x1) / 2 <= 0)
        if motion == "swing":
            piv = (x0 if left else x1, (y0 + y1) / 2, z0)
            open_rot, open_loc = (0.0, 0.0, ang if left else -ang), (0.0, 0.0, 0.0)
            how = f"swings {math.degrees(ang):.0f} deg on its {'left' if left else 'right'} edge"
        elif motion == "slide":
            piv = ((x0 + x1) / 2, (y0 + y1) / 2, z0)
            open_rot, open_loc = (0.0, 0.0, 0.0), (-(x1 - x0) if left else (x1 - x0), 0.0, 0.0)
            how = f"slides {(x1 - x0) / 70:.2f} m to the {'left' if left else 'right'}"
        else:
            piv = ((x0 + x1) / 2, (y0 + y1) / 2, z0)
            open_rot, open_loc = (0.0, 0.0, 0.0), (0.0, 0.0, 0.95 * (z1 - z0))
            how = f"lifts {0.95 * (z1 - z0) / 70:.2f} m"
        node = door_node(i, shp, piv)
        opened = tuple(piv[k] + open_loc[k] for k in range(3))
        door_keys(node, [(1, piv, (0.0, 0.0, 0.0)), (OPEN_F, opened, open_rot)], OPEN_F)
        lc = LEAF_COLS.get(i)
        if lc is not None:
            door_collision(lc, node, piv)
            new_cols.append(lc)
        log(f"door leaf {i} ({', '.join(shp)}): {how}; Open / Close animations"
            + ("; its collision moves with it" if lc is not None else "; no collision"))
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    # workshop snapping as the vanilla door: P-Door-Dif on the hinge-side edge, P-WS-Rotation centre
    if pts:
        mid = (lo[2] + hi[2]) / 2
        cps = [("P-WS-Rotation", (0.0, 0.0, mid), math.pi / 2)]
        _wide = motion == "garage" or (motion == "animated" and _garage)
        try:                                    # for the plugin: a wide one gets garage door sounds
            import json as _json
            os.makedirs(os.path.join(BUILD, "_work"), exist_ok=True)
            with open(os.path.join(BUILD, "_work", "forge_door.json"), "w") as _f:
                _json.dump({"garage": bool(_wide)}, _f)
        except OSError:
            pass
        if not _wide:                           # a garage door doesn't fit a door frame
            # exactly where vanilla doors have it (Workshop_MetalMeshDoorSm01: 96 x 168, its hinge
            # edge at x -48, 4 units in front of the door's middle, half way up), so it snaps into
            # vanilla doorways the same way: bottom on the floor, centred in the opening
            cps.insert(0, ("P-Door-Dif", (-48.0, -4.04, 84.0), math.pi / 2))
            if hi[0] - lo[0] > 98:
                log(f"!! warning: the door is {(hi[0] - lo[0]) / 70:.2f} m wide; vanilla doorways take "
                    "1.37 m (96 units): it will stick out of the frame. Lower Door height, or make it narrower")
        # vanilla doors and doorways (PaintedWoodDoor01, JunkWallDoor01A, ShackWallOuterCap01Door01)
        # hang every snapping point on a node named WorkshopConnectPoints at the origin; only the
        # P-WS-* helper points hang on the root (parent "")
        wcp = objs.new("WorkshopConnectPoints", None)
        bpy.context.scene.collection.objects.link(wcp)
        wcp.parent = root
        wcp.matrix_parent_inverse = Matrix.Identity(4)
        wcp.matrix_basis = Matrix.Identity(4)
        anim_objs.append(wcp)
        for nm, loc, rz in cps:
            cp = objs.new("BSConnectPointParents::" + nm, None)
            bpy.context.scene.collection.objects.link(cp)
            # parent "" = the root, as vanilla (a parent named "<root>:ROOT" is a node the game
            # can't find); snapping points on WorkshopConnectPoints
            cp.parent = None if nm.startswith("P-WS-") else wcp
            cp.matrix_parent_inverse = Matrix.Identity(4)
            cp.location = loc
            cp.rotation_euler = (0.0, 0.0, rz)
            cp["pynEditorMarker"] = False
            anim_objs.append(cp)
    if have_pyn:
        for fl in ("ANIMATED", "COMPLEX"):
            if fl not in bsx.pyn_bsxflags.value:
                bsx.pyn_bsxflags.value = fl + " | " + bsx.pyn_bsxflags.value
    anim_objs += new_cols
    SEQ_NAMES += ["Open", "Close"]

BSX_WANT = bsx.pyn_bsxflags.value if have_pyn else nif.get("bsx", "HAVOC | ARTICULATED")
export = [root, bsx] + [objs[n] for n in wanted] + ([col] if col else []) + marker_objs + light_objs + anim_objs + boat_objs
# Everything exported goes straight into the scene, visible: PyNifly skips hidden objects, and
# parts of your model can sit in hidden or excluded collections (your blend isn't changed).
for o in export:
    for c in list(o.users_collection):
        c.objects.unlink(o)
    bpy.context.scene.collection.objects.link(o)
    o.hide_viewport = False
    o.hide_set(False)
    o.select_set(True)
bpy.context.view_layer.objects.active = root
log("exporting", OUT)
if os.path.isfile(OUT):
    os.remove(OUT)                     # so a stale file can't pass for a fresh export
try:
    res = bpy.ops.export_scene.pynifly(filepath=OUT, target_game="FO4", check_existing=False)
except RuntimeError as e:
    sys.exit(f"[nif] !! export failed: {e}")
# PyNifly can return an empty result even when it worked: judge by the file it wrote
if not os.path.isfile(OUT) or os.path.getsize(OUT) == 0:
    sys.exit(f"[nif] !! export failed ({res}): no nif was written; see the messages above")


def write_alpha(path):
    """PyNifly writes a shape's alpha property only from its own shader nodes, never from the
    material's NiAlphaProperty settings: write it into the nif here, for the glass and any shape
    with alpha_flags. Without it the game draws a blended material as nothing at all"""
    todo = {n: (int(af), int(same.get(n, (0, 0, 128))[2])) for n, (_b, af) in wanted.items() if af}
    if not todo:
        return
    try:
        from io_scene_nifly.pyn.pynifly import NifFile
    except ImportError:
        from pyn.pynifly import NifFile
    nif = NifFile(path)
    done = 0
    for shape in nif.shapes:
        if shape.name in todo:
            flags, thr = todo[shape.name]
            shape.has_alpha_property = True
            shape.alpha_property.properties.flags = flags
            shape.alpha_property.properties.threshold = thr
            shape.save_alpha_property()
            done += 1
    nif.save()
    log(f"alpha property written on {done} shape(s) ({', '.join(sorted(todo))[:200]})")
    if done < len(todo):
        log(f"!! warning: {len(todo) - done} shape(s) with alpha not found in the nif")


write_alpha(OUT)
# the glass materials, for the Materials step (writes their .bgem) and Package (packs them)
os.makedirs(os.path.join(BUILD, "_work"), exist_ok=True)
with open(os.path.join(BUILD, "_work", "forge_glass.json"), "w") as _f:
    json.dump(GLASS_MATS, _f, indent=1)

# ------------------------------------------------------------------ the bobbing copy
if os.path.isfile(OUT_BOB):
    os.remove(OUT_BOB)                     # stale, or Bob was turned off
if BOB:
    _boatrows = [ob for ob in cfg.get("plugin", {}).get("objects", [])
                 if ob.get("type") == "boat" and str(ob.get("model", "")).replace("/", "\\").lower()
                 in (_mkey, BOB_OUTPUT.replace("/", "\\").lower())]
    if _boatrows:
        log("!! warning: Bob is for boats that sit still (statics); a drivable boat floats by itself in "
            "Fusion Vehicles, so don't give it the _bob model")
    h_m = float(nif.get("bob_height") or 0.03)          # metres up and down from the middle
    tilt = float(nif.get("bob_roll") or 1.5)             # degrees of roll; pitch is 2/3 of it
    per = max(1.0, float(nif.get("bob_period") or 5.0))  # seconds for one rise and fall
    _pts = [tuple(v.co) for n in wanted for v in objs[n].data.vertices]
    _lo = [min(p[i] for p in _pts) for i in range(3)]
    _hi = [max(p[i] for p in _pts) for i in range(3)]
    # it rocks about a point near the waterline, as a boat does, not about its keel
    piv = ((_lo[0] + _hi[0]) / 2, (_lo[1] + _hi[1]) / 2, _lo[2] + 0.15 * (_hi[2] - _lo[2]))
    old = objs.get("Bob")
    if old is not None:
        objs.remove(old)
    bob = objs.new("Bob", None)
    bpy.context.scene.collection.objects.link(bob)
    bob.parent = root
    bob.location = piv
    for n in wanted:
        o = objs[n]
        if o.parent not in (None, root):
            continue                       # under a moving node of its own: leave it there
        o.data.transform(Matrix.Translation(tuple(-c for c in piv)) @ o.matrix_world)
        o.parent = bob
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_basis = Matrix.Identity(4)
    sc = bpy.context.scene
    fps = sc.render.fps / (sc.render.fps_base or 1.0)
    # rise and fall, roll and pitch on different beats (6, 5 and 7 in one loop), so the motion
    # doesn't repeat in an obvious way; the loop joins up seamlessly
    loop = 6 * per
    heave, roll, pitch = h_m * 70, math.radians(tilt), math.radians(tilt) * 2 / 3
    steps = int(loop * 4)
    for i in range(steps + 1):
        t = loop * i / steps
        bob.location = (piv[0], piv[1], piv[2] + heave * math.sin(2 * math.pi * 6 * t / loop))
        bob.rotation_euler = (pitch * math.sin(2 * math.pi * 7 * t / loop + 1.1),
                              roll * math.sin(2 * math.pi * 5 * t / loop + 0.4), 0.0)
        f = 1 + t * fps
        bob.keyframe_insert("location", frame=f)
        bob.keyframe_insert("rotation_euler", frame=f)
    bob.animation_data.action.use_cyclic = True
    if have_pyn and "ANIMATED" not in bsx.pyn_bsxflags.value:
        bsx.pyn_bsxflags.value = "ANIMATED | " + bsx.pyn_bsxflags.value
    bob.select_set(True)
    try:
        bpy.ops.export_scene.pynifly(filepath=OUT_BOB, target_game="FO4", check_existing=False)
    except RuntimeError as e:
        sys.exit(f"[nif] !! export of the bobbing copy failed: {e}")
    if not os.path.isfile(OUT_BOB) or os.path.getsize(OUT_BOB) == 0:
        sys.exit("[nif] !! export of the bobbing copy failed: no nif was written")
    write_alpha(OUT_BOB)
    log(f"bob: {BOB_OUTPUT} rises and falls {h_m * 100:.0f} cm, rolls {tilt:g} deg and pitches "
        f"{tilt * 2 / 3:.1f} deg, about every {per:g} s; give it to the objects that should bob "
        "(Mesh), the others keep the still one")

# ------------------------------------------------------------------ check by re-importing
log("checking the exported nif")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
for a in list(bpy.data.actions):          # so only what's really in the nif counts below
    bpy.data.actions.remove(a)
bpy.ops.import_scene.pynifly(filepath=OUT)
objs = bpy.data.objects
roots = [o for o in objs if o.get("pynRoot")]
if len(roots) != 1:
    fail(f"expected 1 root node, found {len(roots)}: {[o.name for o in roots]}")
elif roots[0].get("pynNodeName") != ROOT:
    fail(f"root is '{roots[0].get('pynNodeName')}', expected '{ROOT}' (extra Scene Root?)")
b = objs.get("BSXFlags:BSX")
if b is None:
    fail("no BSXFlags")
elif set(b.pyn_bsxflags.value.replace(" ", "").split("|")) != set(BSX_WANT.replace(" ", "").split("|")):
    fail(f"BSXFlags is '{b.pyn_bsxflags.value}'")
if anim_objs:
    seqs = sorted(a.name for a in bpy.data.actions if a.get("pynController") == "NiControllerSequence")
    need = set(SEQ_NAMES) if SEQ_NAMES else {"On", "Off", "UnpoweredOn", "UnpoweredOff"}
    if GLOW_DUPS:
        need |= {"On", "Off", "UnpoweredOn", "UnpoweredOff"}
    if not need <= set(seqs):
        fail(f"power animations missing from the nif (found {seqs})")
    else:
        log("animations in the nif: " + ", ".join(seqs))
for name, (bgsm, alpha) in wanted.items():
    o = objs.get(name)
    if o is None or not o.data.materials:
        fail(f"shape {name} missing after export (see PyNifly's warnings above for why)")
        continue
    if len(o.data.vertices) > 65535:
        fail(f"{name}: {len(o.data.vertices)} vertices in the nif; the game can't show more than 65535 "
             "in one shape (it would come out as a crumpled mess)")
    m = o.data.materials[0]
    got = m.get("BSLSP_Shader_Name", "")
    if got.lower() != bgsm.lower():
        fail(f"{name}: material '{got}', expected '{bgsm}'")
    # Shader flags and alpha are NOT checked here: when a shape names a .bgsm, PyNifly's import
    # shows the BGSM's settings (read from your Data folder), not the nif's. In Fallout 4 the
    # BGSM is what the game uses for those, so the materials stage sets and checks them.
# the nif's real size must match what we meant to export (switch part in its rest pose: On)
for _dn, _loc in DOOR_REST.items():           # doors: closed
    _d = objs.get(_dn)
    if _d is None:
        fail(f"door node {_dn} missing after export")
        continue
    if _d.animation_data:
        _d.animation_data.action = None
    _d.location, _d.rotation_euler = _loc, (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
_pv = objs.get("SwitchPivot")
if _pv is not None:
    if _pv.animation_data:
        _pv.animation_data.action = None
    _pv.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()
got = [objs[n].matrix_world @ v.co for n in wanted if objs.get(n) is not None for v in objs[n].data.vertices]
if got and pts:
    glo = [min(p[i] for p in got) for i in range(3)]
    ghi = [max(p[i] for p in got) for i in range(3)]
    for i, axis in enumerate("XYZ"):
        tol = max(2.0, 0.02 * (hi[i] - lo[i]))
        if abs(glo[i] - lo[i]) > tol or abs(ghi[i] - hi[i]) > tol:
            fail(f"size in the nif is wrong on {axis}: {glo[i]:.0f}..{ghi[i]:.0f}, expected {lo[i]}..{hi[i]}")
    if not errors:
        log("size in the nif matches")
if markers:
    fms = [o for o in objs if o.name.startswith("BSFurnitureMarkerNode")]
    if len(fms) != len(markers):
        fail(f"furniture: {len(fms)} seat marker(s) in the nif, expected {len(markers)}")
    else:
        log(f"furniture markers in the nif: {len(fms)}")
if DOOR_REST and LEAF_COLS:
    _lc = [o for o in objs if o.get("pynRigidBody") and any(
        con.type == "COPY_TRANSFORMS" and getattr(con, "target", None) is not None
        and con.target.name in DOOR_REST for con in o.constraints)]
    if len(_lc) < len(LEAF_COLS):
        fail(f"door: {len(_lc)} leaf collision(s) moving with the doors in the nif, expected {len(LEAF_COLS)}")
    else:
        log(f"door collisions in the nif, moving with the doors: {len(_lc)}")
    for o in _lc:
        rb, gp, go = o.rigid_body, getattr(o, "pyn_fo4phys", None), getattr(o, "pyn_collisionobj", None)
        got = (rb.type if rb else None, rb.kinematic if rb else None,
               gp.filter_hex if gp else None, go.flags if go else None)
        if got[:3] != ("ACTIVE", True, "2") or "SYNC_ON_UPDATE" not in str(got[3]):
            fail(f"door collision {o.name}: {got}, expected animated (ACTIVE, keyframed, layer 2, "
                 "SYNC_ON_UPDATE) as vanilla doors")
if BOATS:
    try:
        with open(os.path.join(BUILD, "_work", "forge_boat.json")) as _f:
            _ci = json.load(_f).get(mkey, {})
    except (OSError, ValueError):
        _ci = {}
    _wn = [w["node"] for w in _ci.get("wheels", [])] if CAR or HELI else ["BoatWheelFL", "BoatWheelFR", "BoatWheelRL", "BoatWheelRR"]
    _miss = [n for n in _wn if objs.get(n) is None
             or (CAR and not [c for c in objs[n].children if c.type == "MESH"])]
    if _miss:
        fail(f"{VK}: {', '.join(_miss)} missing from the nif")
    _bc = [o for o in objs if o.get("pynRigidBody")]
    for o in _bc:
        rb, gp = o.rigid_body, getattr(o, "pyn_fo4phys", None)
        if not rb or rb.type != "ACTIVE" or not rb.kinematic or (gp and gp.filter_hex != "2"):
            fail(f"{VK}: collision {o.name} isn't a moving body on the ANIMSTATIC layer "
                 f"({rb.type if rb else None}, keyframed {rb.kinematic if rb else None}, layer {gp.filter_hex if gp else '?'})")
    if not _miss and _bc and not errors:
        log(f"{VK}: " + (f"wheel nodes {', '.join(_wn)} with their tyres under them" if CAR else
                         f"wheel nodes {', '.join(_wn)}" if HELI else "BoatWheel nodes")
            + " and a moving ANIMSTATIC collision in the nif")
        try:
            with open(os.path.join(BUILD, "_work", "forge_boat.json")) as _f:
                _bi = json.load(_f).get(mkey, {})
        except (OSError, ValueError):
            _bi = {}
        for _nn in ([_bi["steering"]["node"]] if _bi.get("steering") else []) + [p["node"] for p in _bi.get("propeller_spin", [])] \
                + [p["node"] for p in _bi.get("rotors", [])] + ([_bi["stick"]["node"]] if _bi.get("stick") else []) \
                + ([_bi["gun"]["spins"]] if _bi.get("gun", {}).get("spins") else []):
            _no = objs.get(_nn)
            if _no is None or (not [c for c in _no.children if c.type == "MESH"]
                               and not (_bi.get("stick") and _nn == _bi["stick"]["node"])):
                # (a stick may be an empty node: FO4RGE's own when the model has no stick part)
                fail(f"{VK}: node {_nn} missing in the nif, or nothing under it")
        if _bi.get("rotors"):
            log(f"{VK}: rotor nodes {', '.join(p['node'] for p in _bi['rotors'])} in the nif, with their blades under them")
        if _bi.get("steering") or _bi.get("propeller_spin"):
            log(f"{VK}: " + ("steering wheel node" if CAR else "steering wheel and propeller nodes")
                + " in the nif, with their parts under them")
if col is not None:
    c = [o for o in objs if o.get("pynRigidBody")]
    if not c:
        fail("collision missing after export")
    elif not (any(con.type == "COPY_TRANSFORMS" for r in roots for con in r.constraints)
              or any(con.type == "COPY_TRANSFORMS" and getattr(con, "target", None) in roots
                     for x in c for con in x.constraints)):
        fail("collision not attached to the root")

if BOB and not errors:
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    bpy.ops.import_scene.pynifly(filepath=OUT_BOB)
    _bn = bpy.data.objects.get("Bob")
    _ba = _bn.animation_data.action if _bn is not None and _bn.animation_data else None
    if _ba is None or _ba.get("pynController") == "NiControllerSequence":
        fail(f"bob: no rocking animation on the Bob node in {BOB_OUTPUT}")
    elif not [c for c in _bn.children if c.type == "MESH"]:
        fail(f"bob: the model's shapes aren't under the Bob node in {BOB_OUTPUT}")
    else:
        log(f"bob: {BOB_OUTPUT} has the rocking animation, its shapes under it")

if errors:
    sys.exit(f"[nif] FAILED check ({len(errors)} problem(s)); the nif is at {OUT}")
log("PASS", OUT)
