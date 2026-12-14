#!/usr/bin/env python3
"""Open the assembled booth in Isaac Sim; optionally capture and validate it.

Run with Isaac Sim's python.sh, not system Python.
Default: visible GUI. --headless --capture: verify and exit after captures.
"""
import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
import time
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from assets.storage import require_asset_storage
from runtime_paths import display_path
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--config', type=Path, default=ROOT / 'config/booth/banquet_booth.json')
parser.add_argument('--headless', action='store_true')
parser.add_argument('--capture', action='store_true')
parser.add_argument('--video', action='store_true', help='Render configured video clips or the full timeline to H.264 MP4')
parser.add_argument('--clip', action='append', help='Render only these configured MP4 filenames; repeat as needed')
parser.add_argument('--ffmpeg', default=shutil.which('ffmpeg'))
parser.add_argument('--keep-open', action='store_true')
args, unknown = parser.parse_known_args()
C = json.loads(args.config.read_text())
IC = C.get('isaac', {})
capture_resolution = tuple(IC.get('capture_resolution', [1600, 900]))
for proc in Path('/proc').iterdir():
    if not proc.name.isdigit() or int(proc.name) == os.getpid():
        continue
    try:
        executable = (proc / 'cmdline').read_bytes().split(b'\0')[0].decode()
    except (OSError, UnicodeError):
        continue
    if Path(executable).name == 'blender' or '/isaacsim/kit/' in executable:
        raise RuntimeError(f'Close the existing Blender/Isaac Sim process first: {proc.name}')
if args.video and not args.ffmpeg:
    parser.error('--video requires --ffmpeg PATH or ffmpeg on PATH')
source = ROOT / C['usd_dir'] / 'banquet.usdc'
stage_file = source.with_name('banquet_isaac.usda')
require_asset_storage(ROOT, stage_file)
output = ROOT / C['output_dir'] / 'isaacsim'
output.mkdir(parents=True, exist_ok=True)
if not source.exists():
    raise FileNotFoundError('Build the booth first: ' + str(source))

from isaacsim import SimulationApp
app = SimulationApp({'headless': args.headless, 'width': capture_resolution[0], 'height': capture_resolution[1],
                     'window_width': 1600, 'window_height': 1000,
                     'renderer': 'RayTracedLighting', 'anti_aliasing': 3, 'limit_cpu_threads': 8})
def fail_stage(kind, error, trace):
    import traceback
    traceback.print_exception(kind, error, trace)
    app.close(exit_code=1)

sys.excepthook = fail_stage

import carb
import omni.usd
import omni.timeline
from pxr import Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade, UsdUtils, Sdf, Gf
from omni.kit.viewport.utility import get_active_viewport

settings = carb.settings.get_settings()
settings.set('/rtx/rendermode', 'RayTracedLighting')
settings.set('/rtx/post/tonemap/op', 4)
settings.set('/rtx/post/tonemap/filmIso', 100.0)
settings.set('/rtx/post/tonemap/whitepoint', 6500.0)
settings.set('/rtx/post/aa/op', 3)

# A small integration layer keeps the exported Blender source separate.
if not stage_file.exists():
    stage = Usd.Stage.CreateNew(str(stage_file))
    stage.GetRootLayer().subLayerPaths = ['banquet.usdc']
    stage.SetDefaultPrim(stage.GetPrimAtPath('/World'))
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    stage.SetStartTimeCode(1)
    stage.SetEndTimeCode(C['frames'])
    stage.SetTimeCodesPerSecond(C['fps'])
    stage.SetFramesPerSecond(C['fps'])
    physics = UsdPhysics.Scene.Define(stage, '/World/PhysicsScene')
    physics.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
    physics.CreateGravityMagnitudeAttr(9.81)
    # Floor collider only: robot links retain authored kinematic transforms.
    for prim in stage.Traverse():
        if prim.IsA(UsdGeom.Mesh) and 'Booth_Floor' in str(prim.GetPath()):
            UsdPhysics.CollisionAPI.Apply(prim)
    dome = UsdLux.DomeLight.Define(stage, '/World/Isaac_Ambient')
    dome.CreateIntensityAttr(180)
    dome.CreateColorAttr(Gf.Vec3f(.65, .73, 1))
    stage.GetRootLayer().customLayerData = {'scope': C['assumptions'], 'source': 'Blender assembly; adopted project assets'}
    stage.GetRootLayer().Save()

