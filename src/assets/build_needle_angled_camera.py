"""Tilted D405 on a bent bracket, front or rear of the needle tool.

Run: python3 scripts/assets/build_asset.py --asset needle_angled_camera --config config/tools/needle/needle_camera_v04.json
Starts from the v03 files (official D405 mesh, M1013 workcell) and writes a new version folder.
The camera looks at the needle tip from outside the frame, so the tool frame never hides the candy.
Kinematic and ideal-pinhole review only; no force, stiffness or depth-SDK simulation.
"""
import hashlib
import json
import math
import runpy
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[2]
ARGS = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
CONFIG = (ROOT/ARGS[ARGS.index('--config')+1]).resolve() if '--config' in ARGS else ROOT/'config/tools/needle/needle_camera_v04.json'
C = json.loads(CONFIG.read_text())
OUT, RESULTS = ROOT/C['asset_dir'], ROOT/C['output_dir']
if OUT.exists():
    raise FileExistsError(f'Existing version: {OUT}; use a new configured asset_dir.')
SOURCES = [k for k in ('source_tool', 'source_workcell', 'unbored_tool', 'unbored_workcell', 'gripper_asset') if k in C]
STACK = C.get('tool_stack') == 'ft_rg2_needle'
if STACK:
    sys.path.insert(0, str(Path(__file__).parent))
    from needle_gripper_stack import replace_stack, audit_camera_gripper, payload_estimate
HASHES = {C[k]:hashlib.sha256((ROOT/C[k]).read_bytes()).hexdigest() for k in SOURCES}
VERSION = C['version'].upper()
NEEDLE_PARTS = ('Needle_Holder', 'Replaceable_Collet', 'Needle_Shaft', 'Needle_Tip', 'Central_Stem')
V03_MOUNT = ('_Rear_M3_Plate', '_Bridge_Rib_', '_Camera_M3x6_', '_Fixed_Frame_Foot', '_Tool_Fastener_')


def camera_pose():
    """Optical centre and rotation in the tool frame; image up points back toward the tool."""
    s, L = C['side_sign'], C['optical_offset_from_needle_axis_m']
    aim = Vector(C['aim_point_tool_m'])
    height = L/math.tan(math.radians(C['optical_tilt_from_tool_axis_deg']))
    centre = Vector((0, s*L, aim.z+height))
    z = (centre-aim).normalized()  # Blender camera looks along -Z
    up = (Vector((0, 0, 1))-z*z.z).normalized()
    x = up.cross(z)
    return centre, Matrix((x, up, z)).transposed()


def material(name, rgb, metal=0.8, rough=0.35):
    m = bpy.data.materials.new(name);m.diffuse_color = (*rgb, 1);m.use_nodes = True
    n = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    n.inputs['Base Color'].default_value = (*rgb, 1)
    n.inputs['Metallic'].default_value = metal;n.inputs['Roughness'].default_value = rough
    return m


def place(obj, name, col, parent, mat, matrix):
    obj.name = name
    for c in list(obj.users_collection):c.objects.unlink(obj)
    col.objects.link(obj);obj.parent = parent;obj.matrix_parent_inverse = Matrix()
    obj.matrix_basis = matrix
    if mat:obj.data.materials.append(mat)
    return obj


def box(name, matrix, dims, col, parent, mat, bevel=.0005):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.object;o.scale = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    place(o, name, col, parent, mat, matrix)
    if bevel:
        b = o.modifiers.new('Machined edges', 'BEVEL');b.width = bevel;b.segments = 3
        o.modifiers.new('Normals', 'WEIGHTED_NORMAL')
    return o


def cylinder(name, matrix, radius, depth, col, parent, mat, n=40):
    bpy.ops.mesh.primitive_cylinder_add(vertices=n, radius=radius, depth=depth)
    return place(bpy.context.object, name, col, parent, mat, matrix)


