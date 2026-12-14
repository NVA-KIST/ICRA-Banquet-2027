"""Export selected scenes as standalone files without modifying the source.

Use scripts/assets/build_asset.py --export-scenes config/<profile>.json.
Each output opens on its chosen scene and retains its cameras and animation.
"""
import argparse
import fnmatch
import hashlib
import json
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))


def geometry_bounds(scene):
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in scene.objects:
        if obj.type not in {'MESH', 'CURVE', 'FONT'}:
            continue
        evaluated = obj.evaluated_get(graph)
        if obj.type in {'CURVE', 'FONT'}:
            mesh = evaluated.to_mesh()
            points.extend(obj.matrix_world @ v.co for v in mesh.vertices)
            evaluated.to_mesh_clear()
        else:
            points.extend(obj.matrix_world @ Vector(p) for p in evaluated.bound_box)
    if not points:
        raise ValueError('Export contains no geometry')
    low = Vector([min(p[i] for p in points) for i in range(3)])
    high = Vector([max(p[i] for p in points) for i in range(3)])
    return low, high


def isolate_objects(scene, profile):
    """Extract static reusable components and give the assembly a local origin."""
    selected = set()
    for pattern in profile['include_objects']:
        matches = {o for o in scene.objects if fnmatch.fnmatchcase(o.name, pattern)}
        if not matches:
            raise ValueError(f'Object selector matched nothing: {pattern}')
        selected.update(matches)
    source_names = sorted(o.name for o in selected)
    for obj in selected:
        if obj.parent and obj.parent not in selected:
            raise ValueError(f'Parent outside component: {obj.name}')
        if obj.constraints:
            raise ValueError(f'Extract constrained object through a baked source: {obj.name}')
    scene.frame_set(profile.get('frame', 1))
    bpy.context.view_layer.update()
    matrices = {o: o.matrix_world.copy() for o in selected}
    if profile.get('pivot_object'):
        pivot = scene.objects[profile['pivot_object']].matrix_world.translation.copy()
    else:
        pivot = None
    for obj in list(bpy.data.objects):
        if obj not in selected:
            bpy.data.objects.remove(obj, do_unlink=True)
    scene.camera = None
    scene.world = None
    for obj in selected:
        obj.animation_data_clear()
        obj.matrix_world = matrices[obj]
    low, high = geometry_bounds(scene)
    if pivot is None:
        pivot = (low + high) / 2
        if profile.get('pivot_mode') == 'base_center':
            pivot.z = low.z
    root = bpy.data.objects.new(profile['root_name'], None)
    collection = bpy.data.collections.new(profile['root_name'])
    for old in list(scene.collection.children):
        scene.collection.children.unlink(old)
    scene.collection.children.link(collection)
    collection.objects.link(root)
    root['source_pivot_m'] = list(pivot)
    def parent_depth(obj):
        depth = 0
        while obj.parent:
            depth += 1
            obj = obj.parent
        return depth
    for obj in sorted(selected, key=parent_depth):
        for old in list(obj.users_collection):
            old.objects.unlink(obj)
        collection.objects.link(obj)
        if obj.parent is None:
            obj.parent = root
        obj.matrix_world = Matrix.Translation(-pivot) @ matrices[obj]
        prefix = profile.get('strip_prefix', '')
        if prefix and obj.name.startswith(prefix):
            obj.name = obj.name[len(prefix):]
    scene.frame_start = scene.frame_end = 1
    scene.frame_set(1)
    scene.timeline_markers.clear()
    scene.name = profile.get('scene_name', profile['root_name'])
    low, high = geometry_bounds(scene)
    profile['view_target'] = list((low + high) / 2)
    profile['view_distance'] = (high - low).length * 1.6
    profile['active_camera'] = None
    profile['open_in_camera_view'] = False
    # A source assembly can retain hundreds of unused meshes and fake-user
    # actions. Drop only orphan data from this in-memory component copy.
    for name in ['actions', 'materials', 'node_groups', 'images', 'meshes',
                 'curves', 'armatures', 'collections', 'worlds', 'fonts']:
        for block in getattr(bpy.data, name):
            block.use_fake_user = False
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    return {'source_objects': source_names, 'source_pivot_m': list(pivot),
            'bounds_min_m': list(low), 'bounds_max_m': list(high),
            'size_m': list(high - low), 'root': root.name,
            'front_axis': '-Y', 'up_axis': '+Z', 'static': True}


