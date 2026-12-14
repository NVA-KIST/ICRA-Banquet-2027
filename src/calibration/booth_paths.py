"""Image-derived paths for every v03 booth station; runs through run_calibration.py."""
import argparse,json,sys,subprocess,hashlib,copy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
def read(p):return json.loads(p.read_text())
def write(p,d):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,indent=2)+'\n')
def prepare(c):
 import bpy,numpy as np
 from mathutils import Vector,Matrix
 sys.path.insert(0,str(ROOT/'src/assets'))
 from calibration.station_blender import textured_tag,camera_intrinsics
 from export_scene_usd import export_scene_usd
 from build_d405 import collect
 out=ROOT/c['output_dir'];bpy.ops.wm.open_mainfile(filepath=str(ROOT/c['source_blend']));s=bpy.context.scene;s.frame_set(c['frame']);bpy.context.view_layer.update()
 # Freeze the inspection scene; camera placement is explicit setup, never an estimator input.
 mats={o:o.matrix_world.copy() for o in s.objects}
 for o,m in mats.items():o.animation_data_clear();o.matrix_world=m
 # Reuse the validated v05 parking pose for each identical v06 robot/tool.
 import re
 with bpy.data.libraries.load(str(ROOT/c['park_source']),link=False) as (_,dst):dst.scenes=['Calibration_Station_V05']
 parked=dst.scenes[0];bpy.context.window.scene=parked;parked.frame_set(1);bpy.context.view_layer.update()
 poses={re.sub(r'\.\d{3}$','',o.name)[4:]:o.matrix_world.copy() for o in parked.objects if o.name.startswith('R01_') and o.name[4:].startswith(('NCELL_','MF1013_','D405_','Doosan_Mark'))}
 bpy.context.window.scene=s
 for st in c['stations']:
  shift=Matrix.Translation((st['base_world_m'][0]+3.9,0,0))
  for suffix,matrix in poses.items():
   obj=s.objects.get(st['id']+'_'+suffix)
   if obj:obj.matrix_world=shift@matrix
 bpy.data.scenes.remove(parked);bpy.context.view_layer.update()
 col=collect('PATH_CALIBRATION_MARKERS',s);frames={};intr={}
 for st in c['stations']:
  sid=st['id'];cab=s.objects[sid+'_Cabinet_top'];bb=[cab.matrix_world@Vector(v) for v in cab.bound_box];center=Vector((cab.matrix_world.translation.x,cab.matrix_world.translation.y,max(v.z for v in bb)+.0004))
  for mid,xy in c['marker_centers_board_m'].items():textured_tag(sid+'_Path_Marker_'+mid,center+Vector((*xy,0)),c['marker_size_m'],out/'textures'/f'aruco_{mid}.png',col)
  cam=s.objects[sid+'_ZED_Left'];pos=cam.matrix_world.translation+Vector((0,0,c['global_camera_raise_m']));cam.matrix_world=Matrix.Translation(pos)@(center-pos).to_track_quat('-Z','Y').to_matrix().to_4x4()
  candy=s.objects[sid+'_Dalgona_'+st['sample']];bounds=[candy.matrix_world@Vector(v) for v in candy.bound_box]
  world_board=np.eye(4);world_board[:3,3]=center;world_base=np.eye(4);world_base[:3,3]=st['base_world_m']
  frames[sid]={'T_world_board':world_board.tolist(),'T_base_board':(np.linalg.inv(world_base)@world_board).tolist(),'surface_height_board_m':max(v.z for v in bounds)-center.z,'surface_source':'nominal model top plane; groove depth not estimated'}
  intr[sid]=camera_intrinsics(s,cam,c['resolution'])
 s.frame_start=s.frame_end=1;s.render.resolution_x,s.render.resolution_y=c['resolution'];s.render.resolution_percentage=100
 write(out/'registered_frames.json',frames);write(out/'intrinsics.json',intr)
 export_scene_usd(out/'capture.usdc',cutout_objects=['Donghaengi','Maeryeogi'],export_animation=False,xform_op_mode='MAT')
