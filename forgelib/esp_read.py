"""Reads a Fallout 4 plugin (.esp/.esl/.esm) without FO4Edit: its masters and records, enough to
list what's in it and to find what other plugins use from it. Read-only."""
import os
import struct
import zlib

OBJECT_SIGS = ("STAT", "FURN", "ACTI", "CONT", "LIGH", "DOOR", "MSTT", "SCOL", "FLOR", "TERM")
NAMES = {"STAT": "Static", "FURN": "Furniture", "ACTI": "Activator", "CONT": "Container", "LIGH": "Light",
         "DOOR": "Door", "MSTT": "Moveable static", "SCOL": "Static collection", "FLOR": "Flora",
         "TERM": "Terminal", "COBJ": "Recipe", "KYWD": "Keyword", "ARTO": "Art object (icon)",
         "MSWP": "Material swap", "FLST": "Form list", "GMST": "Game setting", "GLOB": "Global"}


def _subs(data):
    i = 0
    big = None
    while i + 6 <= len(data):
        t = data[i:i + 4].decode("latin1")
        n = struct.unpack_from("<H", data, i + 4)[0]
        if t == "XXXX":                    # the next subrecord is longer than 65535 bytes
            big = struct.unpack_from("<I", data, i + 6)[0]
            i += 6 + n
            continue
        if big is not None:
            n, big = big, None
        yield t, data[i + 6:i + 6 + n]
        i += 6 + n


def _zstr(b):
    return b.split(b"\0", 1)[0].decode("utf-8", errors="replace")


class Plugin:
    """.name, .masters, .esl, .localized, .records: [Record]"""

    def __init__(self, path, header_only=False):
        self.path = path
        self.name = os.path.basename(path)
        with open(path, "rb") as f:
            b = f.read() if not header_only else f.read(1 << 16)
        if b[:4] != b"TES4":
            raise ValueError(f"{self.name} isn't a Fallout 4 plugin")
        size, flags = struct.unpack_from("<II", b, 4)
        self.esl = bool(flags & 0x200)
        self.localized = bool(flags & 0x80)
        self.masters = [_zstr(v) for k, v in _subs(b[24:24 + size]) if k == "MAST"]
        self.records = []
        if not header_only:
            self._walk(b, 24 + size, len(b))

    def _walk(self, b, i, end):
        while i + 24 <= end:
            t = b[i:i + 4].decode("latin1")
            size = struct.unpack_from("<I", b, i + 4)[0]
            if t == "GRUP":
                self._walk(b, i + 24, i + size)
                i += size
                continue
            flags, fid = struct.unpack_from("<II", b, i + 8)
            data = b[i + 24:i + 24 + size]
            if flags & 0x40000:
                try:
                    data = zlib.decompress(data[4:])
                except zlib.error:
                    data = b""
            self.records.append(Record(self, t, fid, data))
            i += 24 + size

    def owner_of(self, fid):
        """the plugin a FormID in this file points at"""
        idx = fid >> 24
        return self.masters[idx] if idx < len(self.masters) else self.name

    def own(self, fid):
        return (fid >> 24) >= len(self.masters)


class Record:
    def __init__(self, plugin, sig, fid, data):
        self.plugin, self.sig, self.fid = plugin, sig, fid
        self.subs = list(_subs(data))
        self.edid = ""
        self.full = ""
        self.model = ""
        for k, v in self.subs:
            if k == "EDID" and not self.edid:
                self.edid = _zstr(v)
            elif k == "FULL" and not self.full:
                self.full = f"(string {struct.unpack('<I', v[:4])[0]})" if plugin.localized and len(v) == 4 else _zstr(v)
            elif k == "MODL" and not self.model:
                self.model = _zstr(v)

    def get(self, sub):
        for k, v in self.subs:
            if k == sub:
                return v
        return None

    def ids(self, sub):
        """the FormIDs in a subrecord"""
        v = self.get(sub)
        return [struct.unpack_from("<I", v, i)[0] for i in range(0, len(v) - 3, 4)] if v else []

    @property
    def is_own(self):
        return self.plugin.own(self.fid)

    @property
    def obj_id(self):
        return self.fid & 0xFFFFFF

    def label(self):
        return f"{self.edid or '(no EditorID)'} [{self.sig}:{self.obj_id:06X}]"


