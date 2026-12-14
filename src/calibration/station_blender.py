"""Prepare the v03-derived calibration station or apply an image-derived joint path."""
import argparse,hashlib,json,math,sys,re,shutil
from pathlib import Path
import bpy
import numpy as np
from mathutils import Matrix,Vector
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'src/assets'))
from calibration.kinematics import fk,solve
from build_d405 import mat,box,cyl,save
from export_scene_usd import export_scene_usd


def camera_intrinsics(scene,cam,resolution):
    width,height=resolution
    p=cam.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(),x=width,y=height,scale_x=1,scale_y=1)
    return {'resolution':resolution,'K':[[p[0][0]*width/2,0,(1-p[0][2])*width/2],[0,p[1][1]*height/2,(1+p[1][2])*height/2],[0,0,1]],
            'distortion':[0.,0.,0.,0.,0.],'status':'Isaac/Blender pinhole model intrinsics; replace with device calibration on hardware'}


def set_joints(robot,q):
    for i,angle in enumerate(q,1):robot[f'J{i}_deg']=math.degrees(float(angle))
    robot.update_tag();bpy.context.view_layer.update()


def textured_tag(name,center,size,image_path,col):
    # White border is 60 pixels around a 480-pixel binary marker.
    r=size*1.25/2;x,y,z=center
    mesh=bpy.data.meshes.new(name);mesh.from_pydata([(x-r,y-r,z),(x+r,y-r,z),(x+r,y+r,z),(x-r,y+r,z)],[],[(0,1,2,3)])
    mesh.update();obj=bpy.data.objects.new(name,mesh);col.objects.link(obj)
    uv=mesh.uv_layers.new(name='UVMap')
    for loop,coord in zip(uv.data,[(0,0),(1,0),(1,1),(0,1)]):loop.uv=coord
    material=mat(name+'_mat',(1,1,1),0,.9);node=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    tex=material.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(image_path),check_existing=True);tex.interpolation='Closest'
    material.node_tree.links.new(tex.outputs['Color'],node.inputs['Base Color'])
    material.node_tree.links.new(tex.outputs['Color'],node.inputs['Emission Color']);node.inputs['Emission Strength'].default_value=.12
    node.inputs['Specular IOR Level'].default_value=.05;mesh.materials.append(material)
    return obj


