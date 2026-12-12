"""Minimal TOML writer for forge project/tools files (Python only ships a reader).
Top-level dicts become [tables], lists of dicts become [[arrays of tables]], small dicts whose values
are all plain become { inline tables }. Comments are not kept: the GUI shows help instead."""
import math

_ESC = {"\\": "\\\\", '"': '\\"', "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}


def _key(k):
    k = str(k)
    if k and all(c.isalnum() or c in "_-" for c in k):
        return k
    return _str(k)


def _str(s):
    out = []
    for c in s:
        if c in _ESC:
            out.append(_ESC[c])
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def _plain(v):
    return isinstance(v, (str, bool, int, float)) or (isinstance(v, list) and all(_plain(x) for x in v)) \
        or (isinstance(v, dict) and all(_plain(x) for x in v.values()))


def _val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            raise ValueError("TOML can't store NaN/inf here")
        r = repr(v)
        return r if any(c in r for c in ".eE") else r + ".0"
    if isinstance(v, str):
        return _str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_val(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_val(x)}" for k, x in v.items()) + " }" if v else "{}"
    raise TypeError(f"can't write {type(v).__name__} to TOML")


def _is_table_array(v):
    return isinstance(v, list) and v and all(isinstance(x, dict) for x in v)


def _body(d, prefix, out, top=False):
    subs = []
    for k, v in d.items():
        if v is None:
            continue
        if _is_table_array(v) or (isinstance(v, dict) and (top or not _plain(v))):
            subs.append((k, v))
        else:
            out.append(f"{_key(k)} = {_val(v)}")
    for k, v in subs:
        name = f"{prefix}.{_key(k)}" if prefix else _key(k)
        if isinstance(v, dict):
            out.append("")
            out.append(f"[{name}]")
            _body(v, name, out)
        else:
            for item in v:
                out.append("")
                out.append(f"[[{name}]]")
                _body(item, name, out)


def dumps(d, header=""):
    out = [("# " + l).rstrip() for l in header.splitlines()] if header else []
    _body(d, "", out, top=True)
    return "\n".join(out).lstrip("\n") + "\n"


def save(path, d, header=""):
    import os
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(dumps(d, header))
    os.replace(tmp, path)