def analyse(path, data_dir="", mesh_dirs=()):
    """what's in a plugin and what looks wrong: {plugin, groups: {sig: [rec]}, notes: {rec: [str]},
    problems: [str], dependents: [(plugin name, [str])]}"""
    p = Plugin(path)
    own = [r for r in p.records if r.is_own]
    by_id = {r.obj_id: r for r in own}
    groups = {}
    for r in p.records:
        groups.setdefault(r.sig, []).append(r)
    notes = {}

    def note(r, s):
        notes.setdefault(id(r), []).append(s)

    problems = []
    # recipes: what they build and where
    built = set()
    for r in p.records:
        if r.sig != "COBJ":
            continue
        c = r.ids("CNAM")
        if not c:
            note(r, "builds nothing")
            problems.append(f"recipe {r.label()} builds nothing")
            continue
        cid = c[0]
        if p.own(cid):
            tgt = by_id.get(cid & 0xFFFFFF)
            if tgt is None:
                note(r, f"builds {cid & 0xFFFFFF:06X}, which isn't in the plugin")
                problems.append(f"recipe {r.label()} builds a record that isn't in the plugin "
                                f"({cid & 0xFFFFFF:06X}): it shows nothing in the menu")
            else:
                built.add(id(tgt))
                note(r, f"builds {tgt.edid}")
        else:
            note(r, f"builds {p.owner_of(cid)}:{cid & 0xFFFFFF:06X}")
        for k in r.ids("FNAM"):
            if not p.own(k):
                if p.owner_of(k).lower() not in ("fallout4.esm",) and not p.owner_of(k).lower().startswith("dlc"):
                    note(r, f"in a tab of {p.owner_of(k)}")
    # objects nothing builds
    for r in own:
        if r.sig in OBJECT_SIGS and id(r) not in built:
            note(r, "no recipe in this plugin builds it (left over?)")
            problems.append(f"{NAMES.get(r.sig, r.sig)} {r.label()}: no recipe in this plugin builds it, "
                            "so it isn't in the workshop menu. A leftover from an earlier build?")
    # the same EditorID twice
    seen = {}
    for r in own:
        if r.edid:
            seen.setdefault(r.edid.lower(), []).append(r)
    for e, rs in seen.items():
        if len(rs) > 1:
            for r in rs:
                note(r, "EditorID used twice")
            problems.append(f"EditorID {rs[0].edid} is used by {len(rs)} records "
                            f"({', '.join(NAMES.get(r.sig, r.sig) for r in rs)}): FO4RGE finds records by "
                            "EditorID and type, so the extra ones are probably leftovers")
    # meshes
    for r in own:
        if r.model and mesh_dirs:
            rel = r.model.replace("/", "\\")
            if not any(os.path.isfile(os.path.join(d, "Meshes", *rel.split("\\"))) for d in mesh_dirs):
                note(r, f"mesh not found loose ({r.model}; fine if it's in an archive)")
    # other plugins that need this one
    dependents = []
    if data_dir and os.path.isdir(data_dir):
        for fn in sorted(os.listdir(data_dir), key=str.lower):
            if not fn.lower().endswith((".esp", ".esl", ".esm")) or fn.lower() == p.name.lower():
                continue
            full = os.path.join(data_dir, fn)
            try:
                hd = Plugin(full, header_only=True)
            except (OSError, ValueError, struct.error):
                continue
            ml = [m.lower() for m in hd.masters]
            if p.name.lower() not in ml:
                continue
            try:
                d = Plugin(full)
            except (OSError, ValueError, struct.error):
                dependents.append((fn, ["(couldn't read it)"]))
                continue
            mi = ml.index(p.name.lower())
            uses = []
            for r in d.records:
                if (r.fid >> 24) == mi:
                    t = by_id.get(r.obj_id)
                    uses.append(f"changes your {t.label() if t else f'{r.sig}:{r.obj_id:06X}'}")
                    continue
                if r.sig == "COBJ":
                    for k in r.ids("FNAM"):
                        if (k >> 24) == mi and (k & 0xFFFFFF) in by_id:
                            what = r.ids("CNAM")
                            wn = next((x.edid for x in d.records if what and x.fid == what[0]), "") or r.edid
                            uses.append(f"puts {wn} in your tab {by_id[k & 0xFFFFFF].edid}")
                    continue
                hit = set()
                for k, v in r.subs:
                    for i in range(0, len(v) - 3, 4):
                        x = struct.unpack_from("<I", v, i)[0]
                        if (x >> 24) == mi and (x & 0xFFFFFF) in by_id:
                            hit.add(by_id[x & 0xFFFFFF].edid)
                if hit:
                    uses.append(f"{r.edid or r.sig} uses your {', '.join(sorted(hit))}")
            dependents.append((fn, uses or ["needs it as a master (uses nothing listed)"]))
    return {"plugin": p, "groups": groups, "notes": notes, "problems": problems, "dependents": dependents}