def bore(obj, matrix, radius, depth, col, parent):
    cutter = cylinder('temporary bore', matrix, radius, depth, col, parent, None)
    bpy.context.view_layer.update()
    mod = obj.modifiers.new('Clearance bore', 'BOOLEAN');mod.operation = 'DIFFERENCE';mod.object = cutter
    bpy.context.view_layer.objects.active = obj
    while obj.modifiers.find(mod.name) > 0:bpy.ops.object.modifier_move_up(modifier=mod.name)
    bpy.ops.object.modifier_apply(modifier=mod.name);bpy.data.objects.remove(cutter, do_unlink=True)


def frame(rotation, origin):
    return Matrix.Translation(origin)@rotation.to_4x4()


def restore_crosshead(scene, prefix, unbored):
    """v03 drilled side pilot holes for its bracket; reuse the undrilled v02 mesh."""
    name = prefix+'_Upper_Crosshead'
    with bpy.data.libraries.load(str(ROOT/C[unbored]), link=False) as (src, dst):
        dst.meshes = [scene.objects[name].data.name]
    clean = dst.meshes[0];old = scene.objects[name].data
    assert clean is not None, name
    assert len(clean.vertices) < len(old.vertices), 'expected v03 crosshead to contain bores'
    scene.objects[name].data = clean
    if old.users == 0:bpy.data.meshes.remove(old)


