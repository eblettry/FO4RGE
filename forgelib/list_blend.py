"""Runs inside Blender for FO4RGE's New Project: lists the mesh objects of a .blend as JSON.
    blender --background <file.blend> --python list_blend.py"""
import bpy, json

# shapes an armature draws for its bones ("WGT-..." in Rigify rigs): not part of the model
widgets = {pb.custom_shape.name for a in bpy.data.objects if a.type == "ARMATURE"
           for pb in a.pose.bones if pb.custom_shape}
in_scene = {o.name for o in bpy.context.view_layer.objects}

out = []
for o in bpy.data.objects:
    if o.type != "MESH":
        continue
    me = o.data
    corners = [o.matrix_world @ v.co for v in me.vertices] or []
    size = [round(max(c[i] for c in corners) - min(c[i] for c in corners), 1) for i in range(3)] if corners else [0, 0, 0]
    counts = {}
    for poly in me.polygons:
        counts[poly.material_index] = counts.get(poly.material_index, 0) + 1
    slots = []
    for i, n in sorted(counts.items()):
        mat = o.material_slots[i].material if i < len(o.material_slots) else None
        nodes = mat.node_tree.nodes if mat and mat.use_nodes and mat.node_tree else []
        bsdf = next((x for x in nodes if x.type == "BSDF_PRINCIPLED"), None)
        slots.append({"index": i, "material": mat.name if mat else "", "faces": n,
                      "images": sum(1 for x in nodes if x.type == "TEX_IMAGE" and x.image),
                      "alpha": bool(bsdf and bsdf.inputs.get("Alpha") and (bsdf.inputs["Alpha"].is_linked
                                                                 or bsdf.inputs["Alpha"].default_value < 0.95)),
                      # a game mesh's own material (.nif imported with PyNifly): kept as it is
                      "game_bgsm": str(mat.get("BSLSP_Shader_Name", "") or "") if mat else "",
                      "game_tex": str(mat.get("BSShaderTextureSet_Diffuse", "") or "") if mat else ""})
    out.append({
        "slots": slots,
        "name": o.name,
        "verts": len(me.vertices),
        "faces": len(me.polygons),
        "materials": len([m for m in me.materials if m]),
        "uv": len(me.uv_layers) > 0,
        "size": size,
        "min": [round(min(c[i] for c in corners), 4) for i in range(3)] if corners else [0, 0, 0],
        "max": [round(max(c[i] for c in corners), 4) for i in range(3)] if corners else [0, 0, 0],
        # visible_get() also covers a hidden collection, which hide_get() doesn't
        "hidden": o.name not in in_scene or not o.visible_get() or o.hide_render,
        "collections": [c.name for c in o.users_collection],
        "in_scene": o.name in in_scene,
        "rig_widget": o.name in widgets or o.name.upper().startswith(("WGT-", "WGT_")),
    })
print("FORGE-OBJECTS " + json.dumps(out), flush=True)