def capture(c):
 from isaacsim import SimulationApp
 app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':c['resolution'][0],'height':c['resolution'][1],'limit_cpu_threads':8})
 import numpy as np,omni.usd,carb
 import omni.replicator.core as rep
 from pxr import Usd,UsdLux,UsdGeom,Gf,Sdf
 from PIL import Image
 out=ROOT/c['output_dir'];ctx=omni.usd.get_context();ctx.open_stage(str(out/'capture.usdc'))
 for _ in range(60):app.update()
 s=ctx.get_stage();s.SetEditTarget(s.GetSessionLayer());light=UsdLux.DomeLight.Define(s,'/World/PathLight');light.CreateIntensityAttr(500)
 key=UsdLux.RectLight.Define(s,'/World/PathKey');key.CreateIntensityAttr(2200);key.CreateWidthAttr(7);key.CreateHeightAttr(3);UsdGeom.Xformable(key).AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(-1,-3,4.5),Gf.Vec3d(.2,0,.6),Gf.Vec3d(0,0,1)).GetInverse())
 carb.settings.get_settings().set('/rtx/post/tonemap/op',4);rep.orchestrator.set_capture_on_play(False)
 cams=[p for p in s.Traverse() if p.IsA(UsdGeom.Camera)];product=None
 for cam in cams:
  for name,value in [('exposure:fStop',5.),('exposure:responsivity',1.1026709),('exposure:time',.02)]:cam.CreateAttribute(name,Sdf.ValueTypeNames.Float).Set(value)
 for st in c['stations']:
  sid=st['id'];path=next(str(p.GetPath()) for p in cams if sid+'_ZED_Left' in str(p.GetPath()).split('/'))
  if product is None:
   product=rep.create.render_product(path,tuple(c['resolution']));rgb=rep.AnnotatorRegistry.get_annotator('rgb');rgb.attach([product])
  else:s.GetPrimAtPath(product.path).GetRelationship('camera').SetTargets([Sdf.Path(path)])
  for _ in range(35):app.update()
  rep.orchestrator.step(rt_subframes=24,delta_time=0.,pause_timeline=True);folder=out/sid;folder.mkdir(exist_ok=True);Image.fromarray(np.array(rgb.get_data())[:,:,:3]).save(folder/'capture.png');print('CAPTURED',sid,flush=True)
 rgb.detach([product]);product.destroy();app.close()
