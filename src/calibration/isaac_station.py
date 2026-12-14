"""Capture real RTX RGB frames from the calibration station; no analytic image synthesis."""
import argparse,json,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--trajectory',action='store_true');p.add_argument('--preview-only',action='store_true');p.add_argument('--ffmpeg');a,unknown=p.parse_known_args()
C=json.loads(Path(a.config).read_text());asset=ROOT/C['asset_dir'];out=ROOT/C['output_dir'];measure=out/'measurements';measure.mkdir(parents=True,exist_ok=True)
for proc in Path('/proc').iterdir():
    if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
    try:cmd=(proc/'cmdline').read_bytes();exe=cmd.split(b'\0')[0].decode()
    except (OSError,UnicodeError):continue
    if b'ros2cli.daemon' in cmd:continue
    if Path(exe).name=='blender' or '/isaacsim/kit/' in exe:raise RuntimeError('Close other render process '+proc.name)
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'width':C['resolution'][0],'height':C['resolution'][1],'renderer':'RayTracedLighting','anti_aliasing':3,'limit_cpu_threads':8})
import numpy as np
from PIL import Image
import carb,omni.usd,omni.timeline
import omni.replicator.core as rep
from pxr import Usd,UsdGeom,UsdLux,UsdUtils,Gf,Sdf
carb.settings.get_settings().set('/rtx/post/tonemap/op',4)
carb.settings.get_settings().set('/rtx/post/aa/op',3)
# Shared integration layer refers to the authored model; capture does not mutate source geometry.
source=(out/'air_draw.usdc') if a.trajectory else (asset/'station.usdc')
completion=out/('isaac_motion_validation.json' if a.trajectory else 'capture_manifest.json')
if not a.preview_only:completion.unlink(missing_ok=True)
stage_path=(out/'air_draw_isaac.usda') if a.trajectory else (asset/'station_isaac.usda')
if stage_path.exists():stage=Usd.Stage.Open(str(stage_path))
else:stage=Usd.Stage.CreateNew(str(stage_path))
stage.GetRootLayer().subLayerPaths=[source.name];stage.SetDefaultPrim(stage.GetPrimAtPath('/World'))
source_stage=Usd.Stage.Open(str(source))
stage.SetStartTimeCode(source_stage.GetStartTimeCode());stage.SetEndTimeCode(source_stage.GetEndTimeCode())
stage.SetTimeCodesPerSecond(C['fps']);stage.SetFramesPerSecond(C['fps'])
UsdGeom.SetStageUpAxis(stage,'Z');UsdGeom.SetStageMetersPerUnit(stage,1)
for entry in json.loads(source.with_suffix('.cameras.json').read_text()):
    if entry['projection']!='ORTHO':continue
    parent=next((p for p in stage.Traverse() if p.GetName()==entry['name']),None)
    if not parent:continue
    cam=UsdGeom.Camera.Define(stage,parent.GetPath().AppendChild('Camera'));cam.CreateProjectionAttr('orthographic')
    cam.CreateHorizontalApertureAttr(entry['ortho_scale']*10);cam.CreateVerticalApertureAttr(entry['ortho_scale']*10/entry['aspect']);cam.CreateClippingRangeAttr(Gf.Vec2f(*entry['clip']))
    for name,value in [('exposure:fStop',5.),('exposure:responsivity',1.1026709),('exposure:time',.02)]:cam.GetPrim().CreateAttribute(name,Sdf.ValueTypeNames.Float).Set(value)
light=UsdLux.DomeLight.Define(stage,'/World/Calibration_Ambient');light.CreateIntensityAttr(500);light.CreateColorAttr(Gf.Vec3f(.9,.93,1))
key=UsdLux.RectLight.Define(stage,'/World/Calibration_Key');key.CreateIntensityAttr(2200);key.CreateWidthAttr(7);key.CreateHeightAttr(3)
xf=UsdGeom.Xformable(key);xf.ClearXformOpOrder();xf.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(-1,-3,4.5),Gf.Vec3d(.2,0,.6),Gf.Vec3d(0,0,1)).GetInverse())
stage.GetRootLayer().customLayerData={'scope':C['scope'],'active_robot':'R01'};stage.GetRootLayer().Save()
ctx=omni.usd.get_context();assert ctx.open_stage(str(stage_path))
for _ in range(40):app.update()
deadline=time.monotonic()+120
while ctx.get_stage_loading_status()[2] and time.monotonic()<deadline:app.update()
assert ctx.get_stage_loading_status()[2]==0
stage=ctx.get_stage();missing=UsdUtils.ComputeAllDependencies(str(stage_path))[2];assert not missing,missing
cams=[q for q in stage.Traverse() if q.IsA(UsdGeom.Camera)]
def camera_path(name):
    found=[q for q in cams if name in str(q.GetPath()).split('/')]
    if len(found)!=1:raise ValueError((name,[str(q.GetPath()) for q in found]))
    return str(found[0].GetPath())
