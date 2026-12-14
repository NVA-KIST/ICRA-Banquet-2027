"""Build a physical URDF articulation and verify ROS 2 joint-state readback.

Entry point: scripts/simulation/run_ros_path_station.py joint-states / ros2.
Isaac Sim 6.2 API; bundled ROS CLI runs without starting a second simulator.
"""
import argparse
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]


def normalize_collada(source, destination, scale):
    """Bake uniform URDF mesh scale into DAE positions and node translations.

    The 6.2 importer otherwise scales vertices but leaves DAE node offsets in
    original units. Retain normals/materials, source files, and link inertials.
    """
    import numpy as np
    if not np.allclose(scale, scale[0]):
        raise ValueError('Nonuniform COLLADA normalization is not supported')
    factor = float(scale[0])
    ns = {'c': 'http://www.collada.org/2005/11/COLLADASchema'}
    ET.register_namespace('', ns['c'])
    tree = ET.parse(source)
    unit = tree.find('c:asset/c:unit', ns)
    if unit is not None and float(unit.get('meter', '1')) != 1:
        raise ValueError('Expected source COLLADA asset units of one meter')
    for mesh in tree.findall('c:library_geometries/c:geometry/c:mesh', ns):
        ids = {i.get('source')[1:] for i in mesh.findall('c:vertices/c:input', ns)
               if i.get('semantic') == 'POSITION'}
        for src in mesh.findall('c:source', ns):
            if src.get('id') not in ids:
                continue
            arr = src.find('c:float_array', ns)
            values = np.fromstring(arr.text, sep=' ')*factor
            arr.text = ' '.join(format(x, '.10g') for x in values)
    for scene in tree.findall('c:library_visual_scenes/c:visual_scene', ns):
        for matrix in scene.findall('.//c:node/c:matrix', ns):
            values = np.fromstring(matrix.text, sep=' ').reshape(4, 4)
            values[:3, 3] *= factor
            matrix.text = ' '.join(format(x, '.10g') for x in values.ravel())
        for translate in scene.findall('.//c:node/c:translate', ns):
            translate.text = ' '.join(format(float(x)*factor, '.10g') for x in translate.text.split())
    destination.parent.mkdir(parents=True, exist_ok=True)
    tree.write(destination, encoding='utf-8', xml_declaration=True)


def ros_cli(isaac_python, arguments):
    install = Path(isaac_python).expanduser().resolve().parent
    ros = install / 'exts/isaacsim.ros2.core/jazzy'
    if not ros.is_dir():
        raise FileNotFoundError(f'Isaac Sim bundled Jazzy not found: {ros}')
    env = os.environ.copy()
    for key, directory in [('PYTHONPATH', ros/'rclpy'), ('LD_LIBRARY_PATH', ros/'lib'), ('AMENT_PREFIX_PATH', ros)]:
        env[key] = str(directory) + os.pathsep + env.get(key, '')
    # YAML is an Isaac Kit dependency outside the standalone Python site-packages.
    yaml_bundles = sorted((install/'extscache').glob('omni.cip.pip-*/pip_prebundle'))
    env.setdefault('ROS_DISTRO', 'jazzy')
    env.setdefault('RMW_IMPLEMENTATION', 'rmw_fastrtps_cpp')
    bootstrap = 'import sys; '
    if yaml_bundles:
        bootstrap += f'sys.path.append({str(yaml_bundles[0])!r}); '
    for site in (ROOT/'.venv/lib').glob('python*/site-packages'):
        bootstrap += f'sys.path.append({str(site)!r}); '
    bootstrap += 'from ros2cli.cli import main; sys.exit(main())'
    return subprocess.call([str(install/'python.sh'), '-c', bootstrap, *arguments], env=env)