def remount(scenes, prefix, unbored):
    scene = scenes[0]
    for o in list(scene.objects):
        if o.name.startswith(prefix) and any(k in o.name for k in V03_MOUNT):
            bpy.data.objects.remove(o, do_unlink=True)
    for o in list(bpy.data.objects):
        if o.name.startswith('Mount_') and o.type == 'CAMERA':bpy.data.objects.remove(o, do_unlink=True)
    old = bpy.data.collections.get(prefix+'_D405_MOUNT')
    if old:bpy.data.collections.remove(old)
    if not STACK:restore_crosshead(scene, prefix, unbored)
    tool = scene.objects[prefix+'_Tool_Root'];axis = scene.objects[prefix+'_D405_Envelope_Axis']
    root = scene.objects['D405_Root']
    centre, R = camera_pose()
    # The camera-mount group sits at the tool origin, so axis local == tool frame.
    group = axis.parent
    to_group = group.matrix_world.inverted()@tool.matrix_world
    assert to_group.translation.length < 1e-5, to_group
    axis.matrix_parent_inverse = Matrix();axis.matrix_basis = to_group@frame(R, centre)
    axis['description'] = 'Optical midpoint of the tilted D405; body and both views move together'
    root.parent = axis;root.matrix_parent_inverse = Matrix()
    root.matrix_basis = Matrix.Translation((0, 0, -C['optical_z_from_front_m']))
    for side, sign in [('Left', -1), ('Right', 1)]:
        cam = scene.objects['D405_'+side]
        cam.parent = root;cam.matrix_parent_inverse = Matrix()
        cam.matrix_basis = Matrix.Translation((sign*C['baseline_m']/2, 0, C['optical_z_from_front_m']))
    marker = scene.objects.get(prefix+'_camera_mount')
    if marker:marker.parent = axis;marker.matrix_parent_inverse = Matrix();marker.matrix_basis = Matrix()

    col = bpy.data.collections.new(prefix+'_D405_ANGLED_MOUNT')
    for s in scenes:s.collection.children.link(col)
    asset = bpy.data.collections['D405_ASSET']
    for s in scenes:
        if asset.name not in s.collection.children:s.collection.children.link(asset)
    alu = material(prefix+' angled bracket aluminum', (.34, .41, .46))
    dark = material(prefix+' angled bracket fasteners', (.025, .035, .045), .7)
    s = C['side_sign'];tb = C['plate_thickness_m'];ta = C['arm_thickness_m'];w = C['bracket_width_m']
    x_cam, y_cam, z_cam = (R.col[i].copy() for i in range(3))
    rear = centre+z_cam*(C['body_depth_m']-C['optical_z_from_front_m'])
    plate_mid = rear+z_cam*(tb/2)
    # Inclined plate runs up the camera rear (image-up) until it meets the horizontal arm.
    t_end = (C['arm_z_m']-plate_mid.z)/y_cam.z
    t_start = -C['plate_start_below_holes_m']
    plate_centre = plate_mid+y_cam*((t_start+t_end)/2)
    plate = box(prefix+'_Angled_Camera_Plate', frame(R, plate_centre), (w, t_end-t_start, tb), col, tool, alu)
    bend = plate_mid+y_cam*t_end
    arm_y0, arm_y1 = C['tool_face_y_m']+s*C['foot_m'][1], bend.y
    arm = box(prefix+'_Horizontal_Arm', Matrix.Translation((0, (arm_y0+arm_y1)/2, C['arm_z_m'])),
              (w, abs(arm_y1-arm_y0), ta), col, tool, alu)
    knuckle = cylinder(prefix+'_Bend_Knuckle', Matrix.Translation(bend)@Matrix.Rotation(math.pi/2, 4, 'Y'),
                       max(ta, tb)/2+.0005, w, col, tool, alu)
    bend_angle = math.degrees(math.acos(max(-1, min(1, y_cam.dot(Vector((0, -s, 0)))))))
    for o in (plate, arm, knuckle):o['bend_deg'] = round(180-bend_angle, 2)
    # Gussets on both edges stiffen the bend without entering the optical cone (behind camera).
    for gx in (-1, 1):
        a = Vector((gx*(w/2-.0015), arm_y1-s*.018, C['arm_z_m']-ta/2))
        b = plate_mid+y_cam*(t_end-.022)+Vector((gx*(w/2-.0015), 0, 0))
        mid = (a+b)/2;d = b-a
        g = box(prefix+f'_Bend_Gusset_{gx:+d}', Matrix.Translation(mid)@d.to_track_quat('Y', 'X').to_matrix().to_4x4(),
                (.003, d.length, .004), col, tool, alu, .0003)
    foot_y = C['tool_face_y_m']+s*C['foot_m'][1]/2
    foot = box(prefix+'_Tool_Face_Foot', Matrix.Translation((0, foot_y, C['arm_z_m'])), C['foot_m'], col, tool, alu)
    rot_y = Matrix.Rotation(math.pi/2, 4, 'X')
    for bx in (-C['tool_bolt_x_m'], C['tool_bolt_x_m']):
        bore(foot, Matrix.Translation((bx, foot_y, C['arm_z_m']))@rot_y, C['clearance_hole_radius_m'], .01, col, tool)
        cylinder(prefix+f'_Tool_M3_Shank_{bx:+.3f}', Matrix.Translation((bx, C['tool_face_y_m']-s*.003, C['arm_z_m']))@rot_y,
                 .0015, .008, col, tool, dark)
        cylinder(prefix+f'_Tool_M3_Head_{bx:+.3f}', Matrix.Translation((bx, C['tool_face_y_m']+s*(C['foot_m'][1]+.0015), C['arm_z_m']))@rot_y,
                 .00275, .003, col, tool, dark)
    foot['status'] = 'Requires two tapped M3 holes in the tool face; illustrative interface'
    # Camera rear M3 pair (20 mm) through the inclined plate.
    engagement = C['camera_screw_length_m']-tb-C['washer_thickness_m']
    assert 0 < engagement <= C['maximum_thread_engagement_m'], engagement
    for hx in (-.01, .01):
        hole = rear+x_cam*hx
        bore(plate, frame(R, hole+z_cam*(tb/2)), C['clearance_hole_radius_m'], tb+.004, col, tool)
        cylinder(prefix+f'_Camera_Washer_{hx:+.2f}', frame(R, hole+z_cam*(tb+C['washer_thickness_m']/2)), .0035, C['washer_thickness_m'], col, tool, dark)
        cylinder(prefix+f'_Camera_M3_Shank_{hx:+.2f}', frame(R, hole+z_cam*(tb+C['washer_thickness_m']-C['camera_screw_length_m']/2)),
                 .0015, C['camera_screw_length_m'], col, tool, dark)
        cylinder(prefix+f'_Camera_M3_Head_{hx:+.2f}', frame(R, hole+z_cam*(tb+C['washer_thickness_m']+.0015)), .00275, .003, col, tool, dark)
    # Review cameras follow the tool so they stay valid in the moving workcell.
    target = (centre+Vector((0, s*.03, .03))+Vector((0, 0, -.09)))/2
    for name, offset in [('Mount_Side_View', (.34, s*.06, -.03)), ('Mount_Rear_View', (.16, s*.26, .10)),
                         ('Mount_Front_View', (.20, -s*.16, -.16))]:
        d = bpy.data.cameras.new(name);d.lens = 50;d.clip_start = .001
        o = bpy.data.objects.new(name, d);col.objects.link(o);o.parent = tool
        loc = target+Vector(offset)
        o.matrix_basis = Matrix.Translation(loc)@(target-loc).to_track_quat('-Z', 'Z').to_matrix().to_4x4()
    bpy.context.view_layer.update()
    return {'optical_centre_tool_m':list(centre), 'optical_axis_tool':list(-z_cam),
            'optical_tilt_from_tool_axis_deg':C['optical_tilt_from_tool_axis_deg'],
            'arm_length_m':abs(arm_y1-arm_y0), 'inclined_plate_length_m':t_end-t_start,
            'bend_between_arm_and_plate_deg':round(180-bend_angle, 2),
            'camera_thread_engagement_m':engagement,
            'distance_optical_centre_to_tip_m':(centre-Vector(C['aim_point_tool_m'])).length}