rep.orchestrator.set_capture_on_play(False)
if a.preview_only:
    stage.SetEditTarget(stage.GetSessionLayer())
    views=[('front',camera_path('Booth_Front'))]
    for sid,label in [('R02','estop'),('R03','fail')]:
        body=next(p for p in stage.Traverse() if p.GetName()==sid+'_Monitor_Body')
        center=UsdGeom.XformCache().GetLocalToWorldTransform(body).ExtractTranslation()
        cam=UsdGeom.Camera.Define(stage,'/World/Preview_'+sid)
        cam.CreateProjectionAttr('orthographic');cam.CreateHorizontalApertureAttr(8.6);cam.CreateVerticalApertureAttr(8.6*C['resolution'][1]/C['resolution'][0]);cam.CreateClippingRangeAttr(Gf.Vec2f(.001,10))
        for name,value in [('exposure:fStop',5.),('exposure:responsivity',1.1026709),('exposure:time',.02)]:cam.GetPrim().CreateAttribute(name,Sdf.ValueTypeNames.Float).Set(value)
        UsdGeom.Xformable(cam).AddTransformOp().Set(Gf.Matrix4d().SetLookAt(center+Gf.Vec3d(0,-.15,0),center,Gf.Vec3d(0,0,1)).GetInverse())
        views.append((label,str(cam.GetPath())))
    product=rep.create.render_product(views[0][1],tuple(C['resolution']));rgb=rep.AnnotatorRegistry.get_annotator('rgb');rgb.attach([product])
    for name,path in views:
        stage.GetPrimAtPath(product.path).GetRelationship('camera').SetTargets([Sdf.Path(path)])
        for _ in range(40):app.update()
        rep.orchestrator.step(rt_subframes=16,delta_time=0.,pause_timeline=True)
        Image.fromarray(np.array(rgb.get_data())[:,:,:3].copy()).save(out/(name+'.jpg'))
        print('PREVIEW_SAVED',name,flush=True)
    rgb.detach([product]);product.destroy();app.close();sys.exit(0)
if a.trajectory:
    import csv,subprocess,shutil
    from PIL import ImageDraw,ImageFont
    rows=list(csv.DictReader((out/'trajectory.csv').open()))
    plan=json.loads((out/'trajectory_plan.json').read_text())
    stage.SetStartTimeCode(1);stage.SetEndTimeCode(len(rows));stage.SetTimeCodesPerSecond(C['fps'])
    timeline=omni.timeline.get_timeline_interface();timeline.set_start_time(1/C['fps']);timeline.set_end_time(len(rows)/C['fps'])
    name=C.get('activity_camera','R01_Work_Close');path=camera_path(name)
    resolution=C.get('video_resolution',[1280,720]);stride=C.get('video_stride',4)
    product=rep.create.render_product(path,tuple(resolution));rgb=rep.AnnotatorRegistry.get_annotator('rgb');rgb.attach([product])
    for _ in range(60):app.update()
    ffmpeg=a.ffmpeg or shutil.which('ffmpeg')
    if not ffmpeg:raise RuntimeError('ffmpeg is required for activity video')
    encoder=subprocess.Popen([ffmpeg,'-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{resolution[0]}x{resolution[1]}','-r',str(C['fps']/stride),'-i','pipe:0','-an','-c:v','libx264','-threads','2','-preset','fast','-crf','20','-pix_fmt','yuv420p','-movflags','+faststart',str(out/'air_draw.mp4')],stdin=subprocess.PIPE)
    tip=next(p for p in stage.Traverse() if p.GetName()=='R01_NCELL_needle_tip_actual')
    frame_ids=list(range(1,len(rows)+1,stride))
    if frame_ids[-1]!=len(rows):frame_ids.append(len(rows))
    checks=[];trace=[]
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',20)
    try:
        for index,frame in enumerate(frame_ids):
            timeline.set_current_time(frame/C['fps'])
            for _ in range(3):app.update()
            rep.orchestrator.step(rt_subframes=2,delta_time=0.,pause_timeline=True)
            pixels=np.array(rgb.get_data())[:,:,:3].copy();im=Image.fromarray(pixels);draw=ImageDraw.Draw(im)
            cache=UsdGeom.XformCache(frame);pos=np.array(cache.GetLocalToWorldTransform(tip).ExtractTranslation())
            row=rows[frame-1];target=np.array([float(row[k]) for k in ['target_x_m','target_y_m','target_z_m']]);error=float(np.linalg.norm(pos-target))
            checks.append({'frame':frame,'actual_tcp_world_m':pos.tolist(),'target_world_m':target.tolist(),'error_m':error});assert error<.0001,error
            camera=UsdGeom.Camera(stage.GetPrimAtPath(path));world_cv=np.array(cache.GetLocalToWorldTransform(camera.GetPrim())).T@np.diag([1,-1,-1,1])
            cv_world=np.linalg.inv(world_cv);f=float(camera.GetFocalLengthAttr().Get());fx=f/float(camera.GetHorizontalApertureAttr().Get())*resolution[0];fy=f/float(camera.GetVerticalApertureAttr().Get())*resolution[1]
            def project(p):
                pc=cv_world@np.r_[p,1]
                return (fx*pc[0]/pc[2]+resolution[0]/2,fy*pc[1]/pc[2]+resolution[1]/2) if pc[2]>0 else None
            triangle=plan['triangle_vertices_world_m']
            intended=[project(p) for p in triangle]
            if intended and all(p is not None for p in intended):draw.line(intended,fill=(0,220,230),width=2)
            if row['phase'].startswith('triangle'):trace.append(project(pos))
            if len(trace)>1 and all(p is not None for p in trace):draw.line(trace,fill=(255,100,190),width=3)
            uv=project(pos)
            if uv:draw.ellipse((uv[0]-5,uv[1]-5,uv[0]+5,uv[1]+5),fill=(255,230,40))
            draw.rectangle((12,12,740,105),fill=(15,18,23));draw.text((25,20),f'R01 / {row["phase"]} / frame {frame}',font=font,fill='white')
            draw.text((25,48),f'FK/IK kinematic validation | tracking error {error*1000:.3f} mm',font=font,fill='white')
            draw.text((25,76),'Cyan: target triangle | Pink: evaluated TCP | TCP: nominal v06',font=font,fill='white')
            encoder.stdin.write(np.asarray(im).tobytes())
            if index==0 or row['phase'].startswith('triangle'):im.save(out/('park.jpg' if index==0 else 'air_draw.jpg'))
            if index%24==0:print('AIR_DRAW_FRAME',frame,len(rows),flush=True)
    finally:
        encoder.stdin.close();code=encoder.wait()
    assert code==0
    neighbors=[p for p in stage.Traverse() if p.GetName().startswith(('R02_','R03_'))]
    assert all(np.allclose(np.array(UsdGeom.XformCache(1).GetLocalToWorldTransform(p)),np.array(UsdGeom.XformCache(len(rows)).GetLocalToWorldTransform(p))) for p in neighbors if p.IsA(UsdGeom.Xformable))
    (out/'isaac_motion_validation.json').write_text(json.dumps({'passed':True,'sampled_frames':checks,'max_tracking_error_m':max(c['error_m'] for c in checks),'other_robots_static':True,'unresolved_assets':missing,'video':'air_draw.mp4','scope':'rendered authored FK/IK motion; no PhysX servo or contact force'},indent=2)+'\n')
    stage.GetRootLayer().Save();rgb.detach([product]);product.destroy();app.close();sys.exit(0)