# Restore orthographic view cameras omitted by Blender's USD camera exporter.
stage = Usd.Stage.Open(str(stage_file))
stage.SetStartTimeCode(1)
stage.SetEndTimeCode(C['frames'])
stage.SetTimeCodesPerSecond(C['fps'])
stage.SetFramesPerSecond(C['fps'])
for prim in stage.Traverse():
    if prim.IsA(UsdGeom.Mesh) and 'Booth_Floor' in str(prim.GetPath()):
        UsdPhysics.CollisionAPI.Apply(prim)
dome = UsdLux.DomeLight.Define(stage, '/World/Isaac_Ambient')
dome.CreateIntensityAttr(IC.get('dome_intensity', 400))
dome.CreateColorAttr(Gf.Vec3f(.9, .93, 1))
key = UsdLux.RectLight.Define(stage, '/World/Isaac_Key')
key.CreateWidthAttr(7)
key.CreateHeightAttr(3)
key.CreateIntensityAttr(IC.get('key_intensity', 1600))
key.CreateColorAttr(Gf.Vec3f(1, .94, .87))
xf = UsdGeom.Xformable(key)
xf.ClearXformOpOrder()
xf.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(-1, -3, 4.5), Gf.Vec3d(.2, 0, .6), Gf.Vec3d(0, 0, 1)).GetInverse())
score_light = UsdLux.DiskLight.Define(stage, '/World/Isaac_Scoring_Light')
score_light.CreateRadiusAttr(.055)
score_light.CreateIntensityAttr(IC.get('scoring_intensity', 14000))
score_light.CreateColorAttr(Gf.Vec3f(1, .96, .9))
xf = UsdGeom.Xformable(score_light)
xf.ClearXformOpOrder()
xf.AddTranslateOp().Set(Gf.Vec3d(C['scoring_offset_m'][0] - .06, C['scoring_offset_m'][1] - .03, 1.18))
for entry in json.loads(source.with_suffix('.cameras.json').read_text()):
    if entry['projection'] != 'ORTHO':
        continue
    cam = UsdGeom.Camera.Define(stage, '/World/' + entry['name'] + '/Camera')
    cam.CreateProjectionAttr(UsdGeom.Tokens.orthographic)
    cam.CreateHorizontalApertureAttr(entry['ortho_scale'] * 10)
    cam.CreateVerticalApertureAttr(entry['ortho_scale'] * 10 / entry['aspect'])
    cam.CreateClippingRangeAttr(Gf.Vec2f(*entry['clip']))
    for name,value in [('exposure:fStop',5.),('exposure:responsivity',1.1026709),('exposure:time',.02)]:
        cam.GetPrim().CreateAttribute(name,Sdf.ValueTypeNames.Float).Set(value)
# Explicit presentation views are configuration-owned, not manual USD edits.
for entry in IC.get('camera_overrides', []):
    cam = UsdGeom.Camera.Define(stage, '/World/' + entry['name'])
    cam.CreateProjectionAttr(UsdGeom.Tokens.orthographic)
    cam.CreateHorizontalApertureAttr(entry['ortho_width_m'] * 10)
    cam.CreateVerticalApertureAttr(entry['ortho_width_m'] * 10 / entry['aspect'])
    cam.CreateClippingRangeAttr(Gf.Vec2f(.0001, 100))
    xf = UsdGeom.Xformable(cam)
    xf.ClearXformOpOrder()
    xf.AddTransformOp(opSuffix='presentationView').Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(*entry['eye_m']), Gf.Vec3d(*entry['target_m']), Gf.Vec3d(*entry.get('up', [0,0,1]))).GetInverse())