def linear_action(obj):
    for layer in obj.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    for key in curve.keyframe_points:key.interpolation = 'LINEAR'


def bake_cycle(scene):
    ik = runpy.run_path(str(ROOT/'assets/robots/doosan_m1013/3D_demo/build_groove_follow.py'))
    robot = scene.objects['M1013'];flange = scene.objects['M1013_link_6']
    tip = scene.objects['NCELL_needle_tip_actual']
    scene.frame_set(1);bpy.context.view_layer.update()
    initial = np.array([math.radians(robot[f'J{i}_deg']) for i in range(1, 7)])
    base = np.array(robot.matrix_world, dtype=float)
    origins = [np.array(scene.objects[f'J{i}_origin'].matrix_basis, dtype=float) for i in range(1, 7)]
    tool_transform = np.array(flange.matrix_world.inverted()@tip.matrix_world, dtype=float)
    fk, _ = ik['forward_kinematics'](initial, origins, base, tool_transform)
    assert np.linalg.norm(fk[:3, 3]-np.array(tip.matrix_world.translation)) < 1e-5
    surface = np.array(scene.objects['NCELL_dalgona_frame'].matrix_world.translation)
    poses = {'inspect':surface+[0, 0, C['inspection_tip_clearance_m']], 'work':surface+[0, 0, C['work_tip_clearance_m']]}
    way = [(f, poses[p]) for f, p in C['waypoints']]
    last = way[-1][0];targets = []
    for f in range(1, last+1):
        i = next(i for i in range(len(way)-1) if way[i][0] <= f <= way[i+1][0])
        (f0, p0), (f1, p1) = way[i], way[i+1];t = (f-f0)/(f1-f0);t = t*t*(3-2*t)
        targets.append(p0+(p1-p0)*t)
    targets = np.array(targets)
    # Settle from the v03 side-offset pose onto the first target before keying the cycle.
    seed, _ = ik['solve_path_ik'](np.linspace(fk[:3, 3], targets[0], 40), initial, origins, base, tool_transform)
    solutions, errors = ik['solve_path_ik'](targets, seed[-1], origins, base, tool_transform)
    robot.animation_data_clear()
    for f, angles in enumerate(solutions, 1):
        for i, a in enumerate(angles, 1):
            robot[f'J{i}_deg'] = float(math.degrees(a));robot.keyframe_insert(data_path=f'["J{i}_deg"]', frame=f)
    linear_action(robot)
    for s in bpy.data.scenes:
        s.frame_start, s.frame_end = 1, last;s.render.fps = C['fps'];s.render.fps_base = 1
        s.timeline_markers.clear()
        for f, label in C['phases']:s.timeline_markers.new(label, frame=f)
    scene['status'] = 'Baked joint IK: inspect above candy -> vertical approach -> work pose (path pending) -> retract -> re-inspect'
    actual = []
    for f, p in enumerate(targets, 1):
        scene.frame_set(f);robot.update_tag();bpy.context.view_layer.update()
        actual.append(float(np.linalg.norm(np.array(tip.matrix_world.translation)-p)))
    assert max(actual) < 5e-5, max(actual)
    step = float(np.rad2deg(np.max(np.abs(np.diff(solutions, axis=0)))))
    assert step < 3, step
    return {'max_ik_position_error_m':float(max(errors)), 'max_evaluated_tcp_error_m':max(actual),
            'max_joint_step_deg':step, 'frames':last}