def prepare_urdf(config, data):
    """Preserve manufacturer inertials/limits; resolve meshes with portable paths."""
    source = ROOT/config['urdf']
    tree = ET.parse(source)
    target = data/'m1013.urdf'
    records = []
    for mesh in tree.findall('.//mesh'):
        old = mesh.get('filename')
        path = (ROOT/config['collision_mesh_dir']/Path(old).name
                if '/m1013_collision/' in old else source.parent/Path(old).name)
        if not path.is_file():
            raise FileNotFoundError(path)
        # Distinct names also prevent visual/collision basename aliasing.
        kind = 'collision' if '/m1013_collision/' in old else 'visual'
        normalized = data/'meshes'/f'{kind}_{path.name}'
        scale = [float(v) for v in mesh.get('scale', '1 1 1').split()]
        normalize_collada(path, normalized, scale)
        mesh.set('filename', os.path.relpath(normalized, target.parent))
        mesh.set('scale', '1 1 1')
        records.append({'original': old, 'resolved': str(path.relative_to(ROOT)),
                        'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    if config.get('contact'):
        c = config['contact']
        length, radius, mass = c['tip_length_m'], c['tip_radius_m'], c['tool_mass_kg']
        # Explicit experimental payload, not a claimed measured tool inertia.
        link = ET.SubElement(tree.getroot(), 'link', name='needle')
        inertia = ET.SubElement(link, 'inertial')
        ET.SubElement(inertia, 'origin', xyz='0 0 0.07')
        ET.SubElement(inertia, 'mass', value=str(mass))
        ET.SubElement(inertia, 'inertia', ixx='0.0005', iyy='0.0005', izz='0.0001', ixy='0', ixz='0', iyz='0')
        collision = ET.SubElement(link, 'collision', name='needle_tip')
        ET.SubElement(collision, 'origin', xyz=f'0 0 {length-radius}')
        ET.SubElement(ET.SubElement(collision, 'geometry'), 'sphere', radius=str(radius))
        joint = ET.SubElement(tree.getroot(), 'joint', name='needle_mount', type='fixed')
        ET.SubElement(joint, 'parent', link='link_6')
        ET.SubElement(joint, 'child', link='needle')
        ET.SubElement(joint, 'origin', xyz='0 0 0', rpy='0 0 0')
    ET.indent(tree)
    tree.write(target, encoding='utf-8', xml_declaration=True)
    return target, tree.getroot(), records


def prepare_contact_scene(stage, robot, cfg, output):
    """Reuse the measured station, freeze visual animation, and collide its surface."""
    import numpy as np
    from pxr import Usd, UsdGeom, UsdPhysics, UsdShade, Gf, PhysxSchema
    c = cfg['contact']
    source = Usd.Stage.Open(str(ROOT/c['source_scene']))
    source_tool = next(p for p in source.Traverse() if p.GetName() == 'NCELL_Tool_Root')
    source_tip = next(p for p in source.Traverse() if p.GetName() == 'NCELL_needle_tip_actual')
    source_flange = source_tool.GetParent()
    cache = UsdGeom.XformCache(1)
    tip_offset = cache.GetLocalToWorldTransform(source_tip)*cache.GetLocalToWorldTransform(source_flange).GetInverse()
    assert np.linalg.norm(np.array(tip_offset.ExtractTranslation())-[0, 0, c['tip_length_m']]) < 1e-5
    station = stage.DefinePrim('/World/Station', 'Xform')
    station.GetReferences().AddReference(os.path.relpath(ROOT/c['source_scene'], output), '/World')
    # Freeze each animated visual property at the original first frame.
    for prim in list(Usd.PrimRange(station)):
        for attr in prim.GetAttributes():
            if attr.GetNumTimeSamples():
                attr.Set(attr.Get(1))
        if prim.IsA(UsdGeom.Camera) or prim.GetTypeName().endswith('Light'):
            prim.SetActive(False)
    stage.GetPrimAtPath('/World/Station/Station_Pose_Offset/M1013').SetActive(False)
    UsdGeom.Xformable(station).AddTranslateOp(opSuffix='height').Set((0, 0, c['station_raise_m']))
    UsdGeom.Xformable(robot).AddTranslateOp().Set((0, 0, c['base_height_m']))
    # Extend supports to the floor after the shared +40 cm work-height shift.
    bounds = UsdGeom.BBoxCache(1, ['default', 'render', 'proxy'])
    for name, path in [('RobotPedestal', '/World/Station_Furniture_Root/Robot_Low_Platform'),
                       ('CabinetBase', '/World/Station_Furniture_Root/Cabinet_top'),
                       ('BackdropBase', '/World/Backdrop_Root/Backdrop_Panel')]:
        box = bounds.ComputeWorldBound(source.GetPrimAtPath(path)).ComputeAlignedRange()
        center, size = np.array(box.GetMidpoint()), np.array(box.GetSize())
        center[2], size[2] = c['station_raise_m']/2, c['station_raise_m']
        support = UsdGeom.Cube.Define(stage, '/World/'+name)
        support.CreateSizeAttr(1)
        xf = UsdGeom.Xformable(support)
        xf.AddTranslateOp().Set(Gf.Vec3d(*center)); xf.AddScaleOp().Set(Gf.Vec3d(*size))
        support.CreateDisplayColorAttr([(.025, .03, .04)])
    needle = next(p for p in Usd.PrimRange(robot) if p.GetName() == 'needle' and p.HasAPI(UsdPhysics.RigidBodyAPI))
    visual = stage.DefinePrim(str(needle.GetPath())+'/ToolVisual', 'Xform')
    visual.GetReferences().AddReference(os.path.relpath(ROOT/c['source_scene'], output), source_tool.GetPath())
    for prim in Usd.PrimRange(visual):
        for attr in prim.GetAttributes():
            if attr.GetNumTimeSamples():
                attr.Set(attr.Get(1))
        # Referencing only the tool branch cannot carry external material
        # bindings; point them at the materials in the station reference.
        relative = prim.GetPath().MakeRelativePath(visual.GetPath())
        original = source.GetPrimAtPath(source_tool.GetPath().AppendPath(relative))
        if original:
            for rel in original.GetRelationships():
                if rel.GetName().startswith('material:binding'):
                    targets = [p.ReplacePrefix('/World', '/World/Station') for p in rel.GetTargets()]
                    prim.CreateRelationship(rel.GetName()).SetTargets(targets)
    # The source tool root is already in flange coordinates (approximately Ry(pi)).
    cookie = '/World/Station/Measured_Dalgona_RGBD/Measured_Cookie_Surface'
    surface = stage.GetPrimAtPath(cookie)
    assert surface.IsA(UsdGeom.Mesh)
    UsdPhysics.CollisionAPI.Apply(surface)
    UsdPhysics.MeshCollisionAPI.Apply(surface).CreateApproximationAttr('none')
    # A fixed triangle surface preserves RGB-D relief instead of a convex disk hull.
    material = UsdShade.Material.Define(stage, '/World/ContactMaterial')
    mat = UsdPhysics.MaterialAPI.Apply(material.GetPrim())
    mat.CreateStaticFrictionAttr(c['friction'])
    mat.CreateDynamicFrictionAttr(c['friction'])
    mat.CreateRestitutionAttr(0)
    # Effective normal compliance is an explicit experiment parameter, not a
    # measured candy modulus or a calibrated tool spring model.
    compliance = PhysxSchema.PhysxMaterialAPI.Apply(material.GetPrim())
    compliance.CreateCompliantContactStiffnessAttr(c['normal_stiffness_n_m'])
    compliance.CreateCompliantContactDampingAttr(c['normal_damping_ns_m'])
    colliders = [surface]+[p for p in Usd.PrimRange(needle) if p.HasAPI(UsdPhysics.CollisionAPI)]
    assert len(colliders) >= 2
    for prim in colliders:
        props = PhysxSchema.PhysxCollisionAPI.Apply(prim)
        props.CreateContactOffsetAttr(c['contact_offset_m'])
        props.CreateRestOffsetAttr(0)
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(material, materialPurpose='physics')
    # Capsule/sphere tip proxy only; decorative camera and spring are not colliders.
    report = PhysxSchema.PhysxContactReportAPI.Apply(needle)
    report.CreateThresholdAttr(0)
    (output/'contact_model.json').write_text(json.dumps({
        'needle_body': str(needle.GetPath()), 'surface_collider': cookie,
        'source_scene': c['source_scene'], 'tip_offset_m': list(tip_offset.ExtractTranslation()),
        'tool_mass_assumption_kg': c['tool_mass_kg'], 'tip_radius_assumption_m': c['tip_radius_m'],
        'collision_scope': 'Rigid spherical needle tip against fixed RGB-D triangle surface with assumed effective normal contact compliance; no fracture or articulated tool spring',
        'normal_stiffness_assumption_n_m': c['normal_stiffness_n_m'], 'normal_damping_assumption_ns_m': c['normal_damping_ns_m'],
        'source_sha256': hashlib.sha256((ROOT/c['source_scene']).read_bytes()).hexdigest()}, indent=2)+'\n')
    return str(needle.GetPath()), cookie


def contact_trajectory(cfg, xml, output):
    """Solve contact-adjusted TCP targets with manufacturer URDF kinematics."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    c = cfg['contact']
    rows = np.genfromtxt(ROOT/c['trajectory'], delimiter=',', names=True, dtype=None, encoding='utf-8')
    targets = np.column_stack([rows[f'target_{v}'] for v in 'xyz'])
    targets[:, 2] += c['station_raise_m']
    phases = list(rows['phase'])
    trace = np.array([p.startswith('trace_') for p in phases])
    delta = c['source_clearance_m']+c['command_penetration_m']
    targets[trace, 2] -= delta
    # Smooth the descent and withdrawal at each contact section boundary.
    for i, phase in enumerate(phases):
        if phase not in ('approach', 'retract'):
            continue
        lo, hi = i, i
        while lo > 0 and phases[lo-1] == phase: lo -= 1
        while hi+1 < len(phases) and phases[hi+1] == phase: hi += 1
        blend = (i-lo+1)/(hi-lo+1)
        if phase == 'retract': blend = 1-blend
        targets[i, 2] -= delta*blend
    origins, lower, upper = [], [], []
    for name in cfg['joint_names']:
        joint = xml.find(f"joint[@name='{name}']")
        origin = joint.find('origin')
        transform = np.eye(4)
        transform[:3, :3] = Rotation.from_euler('xyz', [float(x) for x in origin.get('rpy', '0 0 0').split()]).as_matrix()
        transform[:3, 3] = [float(x) for x in origin.get('xyz', '0 0 0').split()]
        assert joint.find('axis').get('xyz') == '0 0 1'
        origins.append(transform)
        lower.append(float(joint.find('limit').get('lower')))
        upper.append(float(joint.find('limit').get('upper')))
    def fk(q):
        transform = np.eye(4); transform[2, 3] = c['base_height_m']
        positions, axes = [], []
        for origin, angle in zip(origins, q):
            transform = transform@origin
            positions.append(transform[:3, 3].copy()); axes.append(transform[:3, 2].copy())
            rz = np.eye(4); cs, sn = np.cos(angle), np.sin(angle)
            rz[:2, :2] = [[cs, -sn], [sn, cs]]
            transform = transform@rz
        transform[:3, 3] += transform[:3, :3]@np.array([0, 0, c['tip_length_m']])
        jacobian = np.stack([np.r_[np.cross(axis, transform[:3, 3]-pos), axis] for axis, pos in zip(axes, positions)], axis=1)
        return transform, jacobian
    q = np.array([rows[f'j{i}_rad'][0] for i in range(1, 7)])
    orientation = fk(q)[0][:3, :3].copy()
    solutions, errors = [], []
    weights = np.diag([1, 1, 1, .2, .2, .2])
    for target in targets:
        for _ in range(60):
            pose, jac = fk(q)
            error = np.r_[target-pose[:3, 3], .5*sum((np.cross(pose[:3, k], orientation[:, k]) for k in range(3)), np.zeros(3))]
            if np.linalg.norm(error) < 1e-7: break
            j = weights@jac
            dq = j.T@np.linalg.solve(j@j.T+1e-8*np.eye(6), weights@error)
            q = np.clip(q+np.clip(dq, -.08, .08), lower, upper)
        errors.append(float(np.linalg.norm(fk(q)[0][:3, 3]-target)))
        solutions.append(q.copy())
    assert max(errors) < 1e-5, max(errors)
    np.savetxt(output/'contact_trajectory.csv', np.column_stack([np.arange(len(rows))/c['fps']*c.get('time_scale', 1), targets, solutions]), delimiter=',', header='time_s,target_x,target_y,target_z,'+','.join(cfg['joint_names']), comments='')
    (output/'trajectory_source.json').write_text(json.dumps({'source': c['trajectory'], 'sha256': hashlib.sha256((ROOT/c['trajectory']).read_bytes()).hexdigest(), 'phases': phases, 'ik_max_error_m': max(errors), 'duration_s': (len(rows)-1)/c['fps']*c.get('time_scale', 1), 'command_penetration_m': c['command_penetration_m']}, indent=2)+'\n')
    return np.array(solutions), targets, phases, fk


def run_contact(app, cfg, xml, output, stagefile, node, samples, contact_paths, keep_open):
    """Drive physical joints and validate ROS readback and pair-filtered contact forces."""
    import numpy as np
    import rclpy
    import omni.timeline
    from isaacsim.core.experimental.prims import Articulation, RigidPrim
    from geometry_msgs.msg import WrenchStamped
    from std_msgs.msg import Bool
    from scipy.spatial.transform import Rotation
    c = cfg['contact']
    qs, targets, phases, fk = contact_trajectory(cfg, xml, output)
    contact = RigidPrim(contact_paths[0], contact_filter_paths=[contact_paths[1]], max_contact_count=64)
    force_pub = node.create_publisher(WrenchStamped, c['force_topic'], 10)
    flag_pub = node.create_publisher(Bool, c['contact_topic'], 10)
    received_forces, received_flags = [], []
    node.create_subscription(WrenchStamped, c['force_topic'], lambda msg: received_forces.append([msg.header.stamp.sec+msg.header.stamp.nanosec*1e-9, msg.wrench.force.x, msg.wrench.force.y, msg.wrench.force.z]), 10)
    node.create_subscription(Bool, c['contact_topic'], lambda msg: received_flags.append(msg.data), 10)
    timeline = omni.timeline.get_timeline_interface()
    timeline.set_looping(False); timeline.play()
    for _ in range(3): app.update()
    articulation = Articulation(cfg['robot_prim'])
    names = list(articulation.dof_names)
    indices = [cfg['joint_names'].index(n) for n in names]
    articulation.set_dof_positions(qs[0, indices])
    articulation.set_dof_velocities(np.zeros(6))
    start = timeline.get_current_time()
    rate = c['fps']/c.get('time_scale', 1)
    duration = (len(qs)-1)/rate
    total = cfg['settle_seconds']+duration+cfg['hold_seconds']
    records = []
    def step(t, record):
        elapsed = np.clip(t-cfg['settle_seconds'], 0, duration)
        frame = elapsed*rate; lo = min(int(frame), len(qs)-1); hi = min(lo+1, len(qs)-1); f = frame-lo
        desired = qs[lo]*(1-f)+qs[hi]*f
        target = targets[lo]*(1-f)+targets[hi]*f
        phase = phases[lo] if cfg['settle_seconds'] <= t < cfg['settle_seconds']+duration else 'settle'
        articulation.set_dof_position_targets(desired[indices])
        articulation.set_dof_velocity_targets(((qs[hi]-qs[lo])*rate)[indices] if phase != 'settle' else np.zeros(6))
        gravity = articulation.get_dof_gravity_compensation_forces().numpy()
        # A world-fixed joint may retain the floating-base tensor layout: root
        # wrench first, then the six joint efforts (documented 6.2 API layout).
        assert gravity.shape in ((1, 6), (1, 12)), gravity.shape
        articulation.set_dof_efforts(gravity[:, -6:])
        app.update()
        force = contact.get_contact_force_matrix(dt=1/cfg['physics_hz']).numpy().reshape(-1, 3).sum(axis=0)
        force_n = float(np.linalg.norm(force))
        if not np.isfinite(force).all() or force_n > c['force_abort_n']:
            pos, quat = contact.get_world_poses()
            actual_tip = pos.numpy()[0]+Rotation.from_quat(quat.numpy()[0][[1, 2, 3, 0]]).apply([0, 0, c['tip_length_m']])
            failure = {'phase': phase, 'time': timeline.get_current_time(), 'force_n': force_n, 'target': target.tolist(), 'tcp': actual_tip.tolist()}
            (output/'failure.json').write_text(json.dumps(failure, indent=2)+'\n')
            (output/'contact_samples_partial.json').write_text(json.dumps(records, indent=2)+'\n')
            timeline.pause()
            raise RuntimeError(f'Experimental contact force limit exceeded: {failure}')
        tm = timeline.get_current_time()
        msg = WrenchStamped(); msg.header.stamp.sec = int(tm); msg.header.stamp.nanosec = int((tm-int(tm))*1e9); msg.header.frame_id = 'world'
        msg.wrench.force.x, msg.wrench.force.y, msg.wrench.force.z = map(float, force)
        force_pub.publish(msg); flag_pub.publish(Bool(data=force_n > c['force_threshold_n']))
        for _ in range(4): rclpy.spin_once(node, timeout_sec=0)
        if record:
            pos, quat = contact.get_world_poses()
            qxyzw = quat.numpy()[0][[1, 2, 3, 0]]
            tcp = pos.numpy()[0]+Rotation.from_quat(qxyzw).apply([0, 0, c['tip_length_m']])
            actual_q = articulation.get_dof_positions().numpy()[0]
            expected_tcp = fk(actual_q[[names.index(n) for n in cfg['joint_names']]])[0][:3, 3]
            assert np.linalg.norm(tcp-expected_tcp) < .001, ('Physical/URDF frame mismatch', tcp, expected_tcp)
            records.append({'time': tm, 'phase': phase, 'target': target.tolist(), 'tcp': tcp.tolist(), 'contact_force_world_n': force.tolist(), 'contact_force_n': force_n, 'xy_error_m': float(np.linalg.norm(tcp[:2]-target[:2])), 'z_error_m': float(tcp[2]-target[2])})
    deadline = time.monotonic()+300
    last_phase = None
    while app.is_running() and timeline.get_current_time()-start < total:
        if time.monotonic() > deadline: raise TimeoutError('Contact validation timed out')
        step(timeline.get_current_time()-start, True)
        if records[-1]['phase'] != last_phase:
            last_phase = records[-1]['phase']
            print('CONTACT_PHASE', last_phase, 't=', round(records[-1]['time'], 2), flush=True)
    trace = [r for r in records if r['phase'].startswith('trace_')]
    inspection = [r for r in records if 'inspection' in r['phase'] and 'approach' not in r['phase'] and 'transfer' not in r['phase']]
    phase_stats = {}
    for phase in sorted(set(r['phase'] for r in trace)):
        group = [r for r in trace if r['phase'] == phase]
        phase_stats[phase] = {'samples': len(group), 'contact_fraction': float(np.mean([r['contact_force_n'] > c['force_threshold_n'] for r in group])), 'max_xy_error_m': max(r['xy_error_m'] for r in group), 'peak_normal_force_n': max(r['contact_force_n'] for r in group)}
    complete_states = bool(samples) and all(len(s[k]) == 6 and np.isfinite(s[k]).all() for s in samples for k in ['position', 'velocity', 'effort'])
    velocity_limits = np.array([float(xml.find(f"joint[@name='{n}']/limit").get('velocity')) for n in cfg['joint_names']])
    effort_limits = np.array([float(xml.find(f"joint[@name='{n}']/limit").get('effort')) for n in cfg['joint_names']])
    ordered = [[s['name'].index(n) for n in cfg['joint_names']] for s in samples]
    velocity_peak = np.max([np.abs(np.array(s['velocity'])[idx]) for s, idx in zip(samples, ordered)], axis=0)
    effort_peak = np.max([np.abs(np.array(s['effort'])[idx]) for s, idx in zip(samples, ordered)], axis=0)
    report = {'scope': cfg['scope'], 'stage': str(stagefile.relative_to(ROOT)), 'topic': cfg['topic'], 'joint_state_messages': len(samples), 'force_topic_messages': len(received_forces), 'contact_topic_messages': len(received_flags), 'duration_s': duration, 'phases': phase_stats,
              'joint_names': samples[-1]['name'] if samples else [],
              'joint_max_abs_velocity_rad_s': np.max(np.abs([s['velocity'] for s in samples]), axis=0).tolist() if samples else [],
              'joint_max_abs_effort_nm': np.max(np.abs([s['effort'] for s in samples]), axis=0).tolist() if samples else [],
              'simulated_joint_state_rate_hz': (len(samples)-1)/(samples[-1]['time']-samples[0]['time']) if len(samples)>1 else 0,
              'peak_contact_force_n': max(r['contact_force_n'] for r in records), 'inspection_peak_force_n': max((r['contact_force_n'] for r in inspection), default=0),
              'checks': {'joint_states_received': len(samples)>100 and complete_states, 'contact_topics_received': len(received_forces)>100 and any(received_flags), 'four_trace_sections': len(phase_stats)==4, 'trace_contact': bool(phase_stats) and all(s['contact_fraction']>=c['trace_contact_fraction_min'] for s in phase_stats.values()), 'xy_tracking': bool(trace) and max(r['xy_error_m'] for r in trace)<c['trace_xy_tolerance_m'], 'inspection_no_contact': bool(inspection) and max(r['contact_force_n'] for r in inspection)<c['force_threshold_n']}}
    report['checks']['joint_velocity_limits'] = bool(np.all(velocity_peak <= velocity_limits))
    report['checks']['joint_effort_range'] = bool(np.all(effort_peak <= effort_limits))
    report['joint_velocity_limits_rad_s'] = velocity_limits.tolist()
    report['joint_effort_limits_nm'] = effort_limits.tolist()
    for filename, value in [('contact_samples.json', records), ('joint_states.json', samples), ('contact_ros_received.json', received_forces), ('validation.json', report)]:
        (output/filename).write_text(json.dumps(value, indent=2)+'\n')
    print('CONTACT_VALIDATED', json.dumps(report), flush=True)
    assert all(report['checks'].values()), report['checks']
    if keep_open:
        print('CONTACT_LIVE_REPEAT', flush=True)
        while app.is_running():
            t = (timeline.get_current_time()-start) % total if c.get('repeat_live') else total
            step(t, False)
            # No unbounded validation logs during the live preview.
            samples.clear(); received_forces.clear(); received_flags.clear()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--keep-open', action='store_true')
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text())
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            argv = (proc/'cmdline').read_bytes()
            exe = argv.split(b'\0')[0].decode()
        except (OSError, UnicodeError):
            continue
        if b'ros2cli' in argv:
            continue  # Bundled ROS CLI/daemon is CPU-only, not another SimulationApp.
        if Path(exe).name == 'blender' or '/isaacsim/kit/' in exe:
            raise RuntimeError(f'Close Blender/Isaac Sim first: {proc.name}')
    exp = ROOT/cfg.get('run_root', cfg.get('experiment'))
    run_id = datetime.now(ZoneInfo('Asia/Seoul')).strftime('%y%m%d_%H%M%S_%f')
    output = ROOT/cfg['output']/run_id
    log = exp/'log'/run_id
    data = exp/'data'
    for directory in [output, log] + ([] if cfg.get('saved_scene') else [data, exp/'config']):
        directory.mkdir(parents=True, exist_ok=True)
    link = exp/'config'/args.config.name
    if not cfg.get('saved_scene') and not link.exists():
        link.symlink_to(os.path.relpath(args.config.resolve(), link.parent))
    (log/'config.json').write_text(json.dumps(cfg, indent=2)+'\n')
    if cfg.get('saved_scene'):
        urdf = ROOT/cfg['urdf']
        xml = ET.parse(urdf).getroot()
        mesh_sources = [{'scene': cfg['saved_scene'], 'sha256': hashlib.sha256((ROOT/cfg['saved_scene']).read_bytes()).hexdigest()}]
    else:
        urdf, xml, mesh_sources = prepare_urdf(cfg, data)
    (log/'sources.json').write_text(json.dumps(mesh_sources, indent=2)+'\n')
    os.environ['ROS_DISTRO'] = 'jazzy'
    os.environ['RMW_IMPLEMENTATION'] = 'rmw_fastrtps_cpp'
    os.environ['ROS_DOMAIN_ID'] = str(cfg['domain_id'])
    print('JOINT_STATE_RUN', output, flush=True)
    from isaacsim import SimulationApp
    app = SimulationApp({'headless': args.headless, 'width': 1280, 'height': 900,
                         'window_width': 1440, 'window_height': 1000,
                         'renderer': 'RayTracedLighting', 'limit_cpu_threads': 8})
    exit_code = 0
    try:
        import omni.kit.app
        ext = omni.kit.app.get_app().get_extension_manager()
        for name in ['omni.scene.optimizer.core', 'isaacsim.robot.schema',
                     'isaacsim.asset.importer.urdf', 'isaacsim.ros2.bridge',
                     'isaacsim.sensors.physics', 'isaacsim.core.experimental.prims']:
            ext.set_extension_enabled_immediate(name, True)
        for _ in range(10):
            app.update()
        import numpy as np
        import omni.usd
        import omni.timeline
        import omni.graph.core as og
        from pxr import Usd, UsdGeom, UsdPhysics, UsdLux, Gf, Sdf, PhysxSchema
        from isaacsim.asset.importer.urdf.impl import URDFImporter, URDFImporterConfig
        from isaacsim.core.simulation_manager import SimulationManager
        from isaacsim.core.experimental.prims import Articulation
        from omni.kit.viewport.utility import get_active_viewport
        from isaacsim.core.utils.viewports import set_camera_view
        import rclpy
        from sensor_msgs.msg import JointState
        from rclpy.qos import qos_profile_sensor_data
        assert SimulationManager.get_active_physics_engine() == 'physx', 'Measured efforts require PhysX'
        names = cfg['joint_names']
        if cfg.get('saved_scene'):
            # Keep the adopted asset immutable: simulation edits live in a new
            # run layer, with no rebuilding or experimental-source dependency.
            stagefile = output/'station_run.usda'
            stage = Usd.Stage.CreateNew(str(stagefile))
            stage.GetRootLayer().subLayerPaths = [os.path.relpath(ROOT/cfg['saved_scene'], output)]
            stage.SetDefaultPrim(stage.GetPrimAtPath('/World'))
            UsdGeom.SetStageMetersPerUnit(stage, 1)
            UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
            # Kit playback requires the range on the root layer, even when
            # the adopted sublayer already has a valid time-code range.
            stage.SetTimeCodesPerSecond(cfg['physics_hz'])
            stage.SetFramesPerSecond(60)
            stage.SetStartTimeCode(0)
            stage.SetEndTimeCode(1000000)
            stage.GetRootLayer().Save()
            assert omni.usd.get_context().open_stage(str(stagefile))
            for _ in range(30): app.update()
            stage = omni.usd.get_context().get_stage()
            contact_paths = (cfg['contact']['needle_body'], cfg['contact']['surface_collider'])
            assert all(stage.GetPrimAtPath(path) for path in contact_paths)
            assert stage.GetPrimAtPath('/World/ROS_JointStates/Publish')
        else:
            import_cfg = URDFImporterConfig(
                urdf_path=str(urdf), usd_path=str(output/'robot'), fix_base=True,
                allow_self_collision=False, collision_from_visuals=False,
                robot_type='Manipulator', joint_drive_type='force', joint_target_type='position',
                override_joint_stiffness=dict(zip(names, cfg['stiffness_nm_per_rad'])),
                override_joint_damping=dict(zip(names, cfg['damping_nm_s_per_rad'])))
            robot_file = URDFImporter(import_cfg).import_urdf()
            assert robot_file, 'URDF importer returned no robot'
            print('ROBOT_IMPORTED', robot_file, flush=True)
            stagefile = output/'m1013_joint_states.usda'
            stage = Usd.Stage.CreateNew(str(stagefile))
            world = UsdGeom.Xform.Define(stage, '/World').GetPrim()
            stage.SetDefaultPrim(world)
            UsdGeom.SetStageMetersPerUnit(stage, 1)
            UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
            stage.SetTimeCodesPerSecond(cfg['physics_hz'])
            stage.SetFramesPerSecond(60)
            stage.SetStartTimeCode(0)
            stage.SetEndTimeCode(1000000)
            physics = UsdPhysics.Scene.Define(stage, '/World/PhysicsScene')
            physics.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
            physics.CreateGravityMagnitudeAttr(9.81)
            physx = PhysxSchema.PhysxSceneAPI.Apply(physics.GetPrim())
            physx.CreateTimeStepsPerSecondAttr(cfg['physics_hz'])
            robot = stage.DefinePrim(cfg['robot_prim'], 'Xform')
            robot.GetReferences().AddReference(os.path.relpath(robot_file, output))
            # Isaac Sim 6.2 importer emits a multi-physics asset with no selection.
            # Select PhysX explicitly so links and joints are composed into the stage.
            variant = robot.GetVariantSet('Physics')
            assert 'physx' in variant.GetVariantNames(), variant.GetVariantNames()
            variant.SetVariantSelection('physx')
            bounds = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy']).ComputeWorldBound(robot).ComputeAlignedRange()
            size = list(bounds.GetSize())
            assert 1.2 < size[2] < 1.8 and max(size[:2]) < 1, ('Unexpected M1013 mesh dimensions', size)
            joints = [p for p in stage.Traverse() if p.IsA(UsdPhysics.RevoluteJoint)]
            roots = [p for p in stage.Traverse() if p.HasAPI(UsdPhysics.ArticulationRootAPI)]
            assert len(joints) == 6 and len(roots) == 1, (len(joints), [str(p.GetPath()) for p in roots])
            for p in roots:
                pa = PhysxSchema.PhysxArticulationAPI.Apply(p)
                pa.CreateSolverPositionIterationCountAttr(16)
                pa.CreateSolverVelocityIterationCountAttr(4)
            # A floor below the URDF origin avoids an initial base/floor penetration.
            floor = UsdGeom.Cube.Define(stage, '/World/Ground')
            floor.CreateSizeAttr(1)
            xf = UsdGeom.Xformable(floor)
            xf.AddTranslateOp().Set((0, 0, -0.07))
            xf.AddScaleOp().Set((8, 8, 0.1))
            floor.CreateDisplayColorAttr([(0.55, 0.55, 0.55)])
            UsdPhysics.CollisionAPI.Apply(floor.GetPrim())
            dome = UsdLux.DomeLight.Define(stage, '/World/Light')
            dome.CreateIntensityAttr(800)
            dome.CreateColorAttr((0.8, 0.83, 0.88))
            contact_paths = prepare_contact_scene(stage, robot, cfg, output) if cfg.get('contact') else None
            stage.GetRootLayer().customLayerData = {'scope': cfg['scope'], 'ros_topic': cfg['topic']}
            stage.GetRootLayer().Save()
            omni.usd.get_context().open_stage(str(stagefile))
            for _ in range(30):
                app.update()
            stage = omni.usd.get_context().get_stage()
            keys = og.Controller.Keys
            connections = [('Tick.outputs:tick', 'Read.inputs:execIn'),
                           ('Read.outputs:execOut', 'Publish.inputs:execIn'),
                           ('Time.outputs:simulationTime', 'Publish.inputs:timeStamp'),
                           ('Context.outputs:context', 'Publish.inputs:context')]
            for field in ['jointNames', 'jointPositions', 'jointVelocities', 'jointEfforts',
                          'jointDofTypes', 'stageMetersPerUnit', 'sensorTime']:
                connections.append((f'Read.outputs:{field}', f'Publish.inputs:{field}'))
            og.Controller.edit({'graph_path': '/World/ROS_JointStates', 'evaluator_name': 'execution'}, {
                keys.CREATE_NODES: [('Tick', 'omni.graph.action.OnPlaybackTick'),
                                    ('Read', 'isaacsim.sensors.physics.IsaacReadJointState'),
                                    ('Time', 'isaacsim.core.nodes.IsaacReadSimulationTime'),
                                    ('Context', 'isaacsim.ros2.bridge.ROS2Context'),
                                    ('Publish', 'isaacsim.ros2.bridge.ROS2PublishJointState')],
                keys.CONNECT: connections,
                keys.SET_VALUES: [('Read.inputs:prim', [Sdf.Path(str(roots[0].GetPath()))]),
                                  ('Publish.inputs:topicName', cfg['topic']),
                                  ('Context.inputs:useDomainIDEnvVar', True)]})
            stage.GetRootLayer().Save()
        assert UsdGeom.GetStageMetersPerUnit(stage) == 1
        assert UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z
        viewport = get_active_viewport()
        if viewport:
            set_camera_view(eye=[2.1, -2.2, 2.0], target=[.45, 0, 1.0])
        rclpy.init()
        node = rclpy.create_node('m1013_joint_state_validation')
        samples = []
        def receive(msg):
            samples.append({'time': msg.header.stamp.sec + msg.header.stamp.nanosec*1e-9,
                            'name': list(msg.name), 'position': list(msg.position),
                            'velocity': list(msg.velocity), 'effort': list(msg.effort)})
        node.create_subscription(JointState, cfg['topic'], receive, qos_profile_sensor_data)
        if contact_paths:
            run_contact(app, cfg, xml, output, stagefile, node, samples, contact_paths, args.keep_open)
            node.destroy_node()
            rclpy.shutdown()
            return
        timeline = omni.timeline.get_timeline_interface()
        timeline.set_looping(False)
        timeline.play()
        for _ in range(3):
            app.update()
        articulation = Articulation(cfg['robot_prim'])
        dof_names = list(articulation.dof_names)
        assert set(dof_names) == set(names), dof_names
        target = np.zeros(6, dtype=np.float32)
        articulation.set_dof_positions(target)
        articulation.set_dof_velocities(target)
        articulation.set_dof_position_targets(target)
        start = timeline.get_current_time()
        motion_start = cfg['settle_seconds'] + cfg['hold_seconds']
        motion_end = motion_start + cfg['motion_seconds']
        total = motion_end + cfg['settle_seconds'] + cfg['hold_seconds']
        wall_deadline = time.monotonic()+180
        while app.is_running() and timeline.get_current_time()-start < total:
            if time.monotonic() > wall_deadline:
                raise TimeoutError('Simulation clock did not complete the validation interval')
            t = timeline.get_current_time()-start
            q = target.copy()
            if motion_start <= t < motion_end:
                q[dof_names.index(cfg['test_joint'])] = cfg['test_amplitude_rad']*math.sin(2*math.pi*(t-motion_start)/cfg['motion_seconds'])
            articulation.set_dof_position_targets(q)
            app.update()
            rclpy.spin_once(node, timeout_sec=0)
        articulation.set_dof_position_targets(target)
        # Final settled readback, no commanded-effort array substituted for measurements.
        assert len(samples) > 30, f'Only {len(samples)} ROS messages received'
        for sample in samples:
            assert set(sample['name']) == set(names)
            assert all(len(sample[field]) == 6 for field in ['position', 'velocity', 'effort'])
            assert all(np.isfinite(sample[field]).all() for field in ['position', 'velocity', 'effort'])
        stationary = [s for s in samples if s['time'] >= samples[-1]['time']-cfg['hold_seconds']]
        vmax = np.max(np.abs([s['velocity'] for s in stationary]), axis=0)
        pmax = np.max(np.abs([s['position'] for s in stationary]), axis=0)
        tmax = np.max(np.abs([s['effort'] for s in stationary]), axis=0)
        report = {'scope': cfg['scope'], 'stage': str(stagefile.relative_to(ROOT)),
                  'backend': 'physx', 'ros_domain_id': cfg['domain_id'], 'topic': cfg['topic'],
                  'messages_received': len(samples), 'dof_names': samples[-1]['name'],
                  'stationary_max_abs_velocity_rad_s': vmax.tolist(),
                  'stationary_max_abs_position_rad': pmax.tolist(),
                  'stationary_max_abs_effort_nm': tmax.tolist(),
                  'latest_message': samples[-1],
                  'position_range_rad': np.ptp([s['position'] for s in samples], axis=0).tolist(),
                  'simulated_rate_hz': (len(samples)-1)/(samples[-1]['time']-samples[0]['time']),
                  'checks': {'settled_velocity': bool(np.max(vmax)<cfg['hold_velocity_tolerance_rad_s']),
                             'settled_position': bool(np.max(pmax)<cfg['position_tolerance_rad']),
                             'motion_observed': bool(np.max(np.ptp([s['position'] for s in samples],axis=0))>0.05)}}
        (output/'joint_states.json').write_text(json.dumps(samples, indent=2)+'\n')
        (output/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
        print('JOINT_STATES_VERIFIED', json.dumps(report), flush=True)
        assert all(report['checks'].values()), report['checks']
        node.destroy_node()
        rclpy.shutdown()
        if args.keep_open:
            print('JOINT_STATES_LIVE', cfg['topic'], flush=True)
            while app.is_running():
                app.update()
    except BaseException:
        exit_code = 1
        import traceback
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        raise
    finally:
        app.close(exit_code=exit_code)


if __name__ == '__main__':
    main()