for case in C['scoring_cases']:
    prim = stage.GetPrimAtPath('/World/Score_Dalgona_' + case['sample'])
    visibility = UsdGeom.Imageable(prim).CreateVisibilityAttr()
    for frame in range(1, C['frames'] + 1):
        visible = case['first_frame'] <= frame <= case['last_frame']
        visibility.Set(UsdGeom.Tokens.inherited if visible else UsdGeom.Tokens.invisible, frame)
    # Hidden Blender objects can carry stale dependency-graph transforms on export.
    position = Gf.Vec3d(C['scoring_offset_m'][0] - .06, C['scoring_offset_m'][1] - .03, C['scoring_offset_m'][2] + .828)
    if prim.HasAttribute('xformOp:translate'):
        prim.GetAttribute('xformOp:translate').Set(position)
    else:
        xf=UsdGeom.Xformable(prim)
        transform=xf.GetLocalTransformation()
        transform.SetTranslateOnly(position)
        xf.ClearXformOpOrder()
        xf.AddTransformOp(opSuffix='scoringPlacement').Set(transform)
# Character graphics are opaque cutouts, not transparent glass. In Preview
# Surface, alpha alone can retain a specular response over the entire quad.
for entry in C.get('design', {}).get('characters', []):
    prim = stage.GetPrimAtPath('/World/' + entry['name'])
    for mesh in Usd.PrimRange(prim):
        if not mesh.IsA(UsdGeom.Mesh):
            continue
        material, _ = UsdShade.MaterialBindingAPI(mesh).ComputeBoundMaterial()
        for child in Usd.PrimRange(material.GetPrim()):
            if child.IsA(UsdShade.Shader):
                shader = UsdShade.Shader(child)
                if shader.GetIdAttr().Get() == 'UsdPreviewSurface':
                    shader.CreateInput('opacityThreshold', Sdf.ValueTypeNames.Float).Set(.5)
for prim in stage.Traverse():
    if prim.IsA(UsdGeom.Camera):
        for name,value in [('exposure:fStop',5.),('exposure:responsivity',1.1026709),('exposure:time',.02)]:
            prim.CreateAttribute(name,Sdf.ValueTypeNames.Float).Set(value)
stage.GetRootLayer().Save()

print('ISAAC_OPENING_STAGE', flush=True)
context = omni.usd.get_context()
assert context.open_stage(str(stage_file)), 'Failed to open USD stage'
print('ISAAC_STAGE_OPENED', flush=True)
for _ in range(20):
    app.update()
deadline = time.monotonic() + 180
while context.get_stage_loading_status()[2] > 0 and time.monotonic() < deadline:
    app.update()
print('ISAAC_STAGE_SETTLED', flush=True)
stage = context.get_stage()
cameras = [p for p in stage.Traverse() if p.IsA(UsdGeom.Camera)]
def camera_path(name):
    matches = [p for p in cameras if p.GetName() == name or name in str(p.GetPath()).split('/')]
    if len(matches) != 1:
        raise ValueError((name, [str(p.GetPath()) for p in matches]))
    return str(matches[0].GetPath())

front = camera_path('Booth_Front')
viewport = get_active_viewport()
if viewport:
    viewport.set_active_camera(front)
    viewport.set_texture_resolution(capture_resolution)
timeline = omni.timeline.get_timeline_interface()
timeline.set_start_time(1 / C['fps'])
timeline.set_end_time(C['frames'] / C['fps'])
timeline.set_current_time(1 / C['fps'])
timeline.set_looping(True)
animated = [str(p.GetPath()) for p in stage.Traverse()
            if any(a.GetNumTimeSamples() > 1 for a in p.GetAttributes())]
report = {'stage': display_path(stage_file, ROOT), 'source': display_path(source, ROOT),
          'isaac_version': (Path(os.environ['ISAAC_PATH']) / 'VERSION').read_text().strip(),
          'meters_per_unit': UsdGeom.GetStageMetersPerUnit(stage), 'up_axis': UsdGeom.GetStageUpAxis(stage),
          'prims': sum(1 for _ in stage.Traverse()), 'camera_paths': [str(p.GetPath()) for p in cameras],
          'animated_prim_count': len(animated), 'scope': C['assumptions'], 'captures': []}