def surface_samples(candy):
    centre = candy.matrix_world.translation;inv = candy.matrix_world.inverted();out = []
    for x in np.linspace(-.036, .036, 19):
        for y in np.linspace(-.036, .036, 19):
            if x*x+y*y > .036**2:continue
            hit, p, _, _ = candy.ray_cast(inv@Vector((centre.x+x, centre.y+y, centre.z+.04)), inv.to_3x3()@Vector((0, 0, -1)))
            if hit:out.append(candy.matrix_world@p)
    return out


def optical_audit(scene, frames, require_full):
    candy = next(o for o in scene.objects if o.name.startswith('V02_REFERENCE_Dalgona'))
    tip = scene.objects['NCELL_needle_tip_actual'];report = []
    for f in frames:
        scene.frame_set(f);bpy.context.view_layer.update()
        g = bpy.context.evaluated_depsgraph_get();pts = surface_samples(candy);assert len(pts) > 200
        for name in ['D405_Left', 'D405_Right']:
            cam = scene.objects[name];origin = cam.matrix_world.translation
            forward = cam.matrix_world.to_quaternion()@Vector((0, 0, -1))
            def cast(p, margin=.0003):
                ray = p-origin;d = ray.normalized();skip = cam.data.clip_start/d.dot(forward)
                return scene.ray_cast(g, origin+d*skip, d, distance=ray.length-skip+margin)
            in_frame = visible = 0;blockers = {}
            for p in pts:
                uv = world_to_camera_view(scene, cam, p);ok = 0 <= uv.x <= 1 and 0 <= uv.y <= 1 and uv.z > 0
                in_frame += ok;hit, _, _, _, obj, _ = cast(p)
                if hit and obj.original == candy:visible += ok
                elif hit:blockers[obj.name] = blockers.get(obj.name, 0)+1
            frame_blockers = {k:v for k, v in blockers.items() if not any(n in k for n in NEEDLE_PARTS)}
            assert in_frame == len(pts), (f, name, in_frame, len(pts))
            assert not frame_blockers, (f, name, frame_blockers)
            if require_full:assert visible/len(pts) >= C['min_inspection_visibility'], (f, name, visible/len(pts), blockers)
            t = tip.matrix_world.translation;uv = world_to_camera_view(scene, cam, t)
            hit, loc, _, _, obj, _ = cast(t, -.0003)
            tip_visible = bool(0 < uv.x < 1 and 0 < uv.y < 1 and not hit)
            assert tip_visible, (f, name, obj.name if hit else None)
            report.append({'frame':f, 'camera':name, 'samples':len(pts), 'in_frame':in_frame, 'visible':visible,
                           'visible_fraction':round(visible/len(pts), 4), 'blockers':blockers,
                           'tool_frame_blockers':frame_blockers, 'needle_tip_visible':tip_visible,
                           'needle_tip_image_uv':[round(uv.x, 3), round(uv.y, 3)],
                           'optical_distance_to_tip_m':round((t-origin).length, 4)})
    scene.frame_set(1)
    return report


