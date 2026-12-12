"""Lists how each material of a .blend is built, for troubleshooting colours.
    blender --background "your.blend" --python dump_materials.py > materials.txt"""
import bpy, numpy as np


def avg(img):
    """average colour of an image, 0-255 as stored (what FO4RGE copies)"""
    try:
        if img.size[0] == 0:
            return "not loaded"
        a = np.empty(img.size[0] * img.size[1] * img.channels, dtype=np.float32)
        img.pixels.foreach_get(a)
        a = a.reshape(-1, img.channels)[::97]
        return "avg " + str(tuple(int(x * 255) for x in a.mean(axis=0)[:3]))
    except Exception as e:
        return f"unreadable ({e})"


used = {}
for o in bpy.context.view_layer.objects:
    if o.type == "MESH":
        for s in o.material_slots:
            if s.material:
                used.setdefault(s.material.name, []).append(o.name)

for name, objs in sorted(used.items()):
    m = bpy.data.materials[name]
    print(f"\n=== material {name}  (on {', '.join(objs[:4])}{'...' if len(objs) > 4 else ''})")
    print(f"    viewport colour {tuple(round(x, 3) for x in m.diffuse_color)} blend {m.surface_render_method}")
    if not m.node_tree:
        continue
    for n in m.node_tree.nodes:
        line = f"  [{n.type}] '{n.name}'"
        if n.type == "TEX_IMAGE" and n.image:
            im = n.image
            line += (f" image={im.name} file={im.filepath} {im.size[0]}x{im.size[1]} "
                     f"{'float' if im.is_float else '8bit'} colourspace={im.colorspace_settings.name} "
                     f"alpha={im.alpha_mode} {avg(im)}")
        if hasattr(n, "blend_type"):
            line += f" blend={n.blend_type}"
        if hasattr(n, "data_type"):
            line += f" data={n.data_type}"
        print(line)
        for i in n.inputs:
            if i.is_linked:
                l = i.links[0]
                print(f"      {i.name} <- '{l.from_node.name}'.{l.from_socket.name}")
            elif hasattr(i, "default_value") and i.enabled and not i.hide:
                v = i.default_value
                try:
                    v = tuple(round(x, 3) for x in v)
                except TypeError:
                    v = round(v, 3) if isinstance(v, float) else v
                if n.type in ("BSDF_PRINCIPLED", "MIX", "MIX_RGB", "HUE_SAT", "BRIGHTCONTRAST", "GAMMA",
                              "RGB", "VALTORGB", "INVERT", "CURVE_RGB", "BSDF_HAIR_PRINCIPLED", "BSDF_HAIR"):
                    print(f"      {i.name} = {v}")