_, _, unresolved = UsdUtils.ComputeAllDependencies(str(stage_file))
report['unresolved_assets'] = list(unresolved)
assert not unresolved, ('Unresolved USD dependencies', unresolved)
if C.get('design_variant'):
    brackets = [str(p.GetPath()) for p in stage.Traverse() if p.GetName().endswith('_Angled_Camera_Plate')]
    report['needle_source'] = C['needle_workcell']
    report['angled_brackets'] = brackets
    report['monitor_live'] = False
    assert len(brackets) == len(C['stations']), brackets
    report['characters'] = []
    for entry in C['design'].get('characters', []):
        prim = stage.GetPrimAtPath('/World/' + entry['name'])
        assert prim.IsValid(), ('Missing Seoul character', entry['name'])
        meshes = [p for p in Usd.PrimRange(prim) if p.IsA(UsdGeom.Mesh)]
        assert len(meshes) == 1, (entry['name'], 'Expected artwork plane')
        material, _ = UsdShade.MaterialBindingAPI(meshes[0]).ComputeBoundMaterial()
        assert material, ('Missing artwork material', entry['name'])
        shaders = [UsdShade.Shader(p) for p in Usd.PrimRange(material.GetPrim()) if p.IsA(UsdShade.Shader)]
        surface = next(s for s in shaders if s.GetIdAttr().Get() == 'UsdPreviewSurface')
        assert surface.GetInput('diffuseColor').HasConnectedSource(), ('Missing artwork color', entry['name'])
        assert surface.GetInput('opacity').HasConnectedSource(), ('Missing artwork alpha', entry['name'])
        assert surface.GetInput('opacityThreshold').Get() == .5, ('Artwork must use cutout opacity', entry['name'])
        textures = [str(s.GetInput('file').Get()) for s in shaders if s.GetIdAttr().Get() == 'UsdUVTexture']
        report['characters'].append({'name': entry['name'], 'textures': textures,
                                     'color_texture_connected': True, 'alpha_texture_connected': True,
                                     'opacity_threshold': .5})
assert len(animated) >= IC.get('minimum_animated_prims', 11)
assert UsdGeom.GetStageMetersPerUnit(stage) == 1
print('BANQUET_ISAAC_STAGE_READY', json.dumps(report), flush=True)