def clearance(scene, prefix, frames):
    """Minimum distance from camera body and bracket to everything not carried by the tool."""
    carried = {o for o in scene.objects if o.type == 'MESH' and (o.name.startswith('D405_') or
               o.users_collection[0].name == prefix+'_D405_ANGLED_MOUNT')}
    def under_tool(o):
        while o:
            if o.name == prefix+'_Tool_Root':return True
            o = o.parent
        return False
    env = [o for o in scene.objects if o.type == 'MESH' and o not in carried and not under_tool(o) and not o.hide_render]
    worst = (.12, None, None);trees = {}
    for f in frames:
        scene.frame_set(f);bpy.context.view_layer.update();g = bpy.context.evaluated_depsgraph_get()
        pts = []
        for o in carried:
            e = o.evaluated_get(g);m = e.to_mesh();pts += [e.matrix_world@v.co for v in m.vertices];e.to_mesh_clear()
        lo = Vector([min(p[i] for p in pts)-.12 for i in range(3)]);hi = Vector([max(p[i] for p in pts)+.12 for i in range(3)])
        for o in env:
            bb = [o.matrix_world@Vector(c) for c in o.bound_box]
            if any(max(b[i] for b in bb) < lo[i] or min(b[i] for b in bb) > hi[i] for i in range(3)):continue
            key = (o.name, tuple(round(v, 7) for row in o.matrix_world for v in row))
            if key not in trees:
                e = o.evaluated_get(g);m = e.to_mesh();mw = e.matrix_world
                trees[key] = BVHTree.FromPolygons([mw@v.co for v in m.vertices], [tuple(p.vertices) for p in m.polygons])
                e.to_mesh_clear()
            tree = trees[key]
            for p in pts:
                hit = tree.find_nearest(p, worst[0])
                if hit[0] is not None and hit[3] < worst[0]:worst = (hit[3], o.name, f)
    scene.frame_set(1)
    assert worst[0] >= C['min_environment_clearance_m'], worst
    return {'min_clearance_m':round(worst[0], 4), 'nearest_object':worst[1], 'frame':worst[2], 'carried':sorted(o.name for o in carried)[:4]+[len(carried)], 'search_limit_m':.12}


def setup_view(scene, target, distance, camera_view):
    bpy.context.window.scene = scene
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type != 'VIEW_3D':continue
            sp = area.spaces.active;sp.clip_start = .0001;sp.clip_end = 100;sp.use_local_camera = False
            r = sp.region_3d;r.view_location = target;r.view_distance = distance
            r.view_rotation = Vector((.9, -1.8, .9)).to_track_quat('Z', 'Y')
            r.view_perspective = 'CAMERA' if camera_view else 'PERSP'
            sp.overlay.show_extras = False;sp.overlay.show_relationship_lines = False;sp.shading.type = 'MATERIAL'
    scene.frame_set(1)


def save(path):
    for s in bpy.data.scenes:s.render.filepath = str(RESULTS)+'/'
    for im in bpy.data.images:
        if im.source == 'FILE' and im.filepath and not im.packed_file:im.pack()
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


report = {'version':C['version'], 'configuration':str(CONFIG.relative_to(ROOT)), 'mount_side':C['mount_side']}
bpy.ops.wm.open_mainfile(filepath=str(ROOT/C['source_workcell']))
main = bpy.data.scenes[C.get('source_workcell_scene', 'Needle_V02_Workcell')];main.name = WORKCELL = f'Needle_{VERSION}_Workcell'
bpy.context.window.scene = main
scenes = [main]+[s for s in bpy.data.scenes if s != main]
if STACK:report['tool_stack'] = replace_stack(main, scenes, 'NCELL', C, ROOT, globals())
report['geometry'] = remount(scenes, 'NCELL', 'unbored_workcell')
if STACK:
    report['camera_gripper_clearance'] = audit_camera_gripper(main, 'NCELL')
    report['payload_estimate'] = payload_estimate(main, 'NCELL', report['tool_stack'], C)
