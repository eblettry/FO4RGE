"""Removes records from a plugin with FO4Edit (the Plugin contents window's Delete). The plugin is
edited where it is (a project's copy, normally), with a backup next to the work files; the game's
Data folder is put back as it was."""
import os
import shutil
import subprocess
import time

from stages import plugin as _plugin


def _script(name, items, result_path):
    q = lambda s: "'" + str(s).replace("'", "''") + "'"
    L = ["unit ForgeRemove;", "", "function Initialize: integer;", "var",
         "  i, j, n: integer;", "  f, g, r: IInterface;", "  sl: TStringList;", "begin",
         "  Result := 0;", "  sl := TStringList.Create;", "  f := nil;", "  n := 0;",
         "  for i := 0 to FileCount - 1 do",
         f"    if SameText(GetFileName(FileByIndex(i)), {q(name)}) then f := FileByIndex(i);",
         "  if not Assigned(f) then begin",
         f"    sl.Add('!! ' + {q(name)} + ' is not loaded');",
         "    sl.Add('FORGE-FAIL 1');",
         f"    sl.SaveToFile({q(result_path)});",
         "    Exit;", "  end;"]
    for sig, edid, oid in items:
        L += [f"  g := GroupBySignature(f, {q(sig)});",
              "  if Assigned(g) then",
              "    for j := ElementCount(g) - 1 downto 0 do begin",
              "      r := ElementByIndex(g, j);",
              # the last 3 digits and the EditorID: the same whether FO4Edit gives the FormID as in
              # the file or in load order (ESL-flagged: FE + slot)
              f"      if ((FormID(r) and $00000FFF) = ${oid & 0xFFF:03X}) and SameText(EditorID(r), {q(edid)}) then begin",
              f"        sl.Add('removed ' + {q(f'{sig} {edid}')});",
              "        Remove(r);",
              "        Inc(n);",
              "      end;",
              "    end;"]
    L += [f"  if n = {len(items)} then sl.Add('FORGE-PASS') else begin",
          f"    sl.Add('!! removed ' + IntToStr(n) + ' of {len(items)} (the others weren''t found)');",
          "    sl.Add('FORGE-FAIL 1');", "  end;",
          f"  sl.SaveToFile({q(result_path)});", "  sl.Free;", "end;", "", "end."]
    return "\n".join(L) + "\n"


def remove_records(path, items, tools, work, say=print):
    """items: [(signature, EditorID, object ID)] from the plugin at path. Returns 0 when all went"""
    name = os.path.basename(path)
    xedit, data = tools.get("xedit", ""), tools.get("data_dir", "")
    if not os.path.isfile(xedit):
        say(f"!! FO4Edit not found: '{xedit}' (set it in Settings)")
        return 1
    if not os.path.isfile(os.path.join(data, "Fallout4.esm")):
        say(f"!! no Fallout4.esm in the Data folder '{data}' (set it in Settings)")
        return 1
    os.makedirs(work, exist_ok=True)
    live = os.path.join(data, name)
    backup = live + ".forge-backup"
    if os.path.exists(backup):
        say(f"!! {backup} exists from an earlier run that didn't finish: if Data\\{name} is missing, "
            "rename the backup back to it; else delete the backup")
        return 1
    bdir = os.path.join(work, "backups")
    os.makedirs(bdir, exist_ok=True)
    bak = os.path.join(bdir, f"{name}.{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(path, bak)
    result_path = os.path.join(work, "remove_result.txt")
    script = os.path.join(work, "forge_remove.fo4pas")
    with open(script, "w", encoding="utf-8") as f:
        f.write(_script(name, items, result_path))
    if os.path.isfile(result_path):
        os.remove(result_path)
    with open(os.path.join(work, "plugins.txt"), "w") as f:
        f.write("".join("*" + p + "\n" for p in _plugin.load_list(data, name, {}, tools)))
    had_live, moved, rc = os.path.isfile(live), False, 1
    try:
        if had_live:
            os.replace(live, backup)                 # rename: mod-manager hardlinks untouched
            moved = True
        shutil.copy2(path, live)
        say("running FO4Edit. FO4Edit 4.1.5 needs two clicks: press OK in Module Selection, then close "
            "it when it says 'You can close this application now' (it saves as it closes)")
        subprocess.run([xedit, f"-script:{script}", "-autoload", "-autoexit",
                        f"-P:{os.path.join(work, 'plugins.txt')}", f"-R:{os.path.join(work, 'fo4edit_log.txt')}"])
        res = open(result_path, encoding="utf-8", errors="replace").read().splitlines() \
            if os.path.isfile(result_path) else []
        for line in res:
            if not line.startswith("FORGE-"):
                say(line)
        if res and res[-1] == "FORGE-PASS":
            shutil.copy2(live, path)
            say(f"saved {path} (the plugin as it was is in {bak})")
            rc = 0
        elif not res:
            say(f"!! FO4Edit left no result: see {os.path.join(work, 'fo4edit_log.txt')}")
    finally:
        if os.path.isfile(live):
            os.remove(live)
        if moved:
            os.replace(backup, live)
    if rc:
        say(f"!! nothing was changed in {path}")
    return rc
