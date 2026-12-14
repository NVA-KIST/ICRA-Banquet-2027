#!/usr/bin/env python3
"""Render any .blend asset to front.jpg, diag.jpg and perspective.jpg.

python3 scripts/assets/render_asset_previews.py --asset assets/path/model.blend
python3 scripts/assets/render_asset_previews.py --version all
python3 scripts/assets/render_asset_previews.py --version all --video

Optional animations and exclusions live in config/rendering/asset_previews.json.
Only final images are saved; source assets are never rewritten.
Requires host Pillow and a Blender executable. Preview front/up axes can be configured per asset; defaults are -Y/+Z.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"src"))
from runtime_paths import resolve_executable
PROFILE_FILE = ROOT / 'config/rendering/asset_previews.json'
VIEWS = [(0, 15), (90, 15), (180, 15), (270, 15), (45, 70), (45, -70)]


def resolve_output(asset, config, override=None):
    """Use one result directory; never write renders into project assets or data."""
    asset = asset.resolve()
    if override is not None:
        output = Path(override).resolve()
    elif config.get('output_dir'):
        output = (ROOT / config['output_dir']).resolve()
    elif asset.is_relative_to(ROOT / 'outputs'):
        output = asset.parent
    elif asset.is_relative_to((ROOT / 'assets').resolve()):
        output = ROOT / 'outputs' / asset.relative_to((ROOT / 'assets').resolve()).parent
        if len(list(asset.parent.glob('*.blend'))) > 1:
            output /= asset.stem
        output = output.resolve()
    else:
        raise ValueError('Assets outside the project require an explicit --output path.')
    if output.is_relative_to((ROOT / 'assets').resolve()):
        raise ValueError('Render results must not be written into assets/.')
    if output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / 'outputs'):
        raise ValueError('Project render results must be under outputs/, not assets/, data/ or docs/.')
    return output


def output_filename(config, name, suffix='.jpg'):
    stem = config.get('output_names', {}).get(name, name)
    if name == 'animation' and config.get('camera'):
        stem = config.get('camera_video_names', {}).get(config['camera'], stem)
    if not isinstance(stem, str) or not stem or stem in {'.', '..'} or Path(stem).name != stem:
        raise ValueError(f'Output name must be a filename stem: {stem!r}')
    return stem + suffix


def render_job(job):
    # This code executes in an isolated background Blender, never in the live scene.
    import bpy
    from mathutils import Vector, Matrix
    config = job['config']
    axes = {'+X': (1,0,0), '-X': (-1,0,0), '+Y': (0,1,0),
            '-Y': (0,-1,0), '+Z': (0,0,1), '-Z': (0,0,-1)}
    try:
        front_axis = Vector(axes[config.get('preview_front_axis', '-Y')])
        up_axis = Vector(axes[config.get('preview_up_axis', '+Z')])
    except KeyError as error:
        raise ValueError('Preview axes must be signed X, Y, or Z') from error
    if abs(front_axis.dot(up_axis)) > 1e-6:
        raise ValueError('Preview front and up axes must be perpendicular')
    basis = Matrix((up_axis.cross(front_axis), -front_axis, up_axis)).transposed()
    scene = bpy.data.scenes[config['scene']] if config.get('scene') else bpy.context.scene
    if bpy.context.window:
        bpy.context.window.scene = scene
    scene.frame_set(config.get('closed', scene.frame_current))
    exclude = set(config.get('exclude', []))
    mechanism = set(config.get('mechanism_hide', []))
    def hide_from_preview(obj):
        obj.hide_render = True
        if obj.animation_data:
            # A visibility action can otherwise unhide an excluded object
            # when Blender reevaluates the scene at render time.
            obj.driver_add('hide_render').driver.expression = 'True'
    for name in exclude | mechanism:
        if name not in scene.objects:
            raise ValueError(f'Object not found in scene {scene.name}: {name}')
    for name in exclude:
        hide_from_preview(scene.objects[name])
    if config.get('include_prefixes'):
        prefixes = tuple(config['include_prefixes'])
        for obj in scene.objects:
            if obj.type not in {'CAMERA', 'LIGHT'} and not obj.name.startswith(prefixes):
                hide_from_preview(obj)
    if config.get('collection'):
        collection = bpy.data.collections.get(config['collection'])
        if collection is None or not any(c == collection for c in scene.collection.children_recursive):
            if collection != scene.collection:
                raise ValueError(f"Collection not found in scene: {config['collection']}")
        include = set(collection.all_objects)
        for obj in scene.objects:
            if obj not in include:
                hide_from_preview(obj)

    # Respect nested collection render visibility when finding drawable geometry.
    visible = set()
    def collect(collection, hidden=False):
        hidden = hidden or collection.hide_render
        if not hidden:
            visible.update(collection.objects)
        for child in collection.children:
            collect(child, hidden)
    collect(scene.collection)
    def layer_hidden(layer, hidden=False):
        hidden = hidden or layer.exclude
        if hidden:
            visible.difference_update(layer.collection.all_objects)
        for child in layer.children:
            layer_hidden(child, hidden)
    layer_hidden(bpy.context.view_layer.layer_collection)

    geometry_types = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME', 'CURVES'}
    def bounds():
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        points = []
        for instance in graph.object_instances:
            obj = instance.object
            owner = instance.parent.original if instance.is_instance and instance.parent else obj.original
            if owner not in visible or owner.hide_render or obj.hide_render or obj.type not in geometry_types:
                continue
            if not instance.show_self:
                continue
            if obj.type in {'CURVE', 'FONT'}:
                # Reopened Blender 5.3 curves can report a conservative box
                # padded by a metre. Fit the rendered surface instead.
                mesh = obj.to_mesh()
                points.extend(instance.matrix_world @ v.co for v in mesh.vertices)
                obj.to_mesh_clear()
            else:
                points.extend(instance.matrix_world @ Vector(p) for p in obj.bound_box)
        if not points:
            raise ValueError('No visible renderable geometry. Check scene, collection and exclusions.')
        lo = Vector([min(p[i] for p in points) for i in range(3)])
        hi = Vector([max(p[i] for p in points) for i in range(3)])
        if (hi - lo).length < 1e-9:
            raise ValueError('Asset has zero-size geometry')
        return points, (lo + hi) / 2, (hi - lo).length

    points, centre, extent = bounds()
    # Standard studio makes scenes without a camera or lights usable too.
    for obj in scene.objects:
        if obj.type == 'LIGHT':
            obj.hide_render = True
    world = bpy.data.worlds.new('Preview_Studio')
    world.use_nodes = True
    scene.world = world
    bg = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
    bg.inputs[0].default_value = (.45, .45, .45, 1)
    bg.inputs[1].default_value = .45
    studio_lights = []
    for index, direction in enumerate([(1, -1, 2), (-2, -1, 1), (1, 2, 1.5), (0, 0, -2)]):
        data = bpy.data.lights.new(f'Preview_Light_{index}', 'AREA')
        data.energy = extent ** 2 * (45 if index != 3 else 22)
        data.size = extent * 1.4
        light = bpy.data.objects.new(data.name, data)
        scene.collection.objects.link(light)
        studio_lights.append(light)
        light.location = centre + (basis @ Vector(direction)).normalized() * extent * 1.8
        light.rotation_euler = (centre - light.location).to_track_quat('-Z', 'Y').to_euler()
    optical_names = config.get('stereo') or ([config['camera']] if config.get('camera') else [])
    if optical_names:
        for name in optical_names:
            if name not in scene.objects or scene.objects[name].type != 'CAMERA':
                raise ValueError(f'Camera not found in scene: {name}')
        camera = scene.objects.get(optical_names[0])
        if camera is None or camera.type != 'CAMERA':
            raise ValueError(f"Camera not found in scene: {config['camera']}")
        camera_data = camera.data
    else:
        camera_data = bpy.data.cameras.new('Preview_Camera')
        camera_data.type = 'ORTHO'
        camera = bpy.data.objects.new('Preview_Camera', camera_data)
        scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.engine = config.get('preview_engine', 'BLENDER_EEVEE')
    if scene.render.engine == 'CYCLES':
        scene.cycles.device = config.get('preview_device', 'CPU')
        scene.cycles.samples = config.get('preview_samples', 24)
        scene.cycles.use_denoising = True
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.use_border = False
    scene.render.resolution_percentage = 100
    if not optical_names:
        scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.film_transparent = True
    if hasattr(scene.render.image_settings, 'media_type'):
        scene.render.image_settings.media_type = 'IMAGE'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    tiles = Path(job['tiles'])
    tiles.mkdir(parents=True, exist_ok=True)
    manifest = {'single': [], 'scene': scene.name, 'bounds_diagonal': extent}

    if config.get('crop'):
        if not optical_names or job.get('video'):
            raise ValueError('Crop requires an existing camera still view')
        x0, y0, x1, y1 = config['crop']
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError('Crop bounds must satisfy 0 <= min < max <= 1')
        scene.render.use_border = True
        scene.render.use_crop_to_border = True
        scene.render.border_min_x, scene.render.border_min_y = x0, y0
        scene.render.border_max_x, scene.render.border_max_y = x1, y1

    # Render the existing optical pose and projection without auto-framing it.
    if optical_names and not job.get('video'):
        stems = ['stereo_left', 'stereo_right'] if config.get('stereo') else ['camera_view']
        for name, stem in zip(optical_names, stems):
            scene.camera = scene.objects[name]
            scene.render.filepath = str(tiles / f'{stem}.png')
            bpy.ops.render.render(write_still=True, scene=scene.name)
            manifest['single'].append(stem)
        manifest['cameras'] = optical_names
        manifest['stereo'] = bool(config.get('stereo'))
        manifest['frame'] = scene.frame_current
        (tiles / 'manifest.json').write_text(json.dumps(manifest, indent=2))
        return

    def fit_camera(points, centre, length, azimuth, elevation, width, height):
        a, e = math.radians(azimuth), math.radians(elevation)
        direction = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
        camera.location = centre + (basis @ direction) * length * 2
        rotation = (basis @ (-direction).to_track_quat('-Z', 'Y').to_matrix()).to_quaternion()
        camera.rotation_euler = rotation.to_euler()
        right, up = rotation @ Vector((1, 0, 0)), rotation @ Vector((0, 1, 0))
        xs = [(p - centre).dot(right) for p in points]
        ys = [(p - centre).dot(up) for p in points]
        # Fit relative to the camera target, including asymmetric projected bounds.
        camera_data.ortho_scale = max(2 * max(map(abs, xs)),
                                     2 * max(map(abs, ys)) * width / height, length * .03) * 1.15
        camera_data.clip_start = max(length * .0001, 1e-6)
        camera_data.clip_end = length * 10
        scene.render.resolution_x, scene.render.resolution_y = width, height

    def render(name, azimuth, elevation, width=480, height=480):
        fit_camera(*bounds(), azimuth, elevation, width, height)
        path = tiles / f'{name}.png'
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        return path

    if job.get('video'):
        if optical_names and config.get('video_resolution'):
            width, height = config['video_resolution']
            if width <= 0 or height <= 0 or width % 2 or height % 2:
                raise ValueError('Video resolution must contain positive even dimensions')
            old_aspect = scene.render.resolution_x / scene.render.resolution_y
            if abs(width / height - old_aspect) > 1e-6:
                raise ValueError('Video resolution must preserve the optical image aspect ratio')
            scene.render.resolution_x, scene.render.resolution_y = width, height
        start, end = scene.frame_start, scene.frame_end
        if end <= start:
            raise ValueError('Animation requires at least two frames in the scene timeline')
        low = Vector((float('inf'),) * 3)
        high = Vector((float('-inf'),) * 3)
        # Frame the full animation once: no zooming or camera jitter during jaw movement.
        for frame in range(start, end + 1):
            scene.frame_set(frame)
            pts, _, _ = bounds()
            for point in pts:
                for axis in range(3):
                    low[axis] = min(low[axis], point[axis])
                    high[axis] = max(high[axis], point[axis])
        centre = (low + high) / 2
        extent = (high - low).length
        corners = [Vector((x, y, z)) for x in [low.x, high.x]
                   for y in [low.y, high.y] for z in [low.z, high.z]]
        if not optical_names:
            fit_camera(corners, centre, extent, 35, 45, 1280, 720)
        for index, (light, direction) in enumerate(zip(studio_lights,
                [(1, -1, 2), (-2, -1, 1), (1, 2, 1.5), (0, 0, -2)])):
            light.location = centre + (basis @ Vector(direction)).normalized() * extent * 1.8
            light.rotation_euler = (centre - light.location).to_track_quat('-Z', 'Y').to_euler()
            light.data.energy = extent ** 2 * (45 if index != 3 else 22)
            light.data.size = extent * 1.4
        scene.frame_set(start)
        scene.render.fps = 24
        scene.render.fps_base = 1
        scene.frame_step = 1
        scene.render.film_transparent = False
        bg.inputs[0].default_value = (*config.get('video_world_color', [.55, .55, .55]), 1)
        bg.inputs[1].default_value = 1.0
        if hasattr(scene.render.image_settings, 'media_type'):
            media = scene.render.image_settings.bl_rna.properties['media_type'].enum_items
            scene.render.image_settings.media_type = next(e.identifier for e in media if e.identifier in {'VIDEO', 'MOVIE'})
        scene.render.image_settings.file_format = 'FFMPEG'
        scene.render.image_settings.color_mode = 'RGB'
        scene.render.ffmpeg.format = 'MPEG4'
        scene.render.ffmpeg.codec = 'H264'
        scene.render.ffmpeg.constant_rate_factor = 'HIGH'
        scene.render.ffmpeg.audio_codec = 'NONE'
        if hasattr(scene, 'eevee') and hasattr(scene.eevee, 'taa_render_samples'):
            scene.eevee.taa_render_samples = 32
        scene.render.filepath = str(tiles / 'animation.mp4')
        bpy.ops.render.render(animation=True, scene=scene.name)
        (tiles / 'video_info.json').write_text(json.dumps({
            'start': start, 'end': end, 'fps': 24, 'frames': end - start + 1,
            'duration_seconds': (end - start + 1) / 24,
            'resolution': [scene.render.resolution_x, scene.render.resolution_y], 'codec': 'H264'}))
        return

    for style, offset in ([] if job.get('single') else [('front', 0), ('diag', 45)]):
        manifest[style] = []
        for index, (azimuth, elevation) in enumerate(VIEWS):
            azimuth = (azimuth + offset) % 360
            path = render(f'{style}_{index}', azimuth, elevation)
            manifest[style].append(dict(file=str(path), azimuth_deg=azimuth, elevation_deg=elevation))
    angles = config.get('preview_angles', [35, 40])
    resolution = config.get('preview_resolution', [1200, 1000])
    render('perspective', *angles, *resolution)
    manifest['single'].append('perspective')
    if config.get('opened') is not None:
        scene.frame_set(config['opened'])
        render('open', 35, 40, 1200, 1000)
        manifest['single'].append('open')
        if mechanism:
            for name in mechanism:
                scene.objects[name].hide_render = True
            render('mechanism_open', 35, 40, 1200, 1000)
            manifest['single'].append('mechanism_open')
    (tiles / 'manifest.json').write_text(json.dumps(manifest, indent=2))


def compose(job):
    from PIL import Image, ImageDraw, ImageFont
    tiles, output = Path(job['tiles']), Path(job['output'])
    manifest = json.loads((tiles / 'manifest.json').read_text())
    if not job.get('output_file'):
        output.mkdir(parents=True, exist_ok=True)
    try:
        font = ImageFont.truetype('DejaVuSans-Bold.ttf', 22)
    except OSError:
        font = ImageFont.load_default()
    def flatten(path):
        with Image.open(path) as source:
            image = source.convert('RGBA')
        background = Image.new('RGBA', image.size, (*job['config'].get('preview_background_rgb', [185,187,189]), 255))
        background.alpha_composite(image)
        return background.convert('RGB')
    if job.get('output_file'):
        if len(manifest['single']) != 1 or 'front' in manifest or 'diag' in manifest:
            raise ValueError('A JPG output path requires exactly one rendered image')
        output.parent.mkdir(parents=True, exist_ok=True)
        flatten(tiles / f"{manifest['single'][0]}.png").save(output, quality=95, subsampling=0)
        return
    for style in [s for s in ['front', 'diag'] if s in manifest]:
        sheet = Image.new('RGB', (1440, 960))
        for index, panel in enumerate(manifest[style]):
            image = flatten(panel['file'])
            ImageDraw.Draw(image).text((10, 10), f"az{panel['azimuth_deg']} el{panel['elevation_deg']}",
                                      font=font, fill=(245, 45, 40))
            sheet.paste(image, ((index % 3) * 480, (index // 3) * 480))
        sheet.save(output / output_filename(job['config'], style), quality=95, subsampling=0)
    for name in manifest['single']:
        flatten(tiles / f'{name}.png').save(output / output_filename(job['config'], name), quality=95, subsampling=0)
    if manifest.get('stereo'):
        left, right = [flatten(tiles / f'{name}.png') for name in manifest['single']]
        sheet = Image.new('RGB', (left.width + right.width, max(left.height, right.height) + 42), (18, 23, 28))
        sheet.paste(left, (0, 42)); sheet.paste(right, (left.width, 42))
        draw = ImageDraw.Draw(sheet)
        for x, label in [(14, 'LEFT'), (left.width + 14, 'RIGHT')]:
            draw.text((x, 9), f"{label} | frame {manifest['frame']} | ideal pinhole", fill=(210, 240, 230), font=font)
        sheet.save(output / output_filename(job['config'], 'stereo_pair'), quality=95, subsampling=0)


def compose_video_job(job):
    """Place two synchronized movies side by side without cropping either view."""
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x, scene.render.resolution_y = 2560, 760
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.use_sequencer = True
    scene.render.use_compositing = False
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    editor = scene.sequence_editor_create()
    movies = []
    for index, path in enumerate(job['videos']):
        movie = editor.strips.new_movie(job['labels'][index], path, index + 1, 1,
                                       fit_method='ORIGINAL')
        movie.blend_type = 'ALPHA_OVER'
        element = movie.elements[0]
        scale = min(1280 / element.orig_width, 720 / element.orig_height)
        movie.transform.scale_x = movie.transform.scale_y = scale
        movie.transform.offset_x = -640 if index == 0 else 640
        movie.transform.offset_y = -20
        movies.append(movie)
    frame_counts = [int(m.frame_final_duration) for m in movies]
    fps = movies[0].fps
    if len(set(frame_counts)) != 1 or any(abs(m.fps - fps) > .001 for m in movies):
        raise ValueError('Composite inputs must have identical frame counts and frame rates')
    if fps <= 0:
        raise ValueError('Input video has no valid frame rate')
    scene.render.fps = round(fps)
    scene.render.fps_base = round(fps) / fps
    scene.frame_start, scene.frame_end = 1, frame_counts[0]
    for index, label in enumerate(job['labels']):
        title = editor.strips.new_effect('Title ' + label, 'TEXT', index + 3, 1,
                                         length=frame_counts[0])
        title.text = label
        title.font_size = 24
        title.color = (.78, .93, .88, 1)
        title.location = (.25 + .5 * index, 740 / 760)
        title.anchor_x = title.anchor_y = 'CENTER'
        title.blend_type = 'ALPHA_OVER'
    if hasattr(scene.render.image_settings, 'media_type'):
        media = scene.render.image_settings.bl_rna.properties['media_type'].enum_items
        scene.render.image_settings.media_type = next(e.identifier for e in media if e.identifier in {'VIDEO', 'MOVIE'})
    scene.render.image_settings.file_format = 'FFMPEG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.ffmpeg.format = 'MPEG4'
    scene.render.ffmpeg.codec = 'H264'
    scene.render.ffmpeg.constant_rate_factor = 'HIGH'
    scene.render.ffmpeg.audio_codec = 'NONE'
    scene.render.filepath = job['output']
    bpy.ops.render.render(animation=True, scene=scene.name)


def render_captures(job):
    """Render configured camera/frame pairs with the authored scene lighting."""
    import bpy
    profile = job['capture_profile']
    scene = bpy.data.scenes[profile['scene']]
    bpy.context.window.scene = scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = profile.get('samples', 32)
    scene.cycles.use_denoising = True
    gpu = False
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        prefs.compute_device_type = 'OPTIX'
        prefs.get_devices()
        for device in prefs.devices:
            device.use = device.type == 'OPTIX'
            gpu |= device.use
        if gpu:
            scene.cycles.device = 'GPU'
    except (TypeError, RuntimeError):
        pass
    if profile.get('device') == 'GPU' and not gpu:
        raise RuntimeError('GPU capture requested but no OptiX device is available')
    if profile.get('device') == 'CPU':
        scene.cycles.device = 'CPU'
    print('CAPTURE_DEVICE', scene.cycles.device, flush=True)
    if profile.get('light_energy_scale') is not None:
        for obj in scene.objects:
            if obj.type == 'LIGHT':
                obj.data = obj.data.copy()
                obj.data.energy *= profile['light_energy_scale']
    if profile.get('background_rgb'):
        # Only camera rays see the neutral background; lighting is preserved.
        scene.world = scene.world.copy()
        nodes, links = scene.world.node_tree.nodes, scene.world.node_tree.links
        output_node = next(n for n in nodes if n.type == 'OUTPUT_WORLD')
        original = output_node.inputs['Surface'].links[0].from_socket
        ray = nodes.new('ShaderNodeLightPath')
        bg = nodes.new('ShaderNodeBackground')
        def linear(v):
            v = v / 255
            return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
        bg.inputs['Color'].default_value = (*map(linear, profile['background_rgb']), 1)
        mix = nodes.new('ShaderNodeMixShader')
        links.new(ray.outputs['Is Camera Ray'], mix.inputs[0])
        links.new(original, mix.inputs[1])
        links.new(bg.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], output_node.inputs['Surface'])
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.look = 'None'
        scene.view_settings.exposure = 0
        scene.view_settings.gamma = 1
        scene.render.film_transparent = False
    scene.render.image_settings.file_format = 'JPEG'
    scene.render.image_settings.quality = 95
    output = Path(job['output'])
    output.mkdir(parents=True, exist_ok=True)
    for capture in profile['captures']:
        if profile.get('capture_names') and capture['name'] not in profile['capture_names']:
            continue
        stem = capture['name']
        if Path(stem).name != stem or stem in {'.', '..'}:
            raise ValueError('Capture names must be filename stems')
        cam = scene.objects[capture['camera']]
        if cam.type != 'CAMERA':
            raise ValueError(f'Not a camera: {cam.name}')
        scene.camera = cam
        scene.frame_set(capture['frame'])
        scene.render.resolution_x, scene.render.resolution_y = capture.get('resolution', profile.get('resolution', [1920, 1080]))
        scene.render.resolution_percentage = 100
        scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
        scene.render.filepath = str(output / (stem + '.jpg'))
        bpy.ops.render.render(write_still=True)
        print('CAPTURE_SAVED', stem, flush=True)
    for video in profile.get('videos', []):
        stem = video['name']
        if Path(stem).name != stem or stem in {'.', '..'}:
            raise ValueError('Video names must be filename stems')
        scene.camera = scene.objects[video['camera']]
        scene.render.engine = video.get('engine', scene.render.engine)
        scene.render.resolution_x, scene.render.resolution_y = video.get('resolution', profile.get('resolution', [1920, 1080]))
        scene.frame_start = video.get('first_frame', scene.frame_start)
        scene.frame_end = video.get('last_frame', scene.frame_end)
        scene.frame_step = 1
        scene.render.fps = video.get('fps', 24)
        if video.get('orbit_degrees'):
            from mathutils import Vector, Matrix
            import math
            cam = scene.camera
            start = cam.location.copy()
            target = Vector(video['orbit_target'])
            for frame, angle in [(scene.frame_start, 0), (scene.frame_end, video['orbit_degrees'])]:
                cam.location = target + Matrix.Rotation(math.radians(angle), 3, 'Z') @ (start - target)
                cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()
                cam.keyframe_insert('location', frame=frame)
                cam.keyframe_insert('rotation_euler', frame=frame)
        scene.render.fps_base = 1
        scene.render.film_transparent = False
        if hasattr(scene.render.image_settings, 'media_type'):
            media = scene.render.image_settings.bl_rna.properties['media_type'].enum_items
            scene.render.image_settings.media_type = next(e.identifier for e in media if e.identifier in {'VIDEO', 'MOVIE'})
        scene.render.image_settings.file_format = 'FFMPEG'
        scene.render.image_settings.color_mode = 'RGB'
        scene.render.ffmpeg.format = 'MPEG4'
        scene.render.ffmpeg.codec = 'H264'
        scene.render.ffmpeg.constant_rate_factor = 'HIGH'
        scene.render.ffmpeg.audio_codec = 'NONE'
        scene.render.filepath = str(output / (stem + '.mp4'))
        bpy.ops.render.render(animation=True, scene=scene.name)
        print('VIDEO_SAVED', stem, scene.frame_end - scene.frame_start + 1, flush=True)
    (output / 'capture_manifest.json').write_text(json.dumps(profile, indent=2) + '\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--asset', type=Path, help='Any .blend asset path')
    group.add_argument('--batch-config', type=Path, help='JSON asset profiles to render sequentially')
    group.add_argument('--version', choices=['v1', 'v2', 'all'], help='Compatibility shortcut for fixture profiles')
    group.add_argument('--captures', type=Path, help='JSON camera/frame capture list; preserves authored scene lighting')
    group.add_argument('--compose-videos', nargs=2, type=Path, metavar=('OVERVIEW', 'CAMERA'), help='Compose two existing synchronized videos side by side')
    parser.add_argument('--labels', nargs=2, default=['OVERVIEW', 'CAMERA'], help='Panel titles for --compose-videos')
    parser.add_argument('--scene', help='Scene name; default is the active scene in the .blend')
    parser.add_argument('--camera', help='Render camera_view.jpg through an existing camera, retaining its pose and projection')
    parser.add_argument('--crop', nargs=4, type=float, metavar=('XMIN','YMIN','XMAX','YMAX'), help='Crop an existing-camera still in normalized image coordinates; lower-left origin')
    parser.add_argument('--stereo', nargs=2, metavar=('LEFT', 'RIGHT'), help='Render synchronized left/right views and a side-by-side JPG')
    parser.add_argument('--collection', help='Render only this collection and its descendants')
    parser.add_argument('--exclude', action='append', default=[], help='Object name to hide; repeatable')
    parser.add_argument('--frame', type=int, help='Frame to render')
    parser.add_argument('--output', type=Path, help='Result directory, a JPG for single views, or an MP4 for --video; project paths must be under outputs/')
    parser.add_argument('--video', action='store_true', help='Render the full timeline as a 1280x720 H.264 MP4 at 24 fps')
    parser.add_argument('--single', action='store_true', help='Render only perspective.jpg, skipping multi-view sheets')
    parser.add_argument('--blender')
    parser.add_argument('--job', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.job:
        job = json.loads(args.job.read_text())
        if job.get('capture_profile'):
            render_captures(job)
        elif job.get('compose_videos'):
            compose_video_job(job)
        else:
            render_job(job)
        return
    # GUI previews also occupy the GPU; reject overlapping application instances.
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        try:cmd=(proc/'cmdline').read_bytes();exe=cmd.split(b'\0')[0].decode()
        except (OSError,UnicodeError):continue
        # The ROS 2 CLI daemon runs on Isaac's Python but never uses the GPU.
        if b'ros2cli.daemon' in cmd:continue
        if Path(exe).name=='blender' or '/isaacsim/kit/' in exe:
            parser.error(f'Close existing Blender/Isaac Sim process first: {proc.name}')
    if args.captures:
        profile = json.loads(args.captures.read_text())
        asset = (ROOT / profile['asset']).resolve()
        if not asset.is_file() or asset.suffix != '.blend':
            parser.error(f'Existing .blend required: {asset}')
        output = resolve_output(asset, profile, args.output)
        executable = resolve_executable('blender',args.blender)
        with tempfile.TemporaryDirectory(prefix='icra-captures-') as temporary:
            job_file = Path(temporary) / 'job.json'
            job_file.write_text(json.dumps({'capture_profile': profile, 'output': str(output)}))
            subprocess.run([executable, '--background', str(asset), '--threads', '4',
                            '--python-exit-code', '1', '--python', str(Path(__file__).resolve()),
                            '--', '--job', str(job_file)], check=True)
        return
    if args.compose_videos:
        if not args.output or args.output.suffix.lower() != '.mp4':
            parser.error('--compose-videos requires --output FILE.mp4')
        if args.video or args.stereo or args.camera or args.single or args.frame is not None:
            parser.error('--compose-videos uses existing movies, without render options')
        videos = [p.resolve() for p in args.compose_videos]
        output = args.output.resolve()
        if not all(p.is_file() for p in videos):
            parser.error('Both input movies must exist')
        if output in videos:
            parser.error('Composite output must differ from its inputs')
        if output.is_relative_to((ROOT / 'assets').resolve()):
            parser.error('Render results must not be written into assets/.')
        if output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / 'outputs'):
            parser.error('Project render results must be under outputs/')
        executable = resolve_executable('blender',args.blender)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='icra-video-compose-') as temporary:
            staged = Path(temporary) / 'composite.mp4'
            job_file = Path(temporary) / 'job.json'
            job_file.write_text(json.dumps({'compose_videos': True, 'videos': list(map(str, videos)),
                                            'labels': args.labels, 'output': str(staged)}))
            command = [executable, '--background', '--factory-startup', '--threads', '2',
                       '--python-exit-code', '1', '--python', str(Path(__file__).resolve()),
                       '--', '--job', str(job_file)]
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if result.returncode:
                print(result.stdout[-6000:], file=sys.stderr)
                result.check_returncode()
            if not staged.is_file() or staged.stat().st_size == 0:
                raise RuntimeError('Blender did not produce the composite movie')
            pending = output.parent / ('.' + output.name + '.tmp')
            shutil.copy2(staged, pending)
            pending.replace(output)
        print(f'Saved synchronized composite: {output}')
        return
    if not args.asset and not args.version and not args.batch_config:
        parser.error('Specify --asset, --version or --batch-config')
    if args.crop and (not args.camera or args.video or args.compose_videos):
        parser.error('--crop requires --camera for a still image')
    if args.video and args.frame is not None:
        parser.error('--frame applies to stills; --video uses the complete timeline')
    if args.video and args.single:
        parser.error('--single is a still-image option')
    if args.stereo and (args.camera or args.video):
        parser.error('--stereo is a still pair; use --camera NAME --video for an individual camera movie')
    if args.version == 'all' and args.output:
        parser.error('--output requires a single asset/version to avoid overwriting images')
    profiles = json.loads(PROFILE_FILE.read_text()) if PROFILE_FILE.exists() else {}
    chosen = [profiles[v] for v in ['v1', 'v2']] if args.version == 'all' else (
        [profiles[args.version]] if args.version else [])
    if args.batch_config:
        chosen = json.loads(args.batch_config.read_text())['assets']
        if not chosen:
            parser.error('Batch profile contains no assets')
        if len(chosen) > 1 and args.output:
            parser.error('A batch with multiple assets must use its configured output paths')
    if args.asset:
        asset = args.asset.resolve()
        matched = next((p for p in profiles.values()
                        if any((ROOT / name).resolve() == asset
                               for name in [p['asset'], *p.get('aliases', [])])), {})
        chosen = [{**matched, 'asset': str(asset)}]
    from PIL import Image, ImageDraw, ImageFont  # preflight before rendering
    executable = resolve_executable('blender',args.blender)
    jobs = []
    for profile in chosen:
        asset = (ROOT / profile['asset']).resolve()
        if asset.suffix.lower() != '.blend' or not asset.is_file():
            parser.error(f'Existing .blend required: {asset}')
        config = dict(profile)
        for key in ['scene', 'collection', 'camera', 'stereo']:
            if getattr(args, key):
                config[key] = getattr(args, key)
        if args.crop:
            config['crop'] = args.crop
        config['exclude'] = list(dict.fromkeys(config.get('exclude', []) + args.exclude))
        if args.frame is not None:
            config['closed'] = args.frame
        try:
            output = resolve_output(asset, config, args.output)
            for name in config.get('output_names', {}):
                output_filename(config, name)
        except ValueError as error:
            parser.error(str(error))
        output_file = bool(args.output and output.suffix.lower() in {'.jpg', '.jpeg'})
        video_file = bool(args.output and output.suffix.lower() == '.mp4')
        if video_file and not args.video:
            parser.error('An MP4 output path requires --video')
        if output_file and args.stereo:
            parser.error('--stereo needs an output directory for left, right and combined images')
        if output_file and (args.video or not (args.single or config.get('camera'))):
            parser.error('A JPG output path requires --single or --camera, without --video')
        if (output_file or video_file) and output.is_dir():
            parser.error(f'Expected an image file, but this path is a directory: {output}')
        if args.single:
            config.pop('opened', None)
        jobs.append(dict(asset=str(asset), config=config, output=str(output), video=args.video, single=args.single, output_file=output_file, video_file=video_file))
    for job in jobs:
        with tempfile.TemporaryDirectory(prefix='icra-preview-') as temporary:
            job['tiles'] = str(Path(temporary) / 'tiles')
            job_file = Path(temporary) / 'job.json'
            job_file.write_text(json.dumps(job))
            command = [executable, '--background', job['asset'], '--threads', '2',
                       '--python-exit-code', '1', '--python', str(Path(__file__).resolve()),
                       '--', '--job', str(job_file)]
            print(f"Rendering {job['asset']}", flush=True)
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if result.returncode:
                print(result.stdout[-6000:], file=sys.stderr)
                result.check_returncode()
            if job['video']:
                movie = Path(job['tiles']) / 'animation.mp4'
                if not movie.is_file() or movie.stat().st_size == 0:
                    raise RuntimeError('Blender did not produce animation.mp4')
                output = Path(job['output'])
                destination = output if job.get('video_file') else output / output_filename(job['config'], 'animation', '.mp4')
                destination.parent.mkdir(parents=True, exist_ok=True)
                staging = destination.parent / ('.' + destination.name + '.tmp')
                shutil.copy2(movie, staging)
                staging.replace(destination)
                info = json.loads((Path(job['tiles']) / 'video_info.json').read_text())
                print(f"Saved {destination}: {info['frames']} frames, {info['duration_seconds']:.2f}s", flush=True)
            else:
                compose(job)
        if not job['video']:
            print(f"Saved final images: {job['output']}", flush=True)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else None)