def prepare(C):
    out=ROOT/C['asset_dir'];result=ROOT/C['output_dir'];out.mkdir(parents=True,exist_ok=True);result.mkdir(parents=True,exist_ok=True)
    for src,name in [('assets/robots/doosan_m1013/LICENSE','DOOSAN_LICENSE'),('assets/grippers/onrobot_rg2/v01/simready_usd/LICENSE.txt','ONROBOT_LICENSE')]:
        shutil.copyfile(ROOT/src,out/name)
    hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in (C['source_booth'],C['source_tool'])}
    bpy.ops.wm.open_mainfile(filepath=str(ROOT/C['source_booth']));s=bpy.context.scene;s.name='Calibration_Station_V05';s.frame_set(C['source_frame']);bpy.context.view_layer.update()
    # Freeze all existing booth poses, then remove only requested participant/scoring parts and R01 hardware.
    frozen={o:o.matrix_world.copy() for o in s.objects}
    for o,world in frozen.items():o.animation_data_clear();o.matrix_world=world
    removed=[]
    for o in list(s.objects):
        drop=any(o.name.startswith(n) for n in C['remove_prefixes']) or any(c.name in C['remove_collections'] for c in o.users_collection)
        hardware=o.name.startswith('R01_') and o.name[4:].startswith(('NCELL_','MF1013_','D405_','Doosan_Mark'))
        if drop or hardware:removed.append(o.name);bpy.data.objects.remove(o,do_unlink=True)
    static={o.name:list(map(list,o.matrix_world)) for o in s.objects if o.name.startswith(('R02_','R03_'))}
    with bpy.data.libraries.load(str(ROOT/C['source_tool']),link=False) as (_,dst):dst.scenes=[C['source_tool_scene']]
    source=dst.scenes[0];bpy.context.window.scene=source;source.frame_set(1);bpy.context.view_layer.update()
    robot=next(o for o in source.objects if re.fullmatch(r'M1013(?:\.\d+)?',o.name))
    def descendants(o):return [o]+[d for child in o.children for d in descendants(child)]
    objects=descendants(robot)
    col=bpy.data.collections.new('R01_CONTROLLED_V06');s.collection.children.link(col)
    for o in objects:
        for old in list(o.users_collection):old.objects.unlink(o)
        col.objects.link(o)
        o.name='R01_'+re.sub(r'\.\d{3}$','',o.name)
    robot.animation_data_clear();robot.location=C['robot_world_translation_m']
    bpy.context.window.scene=s;bpy.data.scenes.remove(source);s.frame_set(1);bpy.context.view_layer.update()
    # Factory tool pose is a setup input; camera extrinsic truth is kept in evaluation output only.
    origins=np.array([s.objects[f'R01_J{i}_origin'].matrix_basis for i in range(1,7)],dtype=float)
    base=np.array(robot.matrix_world);flange=s.objects['R01_M1013_link_6'];tip=s.objects['R01_NCELL_needle_tip_actual']
    tool=np.array(flange.matrix_world.inverted()@tip.matrix_world)
    q=np.array([math.radians(robot[f'J{i}_deg']) for i in range(1,7)])
    cabinet=s.objects['R01_Cabinet_top'];bb=[cabinet.matrix_world@Vector(v) for v in cabinet.bound_box]
    center=Vector((cabinet.matrix_world.translation.x,cabinet.matrix_world.translation.y,max(p.z for p in bb)+C['board_surface_offset_m']))
    if C.get('global_camera_raise_m'):
        cam=s.objects[C['global_camera']];old=cam.matrix_world.copy()
        pos=old.translation+Vector((0,0,C['global_camera_raise_m']))
        aimed=Matrix.Translation(pos)@(center-pos).to_track_quat('-Z','Y').to_matrix().to_4x4()
        delta=aimed@old.inverted()
        for o in s.objects:
            if o.name.startswith('R01_ZED'):
                if any(k in o.name for k in ('Wall_Plate','Wall_Fastener','Support_Arm')):o.location.z+=C['global_camera_raise_m']
                else:o.matrix_world=delta@o.matrix_world
        bpy.context.view_layer.update()
    world_board=np.eye(4);world_board[:3,3]=center
    board_robot=np.linalg.inv(base)@world_board
    targets=bpy.data.collections.new('R01_CALIBRATION_TARGETS');s.collection.children.link(targets)
    for mid,xy in C['marker_centers_board_m'].items():textured_tag(f'R01_Workspace_ArUco_{mid}',center+Vector((*xy,0)),C['marker_size_m'],out/'textures'/f'aruco_{mid}.png',targets)
    z=C['verification_height_m'];white=mat('Verification board white',(.8,.8,.8),0,.95)
    box('R01_Verification_Plate',center+Vector((0,0,z-.001)),(C['verification_plate_size_m'],C['verification_plate_size_m'],.002),targets,None,white,.0005)
    for x in (-.034,.034):
        for y in (-.034,.034):cyl(f'R01_Verification_Support_{x}_{y}',center+Vector((x,y,z/2)),.0015,z,targets,None,white,n=16)
    for mid,xy in C['verification_centers_board_m'].items():textured_tag(f'R01_Verification_ArUco_{mid}',center+Vector((*xy,z+.0001)),C['verification_marker_size_m'],out/'textures'/f'aruco_{mid}.png',targets)
    target=np.array(center)+C['park_tcp_board_m']
    start=fk(q,origins,base,tool)[0][:3,3]
    print('IK_START',start.tolist(),'EVALUATED',list(tip.matrix_world.translation),'TARGET',target.tolist(),flush=True)
    assert np.linalg.norm(start-np.array(tip.matrix_world.translation))<1e-4
    orientation=fk(q,origins,base,tool)[0][:3,:3]
    for point in np.linspace(start,target,50):q=solve(point,q,origins,base,tool,orientation)
    set_joints(robot,q)
    error=float(np.linalg.norm(np.array(tip.matrix_world.translation)-target));assert error<.0001,error
    s.frame_start=1;s.frame_end=1;s.render.fps=C['fps'];s.render.resolution_x,s.render.resolution_y=C['resolution'];s.render.resolution_percentage=100
    s.camera=s.objects['Booth_Front'];s['scope']=C['scope'];s['active_robot']='R01';s['other_robots_static']=True
    intrinsics={name:camera_intrinsics(s,s.objects[name],C['resolution']) for name in (C['global_camera'],C['wrist_camera'])}
    conversion=Matrix.Diagonal((1,-1,-1,1));truth={}
    for name in intrinsics:
        world_camera=s.objects[name].matrix_world@conversion
        truth[name]={'T_world_camera':list(map(list,world_camera)),'T_camera_board':list(map(list,world_camera.inverted()@Matrix(world_board.tolist())))}
    kin={'origins':origins.tolist(),'T_world_base':base.tolist(),'T_flange_tcp_nominal':tool.tolist(),'q_park_rad':q.tolist(),'tcp_status':'nominal v06 geometry, not regrip calibrated'}
    wrist_world=np.array(s.objects[C['wrist_camera']].matrix_world@conversion)
    kin['T_flange_wrist_camera_nominal']=(np.linalg.inv(np.array(flange.matrix_world))@wrist_world).tolist()
    kin['T_wrist_camera_tcp_nominal']=(np.linalg.inv(wrist_world)@np.array(tip.matrix_world)).tolist()
    kin['hand_eye_status']='nominal v06 CAD transform, not estimated from multiple robot poses'
    frames={'T_world_base':base.tolist(),'T_base_board_registered':board_robot.tolist(),'T_world_board_registered':world_board.tolist(),
            'registration_status':'known installation geometry in simulation; real base-board registration must be measured once',
            'verification_plane_height_m':z+.0001,'nominal_tool_tcp_m':[0,0,-.35]}
    for name,data in [('intrinsics',intrinsics),('kinematics',kin),('registered_frames',frames)]:
        (out/(name+'.json')).write_text(json.dumps(data,indent=2)+'\n')
    (result/'evaluation_truth.json').write_text(json.dumps({'cameras':truth,'independent_markers':C['verification_centers_board_m'],'park_tcp_world_m':list(tip.matrix_world.translation)},indent=2)+'\n')
    for other in list(bpy.data.scenes):
        if other!=s:bpy.data.scenes.remove(other)
    assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in hashes.items())
    assert all(n in s.objects and np.allclose(s.objects[n].matrix_world,m,atol=1e-6) for n,m in static.items())
    save(out/'station.blend')
    export_scene_usd(out/'station.usdc',cutout_objects=['Donghaengi','Maeryeogi'],export_animation=False,xform_op_mode='MAT')
    info={'scope':C['scope'],'source_sha256':hashes,'removed_objects':removed,'static_neighbor_objects':len(static),'park_tcp_error_m':error,'source_files_unchanged':True,'markers_only_on':'R01','files':['station.blend','station.usdc','intrinsics.json','kinematics.json','registered_frames.json']}
    (out/'asset_info.json').write_text(json.dumps(info,indent=2)+'\n')
    (result/'prepare_validation.json').write_text(json.dumps(info,indent=2)+'\n')
    print('CALIBRATION_STATION_READY',json.dumps({'park_error_m':error,'static_neighbors':len(static),'board_origin_world_m':list(center)}),flush=True)


