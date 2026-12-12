"""Lists the mesh objects of a .blend from biggest to smallest, to find scene props
(ground planes, backdrops, giant helper objects) hiding among the model's parts.
    blender --background "your.blend" --python list_sizes.py > sizes.txt"""
import bpy

rows = []
for o in bpy.data.objects:
    if o.type != "MESH" or not o.data.vertices:
        continue
    pts = [o.matrix_world @ v.co for v in o.data.vertices]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    size = [hi[i] - lo[i] for i in range(3)]
    mats = sorted({s.material.name for s in o.material_slots if s.material})
    rows.append((max(size), o.name, size, lo, hi, len(o.data.polygons), mats,
                 o.visible_get(), [c.name for c in o.users_collection]))
rows.sort(reverse=True)
med = sorted(r[0] for r in rows)[len(rows) // 2] if rows else 1
print(f"{len(rows)} meshes; a typical part is {med:.4g} units across\n")
print(f"{'biggest side':>13}  {'x 1 typical':>10}  name  (size x/y/z | faces | materials | visible | collection)")
for big, name, size, lo, hi, faces, mats, vis, cols in rows[:40]:
    print(f"{big:13.4g}  {big / (med or 1):10.0f}x  {name}  ({size[0]:.4g} / {size[1]:.4g} / {size[2]:.4g} | "
          f"{faces} | {', '.join(mats)[:40]} | {'yes' if vis else 'no'} | {', '.join(cols)})")
