#!/usr/bin/env python3
"""Run measured-path scenes, physical joint-state validation, or bundled ROS 2 CLI."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from runtime_paths import resolve_executable
from assets.storage import require_asset_storage
p=argparse.ArgumentParser(description=__doc__,add_help=not (len(sys.argv)>1 and sys.argv[1]=='ros2'))
p.add_argument('stage',choices=['build','stills','video','export','isaac','encode','compose','finish','joint-states','zed-capture','ros2'])
p.add_argument('--config',default=None)
p.add_argument('--blender')
p.add_argument('--isaac-python')
p.add_argument('--zed-python')
p.add_argument('--headless',action='store_true')
p.add_argument('--keep-open',action='store_true')
p.add_argument('--engine',choices=['blender','isaacsim','all'],default='all')
a,remaining=p.parse_known_args()
if remaining and a.stage!='ros2':p.error('unrecognized arguments: '+' '.join(remaining))
if a.stage in ('build','stills','video','export','finish'):
 a.blender=resolve_executable('blender',a.blender)
if a.stage in ('ros2','zed-capture','joint-states','isaac','finish'):
 a.isaac_python=resolve_executable('isaac_python',a.isaac_python)
if a.stage=='ros2':
 sys.path.insert(0,str(ROOT/'src'))
 from path_experiments.physics_joint_states import ros_cli
 sys.exit(ros_cli(a.isaac_python,remaining))
default_config=({'joint-states':'config/robots/m1013_joint_states.json','zed-capture':'config/cameras/zed_rotation_capture.json'}.get(a.stage,'config/path/ros_path_station.json'))
config=str(Path(a.config or ROOT/default_config).resolve());C=json.loads(Path(config).read_text());out=ROOT/C['output']
if a.stage in ('build','export','isaac','finish'):
 require_asset_storage(ROOT, out)
if a.stage=='finish':
 import fcntl
 from datetime import datetime
 from zoneinfo import ZoneInfo
 lock=(out/'finish.lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 check=subprocess.run(['nvidia-smi','--query-gpu=name','--format=csv,noheader'],capture_output=True,text=True)
 if check.returncode or 'RTX' not in check.stdout:
  raise SystemExit('GPU is unavailable. Restore the GPU/desktop session before resuming; saved outputs are intact.')
 stages=([('video','blender'),('compose','blender'),('isaac','isaacsim'),('compose','isaacsim')]
         if C.get('video_composite_files') else [(s,'all') for s in ['video','stills','encode','isaac','encode']])
 runlog=ROOT/C.get('log',str(out/'log'))/datetime.now(ZoneInfo('Asia/Seoul')).strftime('%y%m%d_%H%M%S_%f')
 runlog.mkdir(parents=True,exist_ok=False)
 (runlog/'config.json').write_text(json.dumps(C,indent=2)+'\n')
 for stage,engine in stages:
  log=runlog/(engine+'_'+stage+'.log')
  with log.open('w') as f:
   subprocess.run([sys.executable,__file__,stage,'--config',config,'--blender',a.blender,'--isaac-python',a.isaac_python,'--engine',engine]+(['--headless'] if a.headless else []),cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,check=True)
 subprocess.run([sys.executable,str(ROOT/'src/path_experiments/ros_path_station_report.py'),'--config',config],cwd=ROOT,check=True)
 sys.exit(0)
if a.stage=='zed-capture':
 ros=Path(a.isaac_python).resolve().parent/'exts/isaacsim.ros2.core/jazzy'
 for key,suffix in [('PYTHONPATH','rclpy'),('LD_LIBRARY_PATH','lib'),('AMENT_PREFIX_PATH','')]:
  os.environ[key]=str(ros/suffix)+os.pathsep+os.environ.get(key,'')
 os.environ['ROS_DISTRO']='jazzy';os.environ['RMW_IMPLEMENTATION']='rmw_fastrtps_cpp'
 cmd=[resolve_executable('zed_python',a.zed_python),str(ROOT/'src/path_experiments/zed_capture.py'),'--config',config]
elif a.stage=='joint-states':
 cmd=[a.isaac_python,str(ROOT/'src/path_experiments/physics_joint_states.py'),'--config',config]
 if a.headless:cmd.append('--headless')
 if a.keep_open:cmd.append('--keep-open')
elif a.stage in ['build','stills','video','export']:
 cmd=[a.blender,'-b','-noaudio','--python-exit-code','1','--python',str(ROOT/'src/path_experiments/ros_path_station_blender.py'),'--','--config',config,'--mode',a.stage]
elif a.stage=='isaac':
 cmd=[a.isaac_python,str(ROOT/'src/path_experiments/ros_path_station_isaac.py'),'--config',config,'--video']
 if a.headless:cmd.append('--headless')
 if a.keep_open:cmd.append('--keep-open')
else:
 import imageio_ffmpeg
 from PIL import Image
 ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
 expected=len(range(1,json.loads((out/'motion_validation.json').read_text())['frames']+1,C['video_stride']))
 encoded=[];incomplete=[]
 for engine in (['blender','isaacsim'] if a.engine=='all' else [a.engine]):
  if a.stage=='compose':
   folders=[out/engine/'frames'/view for view in ['overview','dalgona']]
   for folder in folders:
    for i in range(expected):
     with Image.open(folder/f'{i:05d}.png') as im:
      assert im.size==(C['video_width'],C['video_height']),(folder,i,im.size)
      im.verify()
   destination=ROOT/C['video_composite_files'][engine]
   destination.parent.mkdir(parents=True,exist_ok=True)
   pending=destination.with_name('.'+destination.stem+'.pending.mp4')
   command=[ffmpeg,'-y']
   for folder in folders:command+=['-framerate',str(C['fps']/C['video_stride']),'-i',str(folder/'%05d.png')]
   graph='[0:v][1:v]hstack=inputs=2[v]'
   if C.get('video_background_color') and engine=='blender':
    command+=['-f','lavfi','-i',f'color=c={C["video_background_color"]}:s={C["video_width"]*2}x{C["video_height"]}:r={C["fps"]/C["video_stride"]}']
    graph='[0:v][1:v]hstack=inputs=2[rgba];[2:v][rgba]overlay=shortest=1:format=auto[v]'
   command+=['-filter_complex',graph,'-map','[v]','-frames:v',str(expected),'-c:v','libx264','-pix_fmt','yuv420p','-crf','18','-movflags','+faststart',str(pending)]
   subprocess.run(command,check=True)
   pending.replace(destination);encoded.append(str(destination))
   continue
  for view in C.get('video_views',['overview','dalgona','zed_left','wrist']):
   folder=out/engine/'frames'/view
   missing=[i for i in range(expected) if not (folder/f'{i:05d}.png').exists()]
   if missing:
    incomplete.append({'engine':engine,'view':folder.name,'missing':len(missing)});continue
   for i in range(expected):
    with Image.open(folder/f'{i:05d}.png') as im:im.verify()
   encoded.append(str(out/engine/(folder.name+'_animation.mp4')))
   subprocess.run([ffmpeg,'-y','-framerate',str(C['fps']/C['video_stride']),'-i',str(folder/'%05d.png'),'-c:v','libx264','-pix_fmt','yuv420p','-crf','18','-movflags','+faststart',str(out/engine/(folder.name+'_animation.mp4'))],check=True)
 print(json.dumps({'encoded':encoded,'incomplete':incomplete},indent=2))
 sys.exit(0)
# Also reject already-open GUI instances: neither application may share the GPU.
conflicts=[]
for proc in Path('/proc').iterdir():
 if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
 try:
  argv=(proc/'cmdline').read_bytes().split(b'\0');executable=argv[0].decode()
 except (OSError,UnicodeError):continue
 if any(b'ros2cli' in arg for arg in argv):continue
 if Path(executable).name=='blender' or '/isaacsim/kit/' in executable:
  conflicts.append({'pid':int(proc.name),'executable':executable})
if conflicts:raise SystemExit('Close existing Blender/Isaac Sim processes before rendering: '+json.dumps(conflicts))
subprocess.run(cmd,cwd=ROOT,check=True)