def extract(c):
 import cv2,numpy as np
 from calibration.workspace import fit,pixel_to_plane
 from calibration.markers import detect
 from calibration.validation import marker_center
 sys.path.insert(0,str(ROOT/'experiment/path/src'))
 from real_path import extract as extract_groove
 out=ROOT/c['output_dir'];frames=read(out/'registered_frames.json');intr=read(out/'intrinsics.json');results=[]
 for st in c['stations']:
  sid=st['id'];folder=out/sid;im=cv2.imread(str(folder/'capture.png'));cal=fit(im,c,intr[sid])
  cal['camera']=sid+'_ZED_Left';cal['source_image_sha256']=hashlib.sha256((folder/'capture.png').read_bytes()).hexdigest();write(folder/'calibration.json',cal)
  found=detect(im,c['dictionary']);holdout=[]
  for mid in c['quality']['required_marker_ids']:
   subset=copy.deepcopy(c);subset['quality']['required_marker_ids']=[i for i in c['quality']['required_marker_ids'] if i!=mid]
   estimated=fit(im,subset,intr[sid]);point=pixel_to_plane([marker_center(found[mid])],estimated,0)[0]
   holdout.append(float(np.linalg.norm(point[:2]-c['marker_centers_board_m'][str(mid)])))
  assert max(holdout)<.002,('Held-out marker error',sid,holdout)
  hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV);mask=cv2.inRange(hsv,np.array(c['extraction']['hsv_lower']),np.array(c['extraction']['hsv_upper']));contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE);contour=max(contours,key=cv2.contourArea);x,y,w,h=cv2.boundingRect(contour)
  cfg=dict(c['extraction']);cfg['search_roi_xyxy']=[max(0,x-10),max(0,y-10),min(im.shape[1],x+w+10),min(im.shape[0],y+h+10)];cfg.update(st.get('extraction',{}))
  pixels,detail=extract_groove(im,cfg);board=pixel_to_plane(pixels,cal,frames[sid]['surface_height_board_m']);t=np.array(frames[sid]['T_base_board']);base=(t@np.c_[board,np.ones(len(board))].T).T[:,:3]
  distances=np.r_[0,np.cumsum(np.linalg.norm(np.diff(base,axis=0),axis=1))];samples=np.linspace(0,distances[-1],int(np.ceil(distances[-1]/c['spacing_m']))+1);points=np.column_stack([np.interp(samples,distances,base[:,i]) for i in range(3)]);uv=np.column_stack([np.interp(samples,distances,pixels[:,i]) for i in range(2)])
  assert np.isfinite(points).all() and np.linalg.norm(points[-1]-points[0])<1e-8 and np.linalg.norm(np.diff(points,axis=0),axis=1).max()<=c['spacing_m']*1.001
  np.savetxt(folder/'path_robot_base_m.csv',np.c_[samples,points],delimiter=',',header='arc_length_m,x_m,y_m,z_m',comments='');np.save(folder/'path_pixels.npy',pixels)
  hover=points.copy();hover[:,2]+=c['hover_m'];np.savetxt(folder/'air_waypoints_robot_base_m.csv',hover,delimiter=',',header='x_m,y_m,z_m',comments='')
  overlay=im.copy();cv2.polylines(overlay,[np.rint(pixels).astype(np.int32)],True,(0,255,0),2)
  for u,v in uv[::max(1,len(uv)//50)]:cv2.circle(overlay,(round(u),round(v)),3,(0,0,255),-1)
  x0,y0,x1,y1=cfg['search_roi_xyxy'];cv2.imwrite(str(folder/'path_detail.jpg'),overlay[y0:y1,x0:x1]);cv2.imwrite(str(folder/'path.jpg'),overlay);cv2.imwrite(str(folder/'groove_mask.png'),detail['mask']*255)
  report={'station':sid,'shape':st['shape'],'extraction_settings':cfg,'retained_face_areas_px2':detail['retained_face_areas_px2'],'points':len(points),'length_m':float(distances[-1]),'reprojection_rmse_px':cal['reprojection_rmse_px'],'closed_error_m':float(np.linalg.norm(points[-1]-points[0])),'frame':'robot_base','surface_height_board_m':frames[sid]['surface_height_board_m'],'held_out_marker_max_error_m':max(holdout),'max_point_spacing_m':float(np.linalg.norm(np.diff(points,axis=0),axis=1).max()),'status':'image-derived path; marker hold-out and geometry checks passed','scope':'XYZ only; no needle orientation, IK, collision validation or contact motion'};write(folder/'path_info.json',report);results.append(report);print('PATH',report,flush=True)
 write(out/'paths.json',results)
 import matplotlib
 matplotlib.use('Agg')
 import matplotlib.pyplot as plt
 fig,axes=plt.subplots(1,len(results),figsize=(13,4))
 for ax,result in zip(axes,results):
  sid=result['station'];detail=cv2.imread(str(out/sid/'path_detail.jpg'));ax.imshow(cv2.cvtColor(detail,cv2.COLOR_BGR2RGB));ax.set_title(f"{sid} {result['shape']} | {result['points']} points");ax.axis('off')
 fig.tight_layout();fig.savefig(out/'paths.jpg',dpi=150);plt.close(fig)
def run(config,phase,blender=None,isaac_python=None):
 c=read(config);out=ROOT/c['output_dir'];out.mkdir(parents=True,exist_ok=True)
 if phase=='prepare':prepare(c)
 elif phase=='capture':capture(c)
 elif phase=='extract':extract(c)
 else:
  from runtime_paths import resolve_executable
  blender=resolve_executable('blender',blender);isaac_python=resolve_executable('isaac_python',isaac_python)
  from calibration.markers import artwork
  artwork(c,out/'textures')
  sys.path.insert(0,str(ROOT/'scripts/calibration'));from run_calibration import check_renderers
  check_renderers();subprocess.run([blender,'-b','--factory-startup','--threads','4','--python-exit-code','1','--python',__file__,'--','--config',str(config),'--phase','prepare'],check=True)
  check_renderers();subprocess.run([isaac_python,'--no-ros-env',__file__,'--config',str(config),'--phase','capture'],check=True,start_new_session=True);extract(c)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--config',required=True,type=Path);p.add_argument('--phase',default='all');p.add_argument('--blender');p.add_argument('--isaac-python');args=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None);run(args.config,args.phase,args.blender,args.isaac_python)