def configure_view(active, profile):
    """Configure the selected camera and saved UI without altering model geometry."""
    bpy.context.window.scene = active
    if profile.get('active_camera'):
        camera = active.objects[profile['active_camera']]
        if camera.type != 'CAMERA':
            raise ValueError(f'Not a camera: {camera.name}')
        active.camera = camera
        camera.hide_set(False)
        camera.data.display_size = profile.get('camera_display_size', .035)
        camera.show_in_front = True
        for obj in active.objects:
            obj.select_set(False)
            if obj.type in {'LIGHT', 'CAMERA'} and obj != camera:
                obj.hide_set(True)  # Viewport helpers only; lights still render.
        camera.select_set(True)
        bpy.context.view_layer.objects.active = camera
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            space = area.spaces.active
            space.use_local_camera = False
            space.clip_start = .0001
            space.clip_end = 100
            space.region_3d.view_location = profile['view_target']
            space.region_3d.view_distance = profile['view_distance']
            space.region_3d.view_rotation = Vector(profile.get('view_direction', [.9,-1.8,.9])).to_track_quat('Z','Y')
            modes = space.region_3d.bl_rna.properties['view_perspective'].enum_items
            desired = 'CAMERA' if profile.get('open_in_camera_view') else 'PERSP'
            space.region_3d.view_perspective = next(i.identifier for i in modes if i.identifier == desired)
            space.region_3d.view_camera_zoom = 0
            space.region_3d.view_camera_offset = (0, 0)
            space.lock_camera = False
            space.overlay.show_overlays = True
            space.overlay.show_extras = bool(profile.get('show_camera_helpers'))
            space.overlay.show_relationship_lines = False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    config = json.loads(args.config.read_text())
    config['exports'] = [dict(config.get('defaults', {}), **p) for p in config['exports']]
    source = (ROOT / config['source']).resolve()
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    outputs = [(ROOT / p['output']).resolve() for p in config['exports']]
    if len(set(outputs)) != len(outputs):
        raise ValueError('Each export must have a distinct output')
    for profile, path in zip(config['exports'], outputs):
        if path == source or (path.exists() and not config.get('update_existing', False)):
            raise FileExistsError(f'Refusing to overwrite: {path}')
        if profile.get('export_usd') and path.with_suffix('.usdc').exists() and not config.get('update_existing', False):
            raise FileExistsError(f'Refusing to overwrite: {path.with_suffix(".usdc")}')
    records = []
    for profile, output in zip(config['exports'], outputs):
        bpy.ops.wm.open_mainfile(filepath=str(source))
        keep = [bpy.data.scenes[name] for name in profile['scenes']]
        active = bpy.data.scenes[profile['active_scene']]
        assert active in keep
        bpy.context.window.scene = active
        for scene in list(bpy.data.scenes):
            if scene not in keep:
                bpy.data.scenes.remove(scene)
        component = isolate_objects(active, profile) if profile.get('include_objects') else None
        # Exclude physical subassemblies and their descendants, even when a
        # child label or part belongs to a different collection.
        remove = set()
        for name in profile.get('exclude_collections', []):
            collection = bpy.data.collections.get(name)
            if collection is None:
                raise ValueError(f'Excluded collection not found: {name}')
            remove.update(collection.all_objects)
        pending = list(remove)
        while pending:
            for child in pending.pop().children:
                if child not in remove:
                    remove.add(child)
                    pending.append(child)
        for obj in remove:
            bpy.data.objects.remove(obj, do_unlink=True)
        for scene in keep:
            scene.use_fake_user = True
            if profile.get('render_output_dir'):
                scene.render.filepath = str(ROOT / profile['render_output_dir']) + '/'
        members = set(o for scene in keep for o in scene.objects)
        for obj in members:
            if obj.parent is not None and obj.parent not in members:
                raise ValueError(f'Parent outside exported scenes: {obj.name}')
        for obj in list(bpy.data.objects):
            if obj not in members:
                bpy.data.objects.remove(obj, do_unlink=True)
        for image in bpy.data.images:
            if image.source == 'FILE' and image.filepath and not image.packed_file:
                image.pack()
        active.frame_set(1 if component else profile.get('frame', 1))
        configure_view(active, profile)
        output.parent.mkdir(parents=True, exist_ok=True)
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(output))
        if profile.get('export_usd'):
            from export_scene_usd import export_scene_usd
            cutouts = ['/World/' + profile['root_name'] + '/' + name for name in profile.get('cutout_objects', [])]
            export_scene_usd(output.with_suffix('.usdc'), cutout_objects=cutouts,
                             export_animation=not bool(component), write_camera_metadata=not bool(component))
            from pxr import Usd, UsdUtils, UsdGeom
            usd = Usd.Stage.Open(str(output.with_suffix('.usdc')))
            assert usd.GetDefaultPrim().IsValid()
            assert UsdGeom.GetStageMetersPerUnit(usd) == 1
            _, _, unresolved = UsdUtils.ComputeAllDependencies(str(output.with_suffix('.usdc')))
            assert not unresolved, unresolved
            if component:
                assert not any(a.GetNumTimeSamples() for p in usd.Traverse() for a in p.GetAttributes())
                component['unresolved_assets'] = list(unresolved)
                component['usd_prims'] = sum(1 for _ in usd.Traverse())
                component['cutout_objects'] = profile.get('cutout_objects', [])
        if component:
            component.update({'source': config['source'], 'source_sha256': source_hash,
                              'profile': str(args.config.relative_to(ROOT)),
                              'blend': str(output.relative_to(ROOT)),
                              'usd': str(output.with_suffix('.usdc').relative_to(ROOT)),
                              'description': profile['description']})
            output.with_suffix('.asset.json').write_text(json.dumps(component, ensure_ascii=False, indent=2) + '\n')
            records.append(component)
        assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
        print(json.dumps({'output':str(output),'scenes':[s.name for s in keep],
                          'active_scene':active.name,'camera':active.camera.name if active.camera else None,
                          'objects':len(members)}, ensure_ascii=False))
    if config.get('validation_report'):
        report = ROOT / config['validation_report']
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps({'source': config['source'], 'source_sha256': source_hash,
                          'source_unchanged': hashlib.sha256(source.read_bytes()).hexdigest() == source_hash,
                          'components': records}, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
