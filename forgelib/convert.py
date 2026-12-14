"""
Model files that aren't .blend (glb, fbx, obj...): Blender imports them and saves a .blend.
[nif] source = the original file; [nif] blend = the .blend made from it. When the original
is newer than the .blend, the next build converts it again.
"""
import os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORMATS = [".nif", ".glb", ".gltf", ".fbx", ".obj", ".dae", ".zae", ".ply", ".stl", ".usd", ".usda", ".usdc", ".usdz", ".abc"]
FILETYPES = [("3D models", " ".join("*" + e for e in [".blend"] + FORMATS)), ("Blender file", "*.blend"),
             ("glTF", "*.glb *.gltf"), ("FBX", "*.fbx"), ("OBJ", "*.obj"), ("Collada", "*.dae *.zae"),
             ("Game mesh", "*.nif"), ("All files", "*.*")]


def needs_import(path):
    return os.path.splitext(path)[1].lower() in FORMATS


def converted_name(src):
    """where the .blend made from src goes: next to it, <name>_converted.blend"""
    return os.path.splitext(src)[0] + "_converted.blend"


def convert(blender, src, dst, echo=print):
    """import src with Blender and save dst; returns True on success"""
    sys.path.insert(0, HERE)
    from forgelib import proc
    script = os.path.join(HERE, "forgelib", "import_model.py")
    tmp = dst + ".tmp.blend"                  # don't leave half a .blend if it fails
    # a .nif needs PyNifly, one of your add-ons: Blender starts with your settings for it
    fac = [] if src.lower().endswith(".nif") else ["--factory-startup"]
    cmd = [blender, "--background", *fac, "--python-exit-code", "1", "--python", script, "--", src, tmp]
    r = proc.run_quiet(cmd)
    lines = (r.stdout + r.stderr).splitlines()
    for l in lines:
        if l.startswith("[import]"):
            echo(l)
    if r.returncode != 0 or not any(l.startswith("FORGE-IMPORT OK") for l in lines) or not os.path.isfile(tmp):
        for l in lines[-20:]:
            if not l.startswith("[import]"):
                echo("    " + l)
        echo(f"[import] !! couldn't convert {os.path.basename(src)} (Blender's output above)")
        if os.path.isfile(tmp):
            os.remove(tmp)
        return False
    os.replace(tmp, dst)
    if os.path.isfile(tmp + "1"):             # Blender's .blend1 backup of the temp file
        os.remove(tmp + "1")
    return True


def sync(cfg, pdir, blender):
    """before a build: re-convert [nif] source if it changed since the .blend was made.
    returns 0 = fine, 1 = failed"""
    nif = cfg.get("nif", {})
    src_rel, blend_rel = nif.get("source"), nif.get("blend")
    if not src_rel or not blend_rel:
        return 0
    src, blend = os.path.join(pdir, src_rel), os.path.join(pdir, blend_rel)
    if not os.path.isfile(src):
        if not os.path.isfile(blend):
            print(f"[import] !! neither the model file '{src_rel}' nor its .blend '{blend_rel}' exists")
            return 1
        return 0                              # original moved away: keep using the .blend
    script = max(os.path.getmtime(os.path.join(HERE, "forgelib", f)) for f in ("import_model.py", "dae_import.py"))
    if os.path.isfile(blend):
        bt = os.path.getmtime(blend)
        if bt >= os.path.getmtime(src) and bt >= script:
            return 0
        why = "changed" if os.path.getmtime(src) > bt else "is converted again by the updated FO4RGE"
    else:
        why = "has no .blend yet"
    print(f"[import] {os.path.basename(src)} {why}: converting it (edits to {os.path.basename(blend)} "
          "are replaced)", flush=True)
    return 0 if convert(blender, src, blend, echo=lambda l: print(l, flush=True)) else 1
