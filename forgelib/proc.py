"""Run a tool and stream its output through print(), so it shows in the console or in the
FO4RGE window alike. On Windows, console tools (Blender, texconv) get no console window of their own."""
import os, subprocess

NO_WINDOW = 0x08000000 if os.name == "nt" else 0     # CREATE_NO_WINDOW


def stream(cmd, prefix="", only=None):
    """only: print just the lines starting with this (the rest is kept and returned on failure)"""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=NO_WINDOW)
    rest = []
    for line in p.stdout:
        line = line.rstrip("\r\n")
        if only is None or line.startswith(only):
            print(prefix + line, flush=True)
        else:
            rest.append(line)
    rc = p.wait()
    stream.rest = rest
    return rc


def run_quiet(cmd):
    """run and capture (for tools whose output the stage parses)"""
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
