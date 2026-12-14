"""Apply image-derived paths to all three existing v03 robots, in place."""
import argparse,csv,json,sys,subprocess,hashlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from calibration.kinematics import fk,solve
from calibration.booth_paths import read,write

def plan(c):
 out=ROOT/c['output_dir'];m=c['motion'];kin=read(ROOT/m['kinematics']);origins=np.array(kin['origins']);tool=np.array(kin['T_flange_tcp_nominal']);seed=np.array(kin['q_park_rad']);plans={}
 for st in c['stations']:
  sid=st['id'];base=np.eye(4);base[:3,3]=st['base_world_m'];pose=fk(seed,origins,base,tool)[0];surface=np.loadtxt(out/sid/'path_robot_base_m.csv',delimiter=',',skiprows=1)[:,1:];air=surface.copy();air[:,2]+=c['hover_m'];np.savetxt(out/sid/'air_waypoints_robot_base_m.csv',air,delimiter=',',header='x_m,y_m,z_m',comments='');path=air+base[:3,3]
  start=pose[:3,3].copy();start[2]=surface[0,2]+base[2,3]+m.get('park_height_above_surface_m',c['hover_m']);approach=path[0].copy();approach[2]+=m['approach_extra_m'];targets=[start];labels=['PARK']
  way=[('APPROACH',approach),('LOWER',path[0])]+[('DRAW',v) for v in path[1:]]+[('RETRACT',approach),('RETURN',start)]
  for phase,target in way:
   last=targets[-1];n=max(1,int(np.ceil(np.linalg.norm(target-last)/m['speed_m_s']*m['fps'])))
   targets.extend(last+(target-last)*u for u in np.linspace(0,1,n+1)[1:]);labels.extend([phase]*n)
   if phase in ('APPROACH','LOWER','RETRACT','RETURN'):
    targets.extend([target.copy()]*(m['fps']//2));labels.extend([phase+'_HOLD']*(m['fps']//2))
  q=seed.copy();qs=[];errs=[]
  for target in targets:
   q=solve(target,q,origins,base,tool,pose[:3,:3]);qs.append(q.copy());errs.append(np.linalg.norm(fk(q,origins,base,tool)[0][:3,3]-target))
  step=float(np.abs(np.diff(qs,axis=0)).max());assert step<m['max_joint_step_rad'],(sid,step)
  plans[sid]={'targets':np.array(targets),'q':np.array(qs),'phases':labels,'max_ik_error_m':float(max(errs)),'max_joint_step_rad':step}
 n=max(len(p['q']) for p in plans.values());summary={'frames':n,'fps':m['fps'],'stations':{},'scope':f"{c['hover_m']*1000:g} mm air drawing; authored FK/IK motion, no physical servo/contact/force control"}
 for sid,p in plans.items():
  original=len(p['q']);pad=n-original
  p['q']=np.r_[p['q'],np.repeat(p['q'][-1][None],pad,axis=0)];p['targets']=np.r_[p['targets'],np.repeat(p['targets'][-1][None],pad,axis=0)];p['phases']+=['PARK']*pad
  with (out/sid/'trajectory.csv').open('w',newline='') as f:
   w=csv.writer(f);w.writerow(['frame','phase','target_x_m','target_y_m','target_z_m']+[f'q{i}_rad' for i in range(1,7)])
   for i,(phase,target,q) in enumerate(zip(p['phases'],p['targets'],p['q']),1):w.writerow([i,phase,*target,*q])
  summary['stations'][sid]={'active_frames':original,'max_ik_error_m':p['max_ik_error_m'],'max_joint_step_rad':p['max_joint_step_rad']}
 write(out/'motion_plan.json',summary);print('PLANNED',summary,flush=True)

def repair_tool_attachments(scene, c):
 """Bake rigid tool parts using exact asset identities, including decimal suffixes."""
 import bpy
 from mathutils import Matrix
 cfg=c['rigid_tool_attachments']
 assert hashlib.sha256((ROOT/cfg['source']).read_bytes()).hexdigest()==cfg['source_sha256'], 'Tool geometry changed; refresh attachment frames'
 frames=range(scene.frame_start,scene.frame_end+1)
 targets=[]
 for station in c['stations']:
  sid=station['id'];root=scene.objects[sid+'_'+cfg['root']]
  for suffix,local in cfg['local_matrices'].items():
   obj=scene.objects[sid+'_'+suffix];obj.animation_data_clear();obj.rotation_mode='QUATERNION'
   targets.append((obj,root,Matrix(local)))
 for frame in frames:
  scene.frame_set(frame);bpy.context.view_layer.update()
  for obj,root,local in targets:
   obj.matrix_world=root.matrix_world@local
   for channel in ('location','rotation_quaternion','scale'):obj.keyframe_insert(channel,frame=frame)
 errors=[]
 for frame in frames:
  scene.frame_set(frame);bpy.context.view_layer.update()
  for obj,root,local in targets:
   actual=root.matrix_world.inverted()@obj.matrix_world
   errors.append(max(abs(actual[i][j]-local[i][j]) for i in range(4) for j in range(4)))
 assert max(errors)<1e-5, max(errors)
 write(ROOT/c['output_dir']/'tool_attachment_validation.json',{'parts':[o.name for o,_,_ in targets],'frames':len(frames),'max_local_matrix_error':max(errors),'source':cfg['source'],'scope':'Rigid attachment validation; no physics or collision guarantee'})
 scene.frame_set(1)

def repair_existing(c):
 import bpy
 sys.path.insert(0,str(ROOT/'src/assets'))
 from build_d405 import save
 from export_scene_usd import export_scene_usd
 booth=ROOT/c['source_blend'];bpy.ops.wm.open_mainfile(filepath=str(booth));scene=bpy.context.scene
 repair_tool_attachments(scene,c)
 save(booth)
 # Patch only the repaired transforms: preserve custom USD visibility/material edits.
 from pxr import Usd,UsdGeom,Gf,Tf
 stage=Usd.Stage.Open(str(booth.with_suffix('.usdc')))
 def visibility_state():
  result={}
  for prim in stage.Traverse():
   attr=prim.GetAttribute('visibility')
   if attr and attr.HasAuthoredValueOpinion():result[str(attr.GetPath())]=(attr.Get(),[(t,attr.Get(t)) for t in attr.GetTimeSamples()])
  return result
 preserved_visibility=visibility_state()
 ops=[]
 for station in c['stations']:
  for suffix in c['rigid_tool_attachments']['local_matrices']:
   name=station['id']+'_'+suffix
   matches=[p for p in stage.Traverse() if p.GetAttribute('userProperties:blender:object_name').Get()==name]
   assert len(matches)==1,(name,len(matches))
   prim=matches[0]
   xf=UsdGeom.Xformable(prim);xf.ClearXformOpOrder()
   attr=prim.GetAttribute('xformOp:transform')
   if attr:attr.Clear()
   op=xf.AddTransformOp()
   ops.append((scene.objects[name],op))
 assert len({str(op.GetAttr().GetPath()) for _,op in ops})==len(ops), 'Duplicate USD attachment identity'
 for frame in range(scene.frame_start,scene.frame_end+1):
  scene.frame_set(frame);bpy.context.view_layer.update()
  for obj,op in ops:op.Set(Gf.Matrix4d([list(row) for row in obj.matrix_world.transposed()]),frame)
 assert visibility_state()==preserved_visibility, 'Unrelated visibility was modified'
 stage.GetRootLayer().Save()
 print('TOOL_ATTACHMENTS_REPAIRED',flush=True)

def patch_motion_usd(scene, path, hardware):
 """Update only robot transforms, preserving scene materials and visibility."""
 import bpy
 from pxr import Usd, UsdGeom, Gf
 stage=Usd.Stage.Open(str(path))
 visibility={str(p.GetPath()): (p.GetAttribute('visibility').Get(),[(t,p.GetAttribute('visibility').Get(t)) for t in p.GetAttribute('visibility').GetTimeSamples()]) for p in stage.Traverse() if p.GetAttribute('visibility') and p.GetAttribute('visibility').HasAuthoredValueOpinion()}
 by_name={}
 for prim in stage.Traverse():
  attr=prim.GetAttribute('userProperties:blender:object_name')
  name=attr.Get() if attr else None
  if name and hardware(name):
   assert name not in by_name, name
   by_name[name]=prim
 targets=[]
 for obj in scene.objects:
  if not hardware(obj.name):continue
  assert obj.name in by_name, obj.name
  prim=by_name[obj.name];xf=UsdGeom.Xformable(prim);xf.ClearXformOpOrder()
  attr=prim.GetAttribute('xformOp:transform')
  if attr:attr.Clear()
  targets.append((obj,prim,xf.AddTransformOp()))
 targets.sort(key=lambda item:str(item[1].GetPath()).count('/'))
 for frame in range(scene.frame_start,scene.frame_end+1):
  scene.frame_set(frame);bpy.context.view_layer.update()
  for obj,prim,op in targets:
   world=Gf.Matrix4d([list(row) for row in obj.matrix_world.transposed()])
   parent=UsdGeom.XformCache(frame).GetLocalToWorldTransform(prim.GetParent())
   op.Set(world*parent.GetInverse(),frame)
 stage.SetEndTimeCode(scene.frame_end)
 for path,(default,samples) in visibility.items():
  attr=stage.GetPrimAtPath(path).GetAttribute('visibility')
  assert (attr.Get(),[(t,attr.Get(t)) for t in attr.GetTimeSamples()])==(default,samples),path
 stage.GetRootLayer().Save()
 print('USD_MOTION_PATCHED',len(targets),flush=True)

def surface_paths(scene,c,usd_path=None):
 """Display extracted XY paths on the nominal candy surface, independently of TCP height."""
 import bpy
 from pxr import Usd,UsdGeom,Gf
 cfg=c['path_display'];stage=Usd.Stage.Open(str(usd_path)) if usd_path else None
 for st in c['stations']:
  name=st['id']+'_Surface_Path'
  if not stage:
   old=bpy.data.objects.get(name)
   if old:bpy.data.objects.remove(old,do_unlink=True)
   xyz=np.loadtxt(ROOT/c['output_dir']/st['id']/'path_robot_base_m.csv',delimiter=',',skiprows=1)[:,1:]+np.array(st['base_world_m'])
   xyz[:,2]+=cfg['surface_offset_m']
   data=bpy.data.curves.new(name,'CURVE');data.dimensions='3D';data.bevel_depth=cfg['radius_m'];data.bevel_resolution=2
   spline=data.splines.new('POLY');spline.points.add(len(xyz)-1)
   for point,v in zip(spline.points,xyz):point.co=(*v,1)
   obj=bpy.data.objects.new(name,data);scene.collection.objects.link(obj)
   mat=bpy.data.materials.get('Surface_Path_Cyan') or bpy.data.materials.new('Surface_Path_Cyan');mat.diffuse_color=(*cfg['color'],1);data.materials.append(mat)
  else:
   obj=scene.objects[name];evaluated=obj.evaluated_get(bpy.context.evaluated_depsgraph_get());mesh=evaluated.to_mesh()
   path='/World/'+name
   if stage.GetPrimAtPath(path):stage.RemovePrim(path)
   usd=UsdGeom.Mesh.Define(stage,path);usd.CreatePointsAttr([Gf.Vec3f(*v.co) for v in mesh.vertices]);usd.CreateFaceVertexCountsAttr([len(p.vertices) for p in mesh.polygons]);usd.CreateFaceVertexIndicesAttr([i for p in mesh.polygons for i in p.vertices]);usd.CreateSubdivisionSchemeAttr('none');usd.CreateDisplayColorAttr([Gf.Vec3f(*cfg['color'])]);evaluated.to_mesh_clear()
 if stage:stage.GetRootLayer().Save()

def apply(c):
 import bpy,re,math
 from mathutils import Matrix
 sys.path.insert(0,str(ROOT/'src/assets'))
 from build_d405 import save
 from export_scene_usd import export_scene_usd
 out=ROOT/c['output_dir'];m=c['motion'];summary=read(out/'motion_plan.json');booth=ROOT/c['source_blend'];bpy.ops.wm.open_mainfile(filepath=str(booth));scene=bpy.context.scene;scene.frame_set(1)
 hardware=lambda n:any(n.startswith(st['id']+'_') and n[4:].startswith(('NCELL_','MF1013_','D405_','Doosan_Mark')) for st in c['stations'])
 def signature(o):
  d={'basis':list(map(list,o.matrix_basis)),'parent':o.parent.name if o.parent else None}
  if o.type=='MESH':d['vertices']=[list(v.co) for v in o.data.vertices]
  if o.type=='CURVE':d['points']=[[list(v.co) for v in s.points] for s in o.data.splines]
  if o.type=='FONT':d['text']=o.data.body
  return hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
 preserved={o.name:signature(o) for o in scene.objects if not hardware(o.name)}
 with bpy.data.libraries.load(str(ROOT/c['park_source']),link=False) as (_,dst):dst.scenes=['Calibration_Station_V05']
 src=dst.scenes[0];bpy.context.window.scene=src;src.frame_set(1);bpy.context.view_layer.update();robot=next(o for o in src.objects if re.fullmatch(r'R01_M1013(?:\.\d+)?',o.name));robot.animation_data_clear()
 source={re.sub(r'\.\d{3}$','',o.name)[4:]:o for o in src.objects if o.name.startswith('R01_') and o.name[4:].startswith(('NCELL_','MF1013_','D405_','Doosan_Mark'))}
 report={}
 for st in c['stations']:
  sid=st['id'];rows=list(csv.DictReader((out/sid/'trajectory.csv').open()));shift=Matrix.Translation((st['base_world_m'][0]+3.9,0,0));mapping={suffix:scene.objects[sid+'_'+suffix] for suffix in source if sid+'_'+suffix in scene.objects};errors=[]
  for obj in mapping.values():obj.animation_data_clear();obj.rotation_mode='QUATERNION'
  for row in rows:
   frame=int(row['frame'])
   for i in range(1,7):robot[f'J{i}_deg']=math.degrees(float(row[f'q{i}_rad']))
   robot.update_tag();bpy.context.view_layer.update()
   for suffix,obj in mapping.items():
    obj.matrix_world=shift@source[suffix].matrix_world
    for channel in ('location','rotation_quaternion','scale'):obj.keyframe_insert(channel,frame=frame)
   target=np.array([float(row[k]) for k in ('target_x_m','target_y_m','target_z_m')]);tip=np.array(mapping['NCELL_needle_tip_actual'].matrix_world.translation);errors.append(float(np.linalg.norm(tip-target)))
  assert max(errors)<.0001,(sid,max(errors));report[sid]={'max_tracking_error_m':max(errors),'animated_objects':len(mapping)}
 bpy.context.window.scene=scene;bpy.data.scenes.remove(src);scene.frame_end=summary['frames'];scene.frame_start=1;scene.render.fps=m['fps'];scene.frame_set(1);bpy.context.view_layer.update()
 assert all(signature(scene.objects[n])==v for n,v in preserved.items()),'Non-hardware geometry changed'
 for o in scene.objects:
  if hardware(o.name) and o.animation_data and o.animation_data.action:
   for layer in o.animation_data.action.layers:
    for strip in layer.strips:
     for bag in strip.channelbags:
      for curve in bag.fcurves:
       for key in curve.keyframe_points:key.interpolation='LINEAR'
 repair_tool_attachments(scene,c)
 surface_paths(scene,c)
 scene.camera=scene.objects['Booth_Front'];scene['path_motion_scope']=summary['scope'];save(booth)
 patch_motion_usd(scene,booth.with_suffix('.usdc'),hardware)
 surface_paths(scene,c,booth.with_suffix('.usdc'))
 from pxr import Usd,UsdGeom
 stage=Usd.Stage.Open(str(booth.with_suffix('.usdc')))
 for st in c['stations']:
  sid=st['id'];tip=next(p for p in stage.Traverse() if p.GetName()==sid+'_NCELL_needle_tip_actual');rows=list(csv.DictReader((out/sid/'trajectory.csv').open()));errors=[]
  for row in rows:
   pos=np.array(UsdGeom.XformCache(int(row['frame'])).GetLocalToWorldTransform(tip).ExtractTranslation());target=np.array([float(row[k]) for k in ('target_x_m','target_y_m','target_z_m')]);errors.append(float(np.linalg.norm(pos-target)))
  assert max(errors)<.0001,(sid,max(errors));report[sid]['usd_max_tracking_error_m']=max(errors)
 write(out/'motion_validation.json',{'passed':True,'frames':summary['frames'],'stations':report,'unchanged_nonhardware_objects':len(preserved),'scope':summary['scope']});print('BOOTH_MOTION_APPLIED',report,flush=True)

def run(config,phase='all',blender=None):
 c=read(config)
 if phase=='repair-attachments':return repair_existing(c)
 if phase=='apply':return apply(c)
 from runtime_paths import resolve_executable
 blender=resolve_executable('blender',blender)
 plan(c)
 sys.path.insert(0,str(ROOT/'scripts/calibration'));from run_calibration import check_renderers
 check_renderers();subprocess.run([blender,'-b','--factory-startup','--threads','4','--python-exit-code','1','--python',__file__,'--','--config',str(config),'--phase','apply'],check=True)
 summary=read(ROOT/c['output_dir']/'motion_plan.json');p=ROOT/c['motion']['booth_config'];b=read(p);b['frames']=summary['frames'];b['fps']=summary['fps'];b['scoring_cases'][-1]['last_frame']=summary['frames'];b['video']={'camera':'Booth_Front','resolution':[1600,1000],'filename':'three_paths.mp4','subframes':2,'stride':4};b['assumptions']=f"Image-derived three-robot air paths, {c['hover_m']*1000:g} mm above nominal candy plane; v06 nominal TCP; authored FK/IK animation, no physical servo/contact/force control. Monitor images are captured stills, not live feeds.";write(p,b)
 print('MOTION_READY',summary['frames'],flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--config',required=True,type=Path);p.add_argument('--phase',default='all');p.add_argument('--blender');a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None);run(a.config,a.phase,a.blender)
