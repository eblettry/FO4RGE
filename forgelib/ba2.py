"""Read files out of Fallout 4's general (GNRL) .ba2 archives, e.g. 'Fallout4 - Materials.ba2'.

Layout (version 1/7/8 GNRL): header 'BTDX', u32 version, 'GNRL', u32 file count, u64 name table
offset; then one 36-byte record per file (name hash, ext, dir hash, flags, u64 offset, u32 packed
size, u32 size, u32 0xBAADF00D); the name table is u16 length + name per file. A packed size of 0
means stored as is, otherwise zlib.
"""
import os, struct, zlib


class BA2:
    def __init__(self, path):
        self.path = path
        self.files = {}                                   # lower-case name -> (offset, packed, size)
        with open(path, "rb") as f:
            magic, ver, kind, count, names_at = struct.unpack("<4sI4sIQ", f.read(24))
            if magic != b"BTDX" or kind != b"GNRL":
                raise ValueError(f"{os.path.basename(path)}: not a general BA2 archive")
            recs = [struct.unpack("<I4sIIQIII", f.read(36)) for _ in range(count)]
            f.seek(names_at)
            for r in recs:
                (n,) = struct.unpack("<H", f.read(2))
                name = f.read(n).decode("utf-8", "replace").replace("/", "\\")
                self.files[name.lower()] = (r[4], r[5], r[6])

    def names(self):
        return list(self.files)

    def read(self, name):
        off, packed, size = self.files[name.lower().replace("/", "\\")]
        with open(self.path, "rb") as f:
            f.seek(off)
            data = f.read(packed or size)
        return zlib.decompress(data) if packed else data


def write(path, files):
    """write a GNRL archive (stored, uncompressed) - used for tests only"""
    items = list(files.items())
    head = 24 + 36 * len(items)
    blobs, recs, off = [], [], head
    for name, data in items:
        recs.append(struct.pack("<I4sIIQIII", 0, os.path.splitext(name)[1][1:5].encode().ljust(4, b"\0"),
                                0, 0x00100100, off, 0, len(data), 0xBAADF00D))
        blobs.append(data)
        off += len(data)
    names = b"".join(struct.pack("<H", len(n.encode())) + n.encode() for n, _ in items)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sI4sIQ", b"BTDX", 1, b"GNRL", len(items), off))
        f.write(b"".join(recs) + b"".join(blobs) + names)
