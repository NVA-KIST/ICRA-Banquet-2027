"""Export a presentation scene with beveled curves and text as portable meshes.

Call inside an isolated Blender process after saving its .blend source.
"""
import bpy
import json
from pathlib import Path


def export_scene_usd(destination, cutout_objects=(), export_animation=True, write_camera_metadata=True, xform_op_mode=None):
    scene = bpy.context.scene
    scene.frame_set(1)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    for obj in list(scene.objects):
        if obj.type not in {'FONT', 'CURVE'}:
            continue
        mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
        replacement = bpy.data.objects.new(obj.name + '_Mesh', mesh)
        for collection in obj.users_collection:
            collection.objects.link(replacement)
        replacement.matrix_world = obj.matrix_world
        name = obj.name
        bpy.data.objects.remove(obj, do_unlink=True)
        replacement.name = name
    kwargs = dict(filepath=str(destination), export_animation=export_animation,
                  export_materials=True, export_textures_mode='NEW', overwrite_textures=True,
                  export_cameras=True, export_lights=True, selected_objects_only=False,
                  root_prim_path='/World', generate_preview_surface=True,
                  relative_paths=True, use_instancing=True)
    properties = bpy.ops.wm.usd_export.get_rna_type().properties
    if xform_op_mode is not None:
        kwargs['xform_op_mode'] = xform_op_mode
    if 'visible_objects_only' in properties:
        kwargs['visible_objects_only'] = False
    if 'export_textures' in properties:
        kwargs['export_textures'] = True
    bpy.ops.wm.usd_export(**kwargs)
    if cutout_objects:
        from pxr import Usd, UsdGeom, UsdShade, Sdf
        stage = Usd.Stage.Open(str(destination))
        for name in cutout_objects:
            prim = stage.GetPrimAtPath(name if name.startswith('/') else '/World/' + name)
            assert prim.IsValid(), ('Missing cutout object', name)
            for child in Usd.PrimRange(prim):
                if not child.IsA(UsdGeom.Mesh):
                    continue
                material, _ = UsdShade.MaterialBindingAPI(child).ComputeBoundMaterial()
                for node in Usd.PrimRange(material.GetPrim()):
                    if node.IsA(UsdShade.Shader):
                        shader = UsdShade.Shader(node)
                        if shader.GetIdAttr().Get() == 'UsdPreviewSurface':
                            # Alpha alone models transparent glass and retains
                            # reflections outside the artwork in RTX renderers.
                            shader.CreateInput('opacityThreshold', Sdf.ValueTypeNames.Float).Set(.5)
        stage.GetRootLayer().Save()
    # Blender currently omits orthographic Camera schemas while retaining their Xforms.
    # Record projection metadata so the Isaac integration layer can restore them.
    metadata = [{'name': o.name, 'projection': o.data.type,
                 'ortho_scale': o.data.ortho_scale,
                 'clip': [o.data.clip_start, o.data.clip_end],
                 'aspect': scene.render.resolution_x / scene.render.resolution_y}
                for o in scene.objects if o.type == 'CAMERA']
    if write_camera_metadata:
        Path(destination).with_suffix('.cameras.json').write_text(json.dumps(metadata, indent=2) + '\n')