if args.capture or args.video:
    import numpy as np
    from PIL import Image
    import omni.replicator.core as rep
    rep.orchestrator.set_capture_on_play(False)
    product = rep.create.render_product(front, capture_resolution)
    rgb = rep.AnnotatorRegistry.get_annotator('rgb')
    rgb.attach([product])
    depth = rep.AnnotatorRegistry.get_annotator('distance_to_camera')
    depth.attach([product])
    # Pin authored visibility at each sampled frame; Hydra can retain the prior
    # camera's visibility when the timeline is scrubbed while paused.
    import bisect
    sampled_visibility = []
    for prim in stage.Traverse():
        attr = prim.GetAttribute('visibility')
        if attr and attr.GetTimeSamples():
            times = attr.GetTimeSamples()
            sampled_visibility.append((attr.GetPath(), times, [attr.Get(t) for t in times]))
    def set_sample_time(frame):
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            for path, times, values in sampled_visibility:
                value = values[max(0, bisect.bisect_right(times, frame)-1)]
                attr = stage.GetAttributeAtPath(path)
                attr.Set(value)
                attr.Set(value, frame)
        timeline.set_current_time(frame / C['fps'])
    def read_pixels():
        pixels = np.array(rgb.get_data())
        distances = np.asarray(depth.get_data())
        assert pixels.ndim == 3 and pixels.shape[:2] == distances.shape[:2]
        pixels = pixels[:, :, :3].copy()
        background = ~np.isfinite(distances) | (distances <= 0) | (distances > 1000)
        pixels[background] = C.get('video', {}).get('background_rgb', [185, 187, 189])
        return pixels
    for _ in range(200):
        app.update()
    shots = IC.get('captures', [('front_inspection', 'Booth_Front', 1), ('work_pose', 'Booth_Front', 84),
             ('overview', 'Booth_Overview', 84), ('reinspection', 'Booth_Front', 168),
             ('scoring_umbrella', 'Score_Evaluation_Camera', 1),
             ('scoring_star', 'Score_Evaluation_Camera', 84),
             ('scoring_circle', 'Score_Evaluation_Camera', 168)])
    if not args.capture:
        shots = []
    for name, cam_name, frame in shots:
        cam = camera_path(cam_name)
        stage.GetPrimAtPath(product.path).GetRelationship('camera').SetTargets([Sdf.Path(cam)])
        if viewport:
            viewport.set_active_camera(cam)
        set_sample_time(frame)
        for _ in range(40):
            app.update()
        rep.orchestrator.step(rt_subframes=8, delta_time=0.0, pause_timeline=True)
        pixels = read_pixels()
        assert pixels.ndim == 3 and pixels.shape[0] > 0, (name, pixels.shape)
        mean = float(pixels[:, :, :3].mean())
        if not 15 < mean < 230:
            Image.fromarray(pixels).save(output / (name + '_failed.png'))
        assert 15 < mean < 230, (name, mean)
        image_format = IC.get('capture_format', 'png')
        if image_format not in {'jpg', 'png'}:
            raise ValueError('capture_format must be jpg or png')
        destination = output / (name + '.' + image_format)
        Image.fromarray(pixels).save(destination)
        report['captures'].append({'name': name, 'camera': cam, 'frame': frame, 'rgb_mean': mean,
                                   'file': display_path(destination, ROOT)})
        print('ISAAC_CAPTURE_SAVED', name, mean, flush=True)
    if args.video:
        report['videos'] = []
        selected_videos = C.get('videos', [C.get('video', {})])
        if args.clip:
            assert set(args.clip) <= {v['filename'] for v in selected_videos}, args.clip
            selected_videos = [v for v in selected_videos if v['filename'] in args.clip]
        for video in selected_videos:
            width, height = video['resolution']
            cam = camera_path(video['camera'])
            source_cam = cam
            temporary_camera = None
            offset_camera = None
            if video.get('camera_translation_world_m'):
                original = UsdGeom.Camera(stage.GetPrimAtPath(cam))
                xf = UsdGeom.Xformable(original)
                assert not xf.GetOrderedXformOps(), 'Preview offset expects an identity camera child'
                frame = video.get('first_frame', 1)
                matrix = xf.ComputeLocalToWorldTransform(frame)
                matrix.SetTranslateOnly(matrix.ExtractTranslation() + Gf.Vec3d(*video['camera_translation_world_m']))
                parent = UsdGeom.XformCache(frame).GetLocalToWorldTransform(original.GetPrim().GetParent())
                with Usd.EditContext(stage, stage.GetSessionLayer()):
                    xf.AddTransformOp(opSuffix='previewOffset').Set(matrix * parent.GetInverse())
                offset_camera = original.GetPrim()
            # Optical sensor captures may exclude their own cosmetic housing.
            # Keep this override in the session layer, never in the source model.
            hidden_paths = []
            prefixes = tuple(video.get('hide_prim_prefixes', []))
            if prefixes:
                with Usd.EditContext(stage, stage.GetSessionLayer()):
                    for prim in stage.Traverse():
                        if prim.GetName().startswith(prefixes) and prim.IsA(UsdGeom.Imageable):
                            visibility = UsdGeom.Imageable(prim).CreateVisibilityAttr()
                            visibility.Set(UsdGeom.Tokens.invisible)
                            hidden_paths.append(visibility.GetPath())

            rgb.detach([product]); depth.detach([product]); product.destroy()
            product = rep.create.render_product(cam, (width, height))
            rgb.attach([product]); depth.attach([product])
            if viewport:
                viewport.set_active_camera(cam)
            for _ in range(40):
                app.update()
            destination = output / video['filename']
            assert destination.suffix == '.mp4' and destination.name == video['filename']
            temporary_video = destination.with_name(destination.stem + '.rendering.mp4')
            stride=video.get('stride',1)
            first_frame = int(video.get('first_frame', 1))
            last_frame = int(video.get('last_frame', C['frames']))
            frame_ids = range(first_frame, last_frame + 1, stride)
            assert first_frame <= last_frame and stride > 0
            command = [args.ffmpeg, '-y', '-loglevel', 'warning', '-f', 'rawvideo',
                       '-pix_fmt', 'rgb24', '-s', f'{width}x{height}', '-r', str(C['fps']/stride),
                       '-i', 'pipe:0', '-an', '-c:v', 'libx264', '-preset', 'medium',
                       '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(temporary_video)]
            encoder = subprocess.Popen(command, stdin=subprocess.PIPE)
            try:
                for index, frame in enumerate(frame_ids):
                    sample_frame = int(video.get('freeze_frame', frame))
                    with Usd.EditContext(stage, stage.GetSessionLayer()):
                        for hidden_path in hidden_paths:
                            stage.GetAttributeAtPath(hidden_path).Set(UsdGeom.Tokens.invisible, sample_frame)
                    set_sample_time(sample_frame)
                    for _ in range(3):
                        app.update()
                    rep.orchestrator.step(rt_subframes=video.get('subframes', 4), delta_time=0.0, pause_timeline=True)
                    pixels = read_pixels()
                    encoder.stdin.write(pixels.tobytes())
                    if frame == first_frame and video.get('poster_filename'):
                        Image.fromarray(pixels).save(output / video['poster_filename'])
                    if index % 24 == 0:
                        print('ISAAC_VIDEO_FRAME', frame, C['frames'], flush=True)
            finally:
                encoder.stdin.close()
                returncode = encoder.wait()
            assert returncode == 0, returncode
            temporary_video.replace(destination)
            with Usd.EditContext(stage, stage.GetSessionLayer()):
                for path in hidden_paths:
                    stage.GetAttributeAtPath(path).Clear()
                if offset_camera:
                    offset_camera.RemoveProperty('xformOp:transform:previewOffset')
                    offset_camera.RemoveProperty('xformOpOrder')
                if temporary_camera:
                    stage.RemovePrim(temporary_camera)
            report['video'] = {'file': display_path(destination, ROOT), 'frames': len(frame_ids), 'first_frame': first_frame, 'last_frame': last_frame,
                               'freeze_frame': video.get('freeze_frame'),
                               'fps': C['fps']/stride, 'resolution': [width, height], 'camera': cam,
                               'source_camera': source_cam,
                               'camera_translation_world_m': video.get('camera_translation_world_m', [0, 0, 0]),
                               'hidden_prim_prefixes': list(prefixes),
                               'background_rgb': video.get('background_rgb', [185, 187, 189])}
            report['videos'].append(report['video'])
    rgb.detach([product]); depth.detach([product]); product.destroy()

timeline.set_current_time(1 / C['fps'])
if viewport:
    viewport.set_active_camera(front)
# Persist startup viewport selection in the integration layer.
layer_data = dict(stage.GetRootLayer().customLayerData)
layer_data['cameraSettings'] = {'boundCamera': front}
layer_data['scope'] = C['assumptions']
if C.get('needle_workcell'):layer_data['needle_source'] = C['needle_workcell']
stage.GetRootLayer().customLayerData = layer_data
stage.GetRootLayer().Save()
report_name = 'validation.json' if args.capture or args.video else 'preview_validation.json'
(output / report_name).write_text(json.dumps(report, indent=2) + '\n')
print('BANQUET_ISAAC_VERIFIED', flush=True)
if args.keep_open or not (args.capture or args.video):
    while app.is_running():
        app.update()
else:
    app.close()