product=rep.create.render_product(camera_path(C['global_camera']),tuple(C['resolution']))
rgb=rep.AnnotatorRegistry.get_annotator('rgb');rgb.attach([product])
for _ in range(80):app.update()
records=[]
for name,cam in [('global',C['global_camera']),('wrist',C['wrist_camera']),('front','Booth_Front'),('detail','R01_Work_Close')]:
    stage.GetPrimAtPath(product.path).GetRelationship('camera').SetTargets([Sdf.Path(camera_path(cam))])
    for _ in range(20):app.update()
    rep.orchestrator.step(rt_subframes=16,delta_time=0.,pause_timeline=True)
    pixels=np.array(rgb.get_data())[:,:,:3].copy();assert pixels.shape[:2]==tuple(C['resolution'][::-1])
    path=measure/(name+'.png') if name in ('global','wrist') else out/(name+'.jpg')
    if name=='front':assert pixels.mean()<245,'Front preview exposure is saturated'
    Image.fromarray(pixels).save(path)
    records.append({'name':name,'camera':cam,'path':str(path.relative_to(ROOT)),'timestamp_unix_s':time.time()})
    print('CALIBRATION_CAPTURE',name,flush=True)
# Perturb the actual rendering camera in the session layer only, then restore it.
# The estimator sees only the resulting RGB; the perturbation is not an estimator input.
stage.GetPrimAtPath(product.path).GetRelationship('camera').SetTargets([Sdf.Path(camera_path(C['global_camera']))])
stage.SetEditTarget(stage.GetSessionLayer())
fault=UsdGeom.Xformable(stage.GetPrimAtPath(camera_path(C['global_camera']))).AddTransformOp(opSuffix='calibrationTest')
delta=Gf.Matrix4d().SetRotate(Gf.Rotation(Gf.Vec3d(0,1,0),C['camera_shift_test']['rotation_deg']))
delta.SetTranslateOnly(Gf.Vec3d(*C['camera_shift_test']['translation_camera_m']));fault.Set(delta)
for _ in range(20):app.update()
rep.orchestrator.step(rt_subframes=16,delta_time=0.,pause_timeline=True)
path=measure/'global_shifted.png';Image.fromarray(np.array(rgb.get_data())[:,:,:3].copy()).save(path)
records.append({'name':'global_shifted','camera':C['global_camera'],'path':str(path.relative_to(ROOT)),'timestamp_unix_s':time.time()})
fault.Set(Gf.Matrix4d(1));stage.SetEditTarget(stage.GetRootLayer())
(out/'capture_manifest.json').write_text(json.dumps({'frames':records,'unresolved_assets':missing,'renderer':'Isaac Sim RTX RGB','scope':C['scope']},indent=2)+'\n')
rgb.detach([product]);product.destroy();app.close()
