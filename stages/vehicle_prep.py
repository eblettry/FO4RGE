# Ground vehicles (Fusion Vehicles): run by nif_export.py, in its globals, before the model is moved.
#
# - Wheels: the parts named Wheel, Tire, Tyre, Rim or Hubcap (objects, or faces with such a material) are
#   cut into separate pieces (loose parts) and gathered into one wheel per tyre; anything else that sits
#   inside a wheel (bolts, a hub) turns with it. With nothing so named, round loose parts standing on the
#   ground are taken for the tyres.
# - Lamps: parts named Headlight / Headlamp and Taillight / Brake light (objects or materials), each cut
#   into one piece per object, for the lens nodes Fusion Vehicles lights.
# - Which way it faces (Front, else from parts named Front/Hood/Grille... against Rear/Trunk/Exhaust, else
#   the steering wheel being ahead of the middle), how big it is (Length, else its own size when that's
#   a believable vehicle), the origin on the ground under the middle, and the axle height the chassis
#   collision starts at.
import bmesh

_veh = BOATS[0]
_WHEEL_RE = re.compile(r"tire|tyre|wheel|(^|[^a-z])rims?([^a-z]|$)|hubcap|rubber", re.I)
_NOTWHEEL_RE = re.compile(r"steer|spare|helm", re.I)
_HEAD_RE = re.compile(r"head[ ._-]?(light|lamp)|front[ ._-]?(light|lamp)", re.I)
_TAIL_RE = re.compile(r"(tail|brake|stop|rear|back)[ ._-]?(light|lamp)", re.I)
_FRONT_RE = re.compile(r"front|hood|bonnet|grill|windshield|windscreen|head[ ._-]?(light|lamp)|radiator", re.I)
_REAR_RE = re.compile(r"rear|trunk|(^|[^a-z])boot|tail|exhaust|muffler|back[ ._-]?(light|lamp|door|bumper)", re.I)


def _wheelish(name):
    return bool(name) and bool(_WHEEL_RE.search(name)) and not _NOTWHEEL_RE.search(name)


def _veh_meshes():
    return [o for o in objs if o.type == "MESH" and o.visible_get() and o.data.polygons]


# modifiers (a Mirror that makes the other side's wheels...) applied first, so every part is real geometry
for o in _veh_meshes():
    if o.modifiers:
        dg = bpy.context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
        o.modifiers.clear()
        o.data = me


def _islands(o):
    """the loose parts of o: (set of face indices, world lo, world hi) each"""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    mw = o.matrix_world
    seen, out = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, fs = [f], []
        seen.add(f.index)
        while stack:
            g = stack.pop()
            fs.append(g.index)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        stack.append(h)
        vs = [mw @ v.co for i in fs for v in bm.faces[i].verts]
        out.append((set(fs), Vector([min(v[k] for v in vs) for k in range(3)]),
                    Vector([max(v[k] for v in vs) for k in range(3)])))
    bm.free()
    return out


def _named_faces(o, rx_ok):
    """the faces of o that belong to parts named like rx_ok: all of them if the object is, else those
    whose material is"""
    if rx_ok(o.name):
        return set(range(len(o.data.polygons)))
    slots = {i for i, sl in enumerate(o.material_slots) if sl.material and rx_ok(sl.material.name)}
    return {p.index for p in o.data.polygons if p.material_index in slots}


_all = _veh_meshes()
_vv = [o.matrix_world @ v.co for o in _all for v in o.data.vertices]
if not _vv:
    fail("vehicle: nothing to make a vehicle of")
