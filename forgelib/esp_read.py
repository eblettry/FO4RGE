"""a small read-only plugin reader: FLST entries and record names, for the menu hub"""
import struct, zlib


def _records(b, i, end):
    while i + 24 <= end:
        t = b[i:i + 4]
        sz = struct.unpack_from("<I", b, i + 4)[0]
        if t == b"GRUP":
            yield from _records(b, i + 24, i + sz)
            i += sz
            continue
        fl, fid = struct.unpack_from("<II", b, i + 8)
        d = b[i + 24:i + 24 + sz]
        if fl & 0x40000:
            d = zlib.decompress(d[4:])
        yield t.decode("latin-1"), fid, d
        i += 24 + sz


def _fields(d):
    j = 0
    while j + 6 <= len(d):
        st, n = d[j:j + 4], struct.unpack_from("<H", d, j + 4)[0]
        yield st, d[j + 6:j + 6 + n]
        j += 6 + n


def read(path):
    """{local id: (sig, edid, full, [entries as (master index, local id)])}, masters list"""
    b = open(path, "rb").read()
    masters, out = [], {}
    tes4_sz = struct.unpack_from("<I", b, 4)[0]
    for st, v in _fields(b[24:24 + tes4_sz]):
        if st == b"MAST":
            masters.append(v.rstrip(b"\0").decode("latin-1"))
    for sig, fid, d in _records(b, 24 + tes4_sz, len(b)):
        edid = full = ""
        ents = []
        for st, v in _fields(d):
            if st == b"EDID":
                edid = v.rstrip(b"\0").decode("latin-1", "replace")
            elif st == b"FULL" and len(v) != 4:
                full = v.rstrip(b"\0").decode("utf-8", "replace")
            elif st == b"LNAM" and sig == "FLST":
                e = struct.unpack_from("<I", v)[0]
                ents.append((e >> 24, e & 0xFFFFFF))
        if fid >> 24 == len(masters):           # the plugin's own records
            out[fid & 0xFFFFFF] = (sig, edid, full, ents)
    return out, masters
