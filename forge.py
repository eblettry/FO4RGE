"""
forge: build Fallout 4 settlement-object mods from a project file.
The FO4RGE window (FO4RGE.exe, made by build_exe.bat) does all of this with buttons.
    forge check                       check tool paths in tools.toml
    forge nif       projects\\rib.toml   export + verify the .nif (Blender + PyNifly)
    forge materials projects\\rib.toml   write + verify every .bgsm, all skins
    forge textures  projects\\rib.toml   PNG -> DDS with texconv + verify (--force: all)
    forge plugin    projects\\rib.toml   build the .esp with FO4Edit (--script-only)
    forge package   projects\\rib.toml   check build\\Data is complete, zip it for release
    forge build     projects\\rib.toml   all of the above in order, stops at the first failure
"""
import os, subprocess, sys, tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_FILE = os.path.join(HERE, "tools.toml")


def tools():
    if not os.path.isfile(TOOLS_FILE):
        sys.exit(f"missing {TOOLS_FILE}: copy tools.example.toml to tools.toml and fill in the paths")
    with open(TOOLS_FILE, "rb") as f:
        return tomllib.load(f)


def run(cmd):
    print(">", " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    sys.path.insert(0, HERE)
    from forgelib import proc
    return proc.stream(cmd)


def cmd_check(t):
    ok = True
    for key in ("blender", "texconv", "xedit"):
        p = t.get(key, "")
        good = bool(p) and os.path.isfile(p)
        ok &= good or key != "blender"
        print(f"  {key:8s} {'ok     ' if good else 'MISSING'} {p}")
    d = t.get("data_dir", "")
    print(f"  data_dir {'ok     ' if os.path.isdir(d) else 'MISSING'} {d}")
    return 0 if ok else 1


def load(project):
    """the project file, plus where its build goes: <projects>\\build\\<project name>\\"""
    with open(project, "rb") as f:
        cfg = tomllib.load(f)
    pdir = os.path.dirname(os.path.abspath(project))
    cfg["_build"] = os.path.join(pdir, "build", os.path.splitext(os.path.basename(project))[0])
    return cfg


def sync_source(t, project):
    """[nif] source (a .glb, .fbx...) newer than its .blend: convert it again first"""
    sys.path.insert(0, HERE)
    from forgelib import convert
    return convert.sync(load(project), os.path.dirname(os.path.abspath(project)), t.get("blender", ""))


def cmd_nif(t, project, *extra):
    if sync_source(t, project):
        return 1
    script = os.path.join(HERE, "stages", "nif_export.py")
    return run([t["blender"], "--background", "--python-exit-code", "1", "--python", script, "--", os.path.abspath(project), *extra])


def cmd_materials(t, project, *extra):
    sys.path.insert(0, HERE)
    from stages import materials
    cfg = load(project)
    return materials.run(cfg, os.path.dirname(os.path.abspath(project)), t)


def cmd_textures(t, project, *extra):
    if sync_source(t, project):
        return 1
    sys.path.insert(0, HERE)
    from stages import textures
    cfg = load(project)
    return textures.run(cfg, os.path.dirname(os.path.abspath(project)), t, force="--force" in extra)


def cmd_plugin(t, project, *extra):
    sys.path.insert(0, HERE)
    from stages import plugin
    cfg = load(project)
    return plugin.run(cfg, os.path.dirname(os.path.abspath(project)), t, script_only="--script-only" in extra)


def cmd_package(t, project, *extra):
    sys.path.insert(0, HERE)
    from stages import package
    cfg = load(project)
    return package.run(cfg, os.path.dirname(os.path.abspath(project)), t)


def cmd_build(t, project, *extra):
    with open(project, "rb") as f:
        cfg = tomllib.load(f)
    steps = [("nif", cmd_nif), ("textures", cmd_textures), ("materials", cmd_materials),
             ("plugin", cmd_plugin), ("package", cmd_package)]
    for name, fn in steps:
        if name != "package" and name not in cfg:
            print(f"=== {name}: not in the project file, skipped")
            continue
        print(f"=== {name}", flush=True)
        rc = fn(t, project, *extra)
        if rc:
            print(f"=== build stopped: {name} failed")
            return rc
    print("=== build PASS")
    return 0


def main(argv):
    if len(argv) < 2 or argv[1] not in ("check", "nif", "materials", "textures", "plugin", "package", "build"):
        print(__doc__)
        return 1
    t = tools()
    if argv[1] == "check":
        return cmd_check(t)
    if len(argv) < 3:
        sys.exit("which project? e.g.  forge nif projects\\rib.toml")
    if argv[1] == "build":
        return cmd_build(t, argv[2], *argv[3:])
    if argv[1] == "package":
        return cmd_package(t, argv[2], *argv[3:])
    if argv[1] == "plugin":
        return cmd_plugin(t, argv[2], *argv[3:])
    if argv[1] == "textures":
        return cmd_textures(t, argv[2], *argv[3:])
    if argv[1] == "materials":
        return cmd_materials(t, argv[2], *argv[3:])
    return cmd_nif(t, argv[2], *argv[3:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