else:
    _lo = Vector([min(v[k] for v in _vv) for k in range(3)])
    _hi = Vector([max(v[k] for v in _vv) for k in range(3)])
    _H = max(_hi.z - _lo.z, 1e-6)
    ISL = {o.name: _islands(o) for o in _all}
    # the wheel parts: named, else round loose parts standing on the ground (the tyres)
    cands = []
    how = "named"
    for o in _all:
        wf = _named_faces(o, _wheelish)
        if wf:
            for fs, lo_, hi_ in ISL[o.name]:
                if len(fs & wf) * 2 > len(fs):
                    cands.append((o.name, fs, lo_, hi_))
    if not cands:
        how = "found"
        for o in _all:
            for fs, lo_, hi_ in ISL[o.name]:
                e = hi_ - lo_
                big = max(e.y, e.z)
                if (lo_.z <= _lo.z + 0.03 * _H and big >= 0.15 * _H and abs(e.y - e.z) <= 0.25 * big
                        and e.x <= 0.8 * big):
                    cands.append((o.name, fs, lo_, hi_))
    cands.sort(key=lambda c: -max(c[3] - c[2]))
    big0 = max(max(c[3] - c[2]) for c in cands) if cands else 0
    taken = set()

    def _inside(lo_, hi_, w, slack=0.08):
        s_ = slack * max(w["hi"] - w["lo"])
        return all(lo_[k] >= w["lo"][k] - s_ and hi_[k] <= w["hi"][k] + s_ for k in range(3))

    for on, fs, lo_, hi_ in cands:
        c_ = (lo_ + hi_) / 2
        home = next((w for w in WHEELS if all(w["lo"][k] <= c_[k] <= w["hi"][k] for k in range(3))), None)
        if home is None and max(hi_ - lo_) >= 0.5 * big0:
            home = dict(pid=201 + len(WHEELS), lo=lo_.copy(), hi=hi_.copy(), faces={})
            WHEELS.append(home)
        if home is not None:
            home["faces"].setdefault(on, set()).update(fs)
            home["lo"] = Vector([min(home["lo"][k], lo_[k]) for k in range(3)])
            home["hi"] = Vector([max(home["hi"][k], hi_[k]) for k in range(3)])
            taken.add((on, min(fs)))
    # whatever else sits inside a wheel (bolts, hub, a rim not named so) turns with it
    for o in _all:
        for fs, lo_, hi_ in ISL[o.name]:
            if (o.name, min(fs)) in taken:
                continue
            for w in WHEELS:
                if _inside(lo_, hi_, w) and max(hi_ - lo_) < 1.05 * max(w["hi"] - w["lo"]):
                    w["faces"].setdefault(o.name, set()).update(fs)
                    taken.add((o.name, min(fs)))
                    break
    if len(WHEELS) < 3:
        fail(f"vehicle: found {len(WHEELS)} wheel(s); a vehicle needs 3 or more. Name the wheel parts in "
             "Blender Wheel, Tire or Rim (or give their faces a material so named), one wheel's parts "
             "apart from the others")
        WHEELS = []
    elif len(WHEELS) > 16:
        fail(f"vehicle: found {len(WHEELS)} wheels; Fusion Vehicles takes at most 16")
        WHEELS = []
    else:
        _hubs = [(w["lo"] + w["hi"]) / 2 for w in WHEELS]
        _cx_ = (min(h.x for h in _hubs) + max(h.x for h in _hubs)) / 2
        _cy_ = (min(h.y for h in _hubs) + max(h.y for h in _hubs)) / 2
        if max(h.x for h in _hubs) - min(h.x for h in _hubs) < 0.15 * _H and \
                max(h.y for h in _hubs) - min(h.y for h in _hubs) > _H or \
                max(h.y for h in _hubs) - min(h.y for h in _hubs) < 0.15 * _H and \
                max(h.x for h in _hubs) - min(h.x for h in _hubs) > _H:
            fail("vehicle: all its wheels are in one line, like a motorbike's: two-wheelers aren't supported yet")
            WHEELS = []
        else:
            log(f"vehicle: {len(WHEELS)} wheels ({'parts named Wheel, Tire, Tyre or Rim' if how == 'named' else 'no part named Wheel, Tire or Rim: the round parts standing on the ground'})")
    # cut each wheel into its own pieces (one per source object), and the lamps
    rows_new = {}                                  # source object -> [(piece name, pid)]

    def _cut(o, fs, name):
        p = o.copy()
        p.data = o.data.copy()
        p.name = name
        for c in o.users_collection:
            c.objects.link(p)
        bm = bmesh.new()
        bm.from_mesh(p.data)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in fs], context="FACES")
        bm.to_mesh(p.data)
        bm.free()
        return p

    # the steering wheel, when no part is named so: a thin full ring, tilted towards the driver,
    # between the axles and above them (engine pulleys, springs and lamps are flat, sideways or at the ends)
    steer_cut = None
    if WHEELS and not any(re.search(r"steer|helm", " ".join([o.name] + [sl.material.name for sl in o.material_slots
                                                                     if sl.material]), re.I) for o in _all):
        import numpy as _np
        _hubs = [(w["lo"] + w["hi"]) / 2 for w in WHEELS]
        _sa = 1 if (max(h.y for h in _hubs) - min(h.y for h in _hubs)) >= (max(h.x for h in _hubs) - min(h.x for h in _hubs)) else 0
        _a0, _a1 = min(h[_sa] for h in _hubs), max(h[_sa] for h in _hubs)
        _top_hub = max(w["hi"].z for w in WHEELS)
        _Lv = max(_hi[_sa] - _lo[_sa], 1e-6)
        best = None
        for o in _all:
            mw = o.matrix_world
            for fs, lo_, hi_ in ISL[o.name]:
                if (o.name, min(fs)) in taken:
                    continue
                c_ = (lo_ + hi_) / 2
                if not (_a0 + 0.1 * (_a1 - _a0) <= c_[_sa] <= _a1 - 0.1 * (_a1 - _a0)) or c_.z < _top_hub * 0.9:
                    continue
                vi = {v for i in fs for v in o.data.polygons[i].vertices}
                if len(vi) < 24:
                    continue
                P = _np.array([tuple(mw @ o.data.vertices[i].co) for i in vi])
                Q = P - P.mean(0)
                ev, evec = _np.linalg.eigh(Q.T @ Q)
                pr = Q @ evec
                ext = pr.max(0) - pr.min(0)
                D = (ext[1] + ext[2]) / 2
                if not (0.035 * _Lv <= D <= 0.12 * _Lv) or ext[0] > 0.3 * D or ext[1] < 0.8 * ext[2]:
                    continue
                nrm = evec[:, 0]
                if abs(nrm[1 - _sa]) > 0.4 or abs(nrm[_sa]) < 0.3 or abs(nrm[2]) < 0.2:
                    continue                              # not tilted towards the driver
                u = pr[:, 1:]
                mid = (u.max(0) + u.min(0)) / 2
                rr = _np.linalg.norm(u - mid, axis=1)
                out_ = u[rr > 0.7 * rr.max()] - mid
                sec = len(set((((_np.arctan2(out_[:, 1], out_[:, 0]) + math.pi) / (2 * math.pi) * 12).astype(int) % 12).tolist()))
                if sec < 11:
                    continue
                if best is None or len(vi) > best[0]:
                    best = (len(vi), o.name, fs, lo_, hi_, D)
        if best:
            _, on, fs, lo_, hi_, D = best
            fs = set(fs)
            sl_ = 0.1 * max(hi_ - lo_)
            for fs2, lo2, hi2 in ISL[on]:                 # its spokes and hub
                if (on, min(fs2)) not in taken and all(lo2[k] >= lo_[k] - sl_ and hi2[k] <= hi_[k] + sl_ for k in range(3)):
                    fs |= fs2
            steer_cut = (on, fs, (lo_ + hi_) / 2)
            log(f"vehicle: steering wheel: the ring in {on} at {', '.join(f'{v:.1f}' for v in (lo_ + hi_) / 2)}, "
                f"{D:.1f} across (no part is named Steering wheel; name it so in Blender to choose)")
    lens = {}
    for pid, rx in ((301, lambda n: bool(n) and bool(_HEAD_RE.search(n))), (302, lambda n: bool(n) and bool(_TAIL_RE.search(n)))):
        for o in _all:
            if o.name in rows_new and any(q[1] == pid for q in rows_new[o.name]):
                continue
            fs = _named_faces(o, rx)
            used = set().union(*(w["faces"].get(o.name, set()) for w in WHEELS)) if WHEELS else set()
            fs -= used
            if fs:
                lens.setdefault(pid, {})[o.name] = fs
    cut_from = {}
    for w in WHEELS:
        for on, fs in w["faces"].items():
            cut_from.setdefault(on, []).append((w["pid"], fs))
    for pid, d in lens.items():
        for on, fs in d.items():
            cut_from.setdefault(on, []).append((pid, fs))
    if steer_cut:
        cut_from.setdefault(steer_cut[0], []).append((401, steer_cut[1]))
    for on, cuts in cut_from.items():
        o = objs[on]
        allf = set()
        for pid, fs in cuts:
            fs = fs - allf
            if not fs:
                continue
            p = _cut(o, fs, f"{on}_{'W%d' % (pid - 200) if pid < 300 else 'Lens' if pid == 301 else 'BrakeLens' if pid == 302 else 'SteeringWheel'}")
            if pid == 401:                                # its origin at the ring's middle: what it turns about
                mw_ = p.matrix_world.copy()
                cl = mw_.inverted() @ steer_cut[2]
                p.data.transform(Matrix.Translation(-cl))
                p.matrix_world = mw_ @ Matrix.Translation(cl)
            else:
                p["forge_moving"] = pid
            rows_new.setdefault(on, []).append((p.name, pid))
            if pid < 300:
                WHEEL_PIECES.add(p.name)
                next(w for w in WHEELS if w["pid"] == pid).setdefault("pieces", []).append(p.name)
            allf |= fs
        if len(allf) == len(o.data.polygons):
            objs.remove(o)
        else:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bm.faces.ensure_lookup_table()
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index in allf], context="FACES")
            bm.to_mesh(o.data)
            bm.free()
    # the Meshes table names the original parts: each piece gets the rows of its part (those of its
    # material slots it still has faces in)

    def _has_slot(n, sh):
        o = objs.get(n)
        if o is None:
            return False
        if "material_slot" not in sh:
            return bool(o.data.polygons)
        return any(p.material_index == int(sh["material_slot"]) for p in o.data.polygons)
    rows = []
    for sh in nif.get("shapes", []):
        on = sh.get("object")
        if on in rows_new:
            if _has_slot(on, sh):
                rows.append(sh)
            rows += [dict(sh, object=pn) for pn, _ in rows_new[on] if _has_slot(pn, sh)]
        else:
            rows.append(sh)
    nif["shapes"] = rows
    if 301 in lens:
        log(f"vehicle: headlamps: {', '.join(sorted(lens[301]))} (they light up with the headlights)")
    else:
        log("vehicle: no part named Headlight or Headlamp: the headlights work, but nothing on the model "
            "lights up with them")
    if 302 in lens:
        log(f"vehicle: tail lamps: {', '.join(sorted(lens[302]))} (they light up red with the handbrake)")

    # which way it faces
    if WHEELS:
        _hubs = [(w["lo"] + w["hi"]) / 2 for w in WHEELS]
        _ax = 1 if (max(h.y for h in _hubs) - min(h.y for h in _hubs)) >= (max(h.x for h in _hubs) - min(h.x for h in _hubs)) else 0
    else:
        _ax = 1 if (_hi.y - _lo.y) >= (_hi.x - _lo.x) else 0
    _mid = (_lo[_ax] + _hi[_ax]) / 2
    front = str(_veh.get("bow", "") or "").strip().upper()
    if front and front not in ("+Y", "-Y", "+X", "-X"):
        fail(f"vehicle: Front '{front}': use +Y, -Y, +X or -X")
        front = ""
    if not front and str(nif.get("source", "")).lower().endswith(".nif"):
        front = "+Y"                                   # a game mesh: every one faces +Y
        log("vehicle: from a game mesh (.nif), so the front points +Y, as in every game mesh; set Front if not")
    if not front:
        score, why = 0.0, []
        for o in _veh_meshes():
            nm = " ".join([o.name] + [sl.material.name for sl in o.material_slots if sl.material])
            f_, r_ = bool(_FRONT_RE.search(nm)), bool(_REAR_RE.search(nm))
            if f_ == r_ or "forge_moving" in o:
                continue
            c = sum((o.matrix_world @ v.co)[_ax] for v in o.data.vertices) / max(1, len(o.data.vertices))
            score += (1 if f_ else -1) * (1 if c > _mid else -1)
            why.append(o.name)
        if score:
            front = ("+" if score > 0 else "-") + "XY"[_ax]
            log(f"vehicle: the front points {front} in your blend (from {', '.join(sorted(why)[:4])}); set Front if that's wrong")
        else:
            st = [o for o in _veh_meshes() if re.search(r"steer", o.name, re.I)]
            sv = [o.matrix_world @ v.co for o in st for v in o.data.vertices]
            if sv:
                c = sum(v[_ax] for v in sv) / len(sv)
                front = ("+" if c > _mid else "-") + "XY"[_ax]
                log(f"vehicle: the front points {front} in your blend (the steering wheel is that side of the middle); "
                    "set Front if that's wrong")
            else:
                front = "-" + "XY"[_ax]
                log(f"vehicle: nothing tells which end is the front, so it's taken to point {front} (towards you in "
                    "Blender's Front view, along its length); set Front if it's the other way")
    BOAT_ROT = Matrix.Rotation(math.radians({"+Y": 0, "-Y": 180, "+X": 90, "-X": -90}[front]), 4, "Z")
    # its size: Length, else as it is if that's a believable vehicle (1.5 to 30 m), else a car's 4.5 m
    _rv = [BOAT_ROT @ (o.matrix_world @ v.co) for o in _veh_meshes() for v in o.data.vertices]
    _blen = max(v.y for v in _rv) - min(v.y for v in _rv)
    try:
        _L = float(_veh.get("length") or 0)
    except ValueError:
        fail(f"vehicle: Length '{_veh.get('length')}' isn't a number (metres)")
        _L = 0
    if _L > 0 and _blen > 0:
        SCALE = _L * 70 / _blen
        log(f"vehicle: scaled to {_L:.2f} m long (Length)")
    elif _blen > 0 and not (1.5 <= _blen * SCALE / 70 <= 30):
        was = _blen * SCALE / 70
        if 1.5 <= _blen <= 30:                     # made in metres, as most models are
            SCALE = 70.0
            log(f"vehicle: at Scale it would be {was:.2f} m long; it's {_blen:.2f} units in your blend, taken "
                "as metres; set Length to choose")
        else:
            SCALE = 4.5 * 70 / _blen
            log(f"vehicle: at Scale it would be {was:.2f} m long, so it's scaled to 4.5 m, a car's length; "
                "set Length to choose")
    else:
        log(f"vehicle: {_blen * SCALE / 70:.2f} m long (set Length to change)")
    # the origin on the ground (the bottom of the tyres), under the middle
    dx = -(min(v.x for v in _rv) + max(v.x for v in _rv)) / 2 * SCALE
    dy = -(min(v.y for v in _rv) + max(v.y for v in _rv)) / 2 * SCALE
    _ground = min(w["lo"].z for w in WHEELS) if WHEELS else min(v.z for v in _rv)
    dz = -_ground * SCALE
    if WHEELS:
        CAR_ZCUT = min((w["lo"].z + w["hi"].z) / 2 for w in WHEELS)
