"""Validated point visits and air drawing from image-derived workspace coordinates."""
import csv,json,subprocess,sys,hashlib
import cv2
import imageio_ffmpeg
import numpy as np
from .workspace import require_current,assess_view,CalibrationError
from .kinematics import fk,solve


def air_draw(C,root,config_path,args):
    from .pipeline import read,write,digest
    asset=root/C['asset_dir'];out=root/C['output_dir'];cal=read(out/'workspace_calibration.json')
    require_current(cal,C,C['resolution']);verification=read(out/'verification.json')
    if not verification['passed']:raise CalibrationError('Verification did not pass')
    if verification.get('calibration_sha256')!=digest(cal):raise CalibrationError('Verification belongs to another calibration')
    if cal.get('config_sha256')!=digest(C):raise CalibrationError('Configuration changed; recalibrate')
    intrinsics=read(asset/'intrinsics.json')[C['global_camera']]
    if cal.get('intrinsics_sha256')!=digest(intrinsics):raise CalibrationError('Intrinsics changed; recalibrate')
    image_path=out/'measurements/global.png'
    if hashlib.sha256(image_path.read_bytes()).hexdigest()!=cal['source_image_sha256']:raise CalibrationError('Capture changed; recalibrate')
    assess_view(cv2.imread(str(image_path)),cal,C)
    kin=read(asset/'kinematics.json');frames=read(asset/'registered_frames.json')
    origins=np.array(kin['origins']);base=np.array(kin['T_world_base']);tool=np.array(kin['T_flange_tcp_nominal']);q=np.array(kin['q_park_rad'])
    world_board=np.array(frames['T_world_board_registered']);pose=fk(q,origins,base,tool)[0];orientation=pose[:3,:3]
    points={r['id']:np.array(r['estimated_board_m']) for r in verification['points']}
    height=frames['verification_plane_height_m']+C['hover_above_verification_m'];center=points[20].copy();center[2]=height
    def world(v):return (world_board@np.r_[v,1])[:3]
    way=[('park',pose[:3,3]),('approach',world([center[0],center[1],C['approach_height_board_m']]))]
    for mid in [20,21,22,23,24]:
        p=points[mid].copy();p[2]=height;way.append((f'verify_{mid}',world(p)))
    triangle=[world(center+np.array([xy[0],xy[1],0])) for xy in C['triangle_board_xy_m']]
    for i,vertex in enumerate(triangle):way.append(('draw_approach' if i==0 else f'triangle_{i}',vertex))
    way.extend([('retract',world([center[0],center[1],C['approach_height_board_m']])),('return',pose[:3,3])])
    positions=[pose[:3,3]];labels=['park'];visits=[]
    for (oldname,a),(name,b) in zip(way[:-1],way[1:]):
        count=max(2,int(np.ceil(np.linalg.norm(b-a)/C['cartesian_speed_m_s']*C['fps'])))
        for t in np.linspace(0,1,count+1)[1:]:positions.append(a+(b-a)*t);labels.append(name)
        if name.startswith('verify_'):visits.append({'frame':len(positions),'id':int(name.split('_')[1])})
        if name.startswith('verify_'):
            for _ in range(C['fps']//2):positions.append(b);labels.append(name+'_hold')
    solutions=[];errors=[]
    for target in positions:
        q=solve(target,q,origins,base,tool,orientation);solutions.append(q.copy());errors.append(float(np.linalg.norm(fk(q,origins,base,tool)[0][:3,3]-target)))
    solutions=np.array(solutions);step=float(np.abs(np.diff(solutions,axis=0)).max())
    if step>C['max_joint_step_rad']:raise CalibrationError(f'Joint step too large: {step}')
    with (out/'trajectory.csv').open('w',newline='') as f:
        writer=csv.writer(f);writer.writerow(['frame','phase','target_x_m','target_y_m','target_z_m']+[f'q{i}_rad' for i in range(1,7)])
        for i,(pos,angles,label) in enumerate(zip(positions,solutions,labels),1):writer.writerow([i,label,*pos,*angles])
    write(out/'trajectory_plan.json',{'frames':len(positions),'fps':C['fps'],'visits':visits,'max_joint_step_rad':step,'max_ik_error_m':max(errors),
        'triangle_vertices_world_m':[v.tolist() for v in triangle],
        'source_calibration_sha256':cal['source_image_sha256'],'path_source':'independent marker image estimates, registered board axes and configured offsets',
        'hover_above_verification_plane_m':C['hover_above_verification_m'],'execution':'FK/IK kinematic robot, no force/contact dynamics',
        'hand_eye_status':'nominal v06 transform','tcp_status':'nominal v06 geometry; actual regrip calibration is separate'})
    sys.path.insert(0,str(root/'scripts/calibration'))
    from run_calibration import check_renderers
    check_renderers()
    subprocess.run([args.blender,'-b','--factory-startup','--threads','4','--python-exit-code','1','--python',str(root/'src/calibration/station_blender.py'),'--','--config',str(config_path),'--trajectory'],cwd=root,check=True)
    check_renderers()
    subprocess.run([args.isaac_python,'--no-ros-env',str(root/'src/calibration/isaac_station.py'),'--config',str(config_path),'--trajectory','--ffmpeg',imageio_ffmpeg.get_ffmpeg_exe()],cwd=root,check=True,start_new_session=True)
    if not read(out/'isaac_motion_validation.json')['passed']:raise CalibrationError('Isaac motion validation failed')