def apply_trajectory(C):
    import csv
    out=ROOT/C['asset_dir'];result=ROOT/C['output_dir']
    bpy.ops.wm.open_mainfile(filepath=str(out/'station.blend'));s=bpy.context.scene;robot=s.objects['R01_M1013']
    rows=list(csv.DictReader((result/'trajectory.csv').open()));robot.animation_data_clear();actual=[]
    for row in rows:
        frame=int(row['frame']);s.frame_set(frame)
        q=np.array([float(row[f'q{i}_rad']) for i in range(1,7)]);set_joints(robot,q)
        for i in range(1,7):robot.keyframe_insert(data_path=f'["J{i}_deg"]',frame=frame)
        actual.append(list(s.objects['R01_NCELL_needle_tip_actual'].matrix_world.translation))
    for layer in robot.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    for key in curve.keyframe_points:key.interpolation='LINEAR'
    expected=np.array([[float(r[k]) for k in ('target_x_m','target_y_m','target_z_m')] for r in rows]);actual=np.array(actual)
    error=np.linalg.norm(actual-expected,axis=1);assert error.max()<.0001,error.max()
    frames=json.loads((out/'registered_frames.json').read_text());world_board=np.array(frames['T_world_board_registered'])
    plan=json.loads((result/'trajectory_plan.json').read_text());visits=[]
    for visit in plan['visits']:
        board_point=(np.linalg.inv(world_board)@np.r_[actual[visit['frame']-1],1])[:3]
        xy=C['verification_centers_board_m'][str(visit['id'])]
        visits.append(dict(visit,actual_board_m=board_point.tolist(),independent_xy_error_m=float(np.linalg.norm(board_point[:2]-xy))))
    assert max(v['independent_xy_error_m'] for v in visits)<=C['quality']['verification_max_m']
    for o in s.objects:
        if o.name.startswith(('R02_','R03_')):assert not o.animation_data,o.name
    s.frame_end=len(rows);s.frame_start=1;s.render.fps=C['fps'];s.frame_set(1);s.camera=s.objects['Booth_Front']
    export_scene_usd(result/'air_draw.usdc',cutout_objects=['Donghaengi','Maeryeogi'],export_animation=True,xform_op_mode='MAT')
    from pxr import Usd,UsdGeom
    stage=Usd.Stage.Open(str(result/'air_draw.usdc'))
    usd_tip=next(p for p in stage.Traverse() if p.GetName()=='R01_NCELL_needle_tip_actual')
    exported=np.array([UsdGeom.XformCache(i).GetLocalToWorldTransform(usd_tip).ExtractTranslation() for i in range(1,len(rows)+1)])
    usd_error=np.linalg.norm(exported-expected,axis=1);assert usd_error.max()<.0001,usd_error.max()
    np.savetxt(result/'actual_tcp.csv',np.c_[np.arange(1,len(actual)+1),actual,error],delimiter=',',header='frame,x_m,y_m,z_m,tracking_error_m',comments='')
    (result/'motion_validation.json').write_text(json.dumps({'passed':True,'frames':len(rows),'evaluated_tcp_max_tracking_error_m':float(error.max()),'usd_tcp_max_tracking_error_m':float(usd_error.max()),'independent_point_visits':visits,'other_robots_static':True,'scope':'evaluated Blender and USD robot chain; independent registered targets; kinematic only'},indent=2)+'\n')
    print('CALIBRATION_MOTION_READY',len(rows),float(error.max()),flush=True)


if __name__=='__main__':
    args=sys.argv[sys.argv.index('--')+1:]
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--trajectory',action='store_true');a=p.parse_args(args)
    (apply_trajectory if a.trajectory else prepare)(json.loads(Path(a.config).read_text()))