report['cycle'] = bake_cycle(main)
inspect = [f for f, p in C['waypoints'] if p == 'inspect'];work = [f for f, p in C['waypoints'] if p == 'work']
report['inspection_visibility'] = optical_audit(main, inspect, True)
report['work_visibility'] = optical_audit(main, work+[(work[0]+work[-1])//2], False)
report['clearance'] = clearance(main, 'NCELL', list(range(1, report['cycle']['frames']+1, 12))+work)
main.camera = main.objects['D405_Left']
setup_view(main, (.43, 0, .37), 1.65, True)
OUT.mkdir(parents=True)
save(OUT/'workcell.blend')
if STACK and C.get('export_usd'):
    from export_scene_usd import export_scene_usd
    export_scene_usd(OUT/'workcell.usdc', export_animation=True)

bpy.ops.wm.open_mainfile(filepath=str(ROOT/C['source_tool']))
assembly = bpy.data.scenes[C.get('source_tool_scene', 'Needle_V02_Assembly')];assembly.name = f'Needle_{VERSION}_Assembly'
bpy.context.window.scene = assembly
if STACK:tool_stack = replace_stack(assembly, [assembly], 'NE01', C, ROOT, globals())
remount([assembly], 'NE01', 'unbored_tool')
if STACK:payload_estimate(assembly, 'NE01', tool_stack, C)
assembly.camera = assembly.objects['Mount_Side_View' if STACK else 'Needle_V01_Assembly_Review_Camera']
if STACK:
    for camname, loc in C['review_camera_positions'].items():
        cam = assembly.objects[camname];target = Vector(C['review_target_m'])
        cam.matrix_basis = Matrix.Translation(loc)@(target-Vector(loc)).to_track_quat('-Z','Y').to_matrix().to_4x4()
        cam.data.lens = 48
    setup_view(assembly, C['review_target_m'], .65, True)
setup_view(assembly, (0, C['side_sign']*.04, -.09), .45, False)
save(OUT/'needle_camera.blend')
if STACK and C.get('export_usd'):
    from export_scene_usd import export_scene_usd
    export_scene_usd(OUT/'needle_camera.usdc', export_animation=False)

assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest() == h for p, h in HASHES.items())
report['source_sha256'] = HASHES
report['limitations'] = [
    'Bracket, gussets and tool-face M3 holes are a visual mounting concept, not fabrication CAD; stiffness unverified.',
    'Ideal pinhole cameras from nominal FOV; no device calibration, distortion, noise or depth processing.',
    'Work pose is a 3 mm hover above the nominal surface; groove path, contact and compression are not simulated.',
    'Clearance is checked against the static fixture, table and robot links only, at sampled frames.']
info = {k:report[k] for k in ['version', 'configuration', 'mount_side', 'geometry', 'source_sha256', 'limitations']}
info.update(files=['needle_camera.blend', 'workcell.blend'], camera_asset='assets/cameras/realsense/d405/d405.blend',
            source_version=C.get('source_version', 'v03'), output_dir=C['output_dir'], validation_file=C['validation_file'],
            scenes={'tool':assembly.name, 'workcell':WORKCELL, 'views':['Inspection_Left', 'Inspection_Right']},
            phases=C['phases'], fps=C['fps'])
if STACK:
    info['tool_stack'] = report['tool_stack']
    info['payload_estimate'] = report['payload_estimate']
    info['camera_gripper_clearance'] = report['camera_gripper_clearance']
    info['files'] += ['needle_camera.usdc', 'workcell.usdc'] if C.get('export_usd') else []
    info['limitations'] += ['F/T and adapters are provisional; no force sensing or physical needle grasp simulation.', 'TCP and payload must be remeasured after fabrication or regripping.']
(OUT/'asset_info.json').write_text(json.dumps(info, indent=2)+'\n')
if STACK and C.get('export_usd'):
    from pxr import Usd
    for name in ('needle_camera', 'workcell'):
        stage = Usd.Stage.Open(str(OUT/(name+'.usdc')))
        stage.GetRootLayer().customLayerData = {
            'scope':'Kinematic review only; provisional F/T and adapters; no force/grasp simulation',
            'configuration':str(CONFIG.relative_to(ROOT)),
            'asset_info':'asset_info.json',
            'tcp_tool_m':json.dumps(C['aim_point_tool_m']),
            'payload_estimate_json':json.dumps(report['payload_estimate'])}
        stage.GetRootLayer().Save()
v = ROOT/C['validation_file'];v.parent.mkdir(parents=True, exist_ok=True);v.write_text(json.dumps(report, indent=2)+'\n')
RESULTS.mkdir(parents=True, exist_ok=True)
print('ANGLED_CAMERA_OK', json.dumps({'cycle':report['cycle'], 'carried':report['clearance'].get('carried'), 'geometry':report['geometry'], 'clearance':report['clearance'],
      'work':[(r['frame'], r['camera'], r['visible_fraction']) for r in report['work_visibility']],
      'inspect':[(r['frame'], r['camera'], r['visible_fraction']) for r in report['inspection_visibility']]}))
