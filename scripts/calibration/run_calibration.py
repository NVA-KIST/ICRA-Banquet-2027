#!/usr/bin/env python3
"""Repeatable calibration stages; implementation lives in src/calibration."""
import argparse,json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from runtime_paths import resolve_executable
from assets.storage import require_asset_storage


def check_renderers():
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid():continue
        try:cmd=(p/'cmdline').read_bytes();exe=cmd.split(b'\0')[0].decode()
        except (OSError,UnicodeError):continue
        if b'ros2cli.daemon' in cmd:continue
        if Path(exe).name=='blender' or '/isaacsim/kit/' in exe:raise RuntimeError('Close existing Blender/Isaac process '+p.name)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['prepare','capture','calibrate','verify','air-draw','preview','paths','booth-motion','repair-attachments','cycle','all'])
    p.add_argument('--config',default='config/calibration/robot_station_v05.json')
    p.add_argument('--blender')
    p.add_argument('--isaac-python')
    a=p.parse_args();config=(ROOT/a.config).resolve();C=json.loads(config.read_text())
    require_asset_storage(ROOT, C.get('asset_dir'))
    if a.stage in ('prepare','repair-attachments','air-draw','cycle','all'):
        a.blender=resolve_executable('blender',a.blender)
    if a.stage in ('capture','preview','air-draw','cycle','all'):
        a.isaac_python=resolve_executable('isaac_python',a.isaac_python)
    if a.stage=='repair-attachments':
        check_renderers()
        subprocess.run([a.blender,'-b','--threads','4','--python-exit-code','1','--python',str(ROOT/'src/calibration/booth_motion.py'),'--','--config',str(config),'--phase','repair-attachments'],cwd=ROOT,check=True)
        return
    if a.stage=='booth-motion':
        from calibration.booth_motion import run as run_motion
        run_motion(config,blender=a.blender);return
    if a.stage=='paths':
        from calibration.booth_paths import run as run_paths
        run_paths(config,'all',blender=a.blender,isaac_python=a.isaac_python);return
    stages=['prepare','capture','calibrate','verify','air-draw'] if a.stage=='all' else ['capture','calibrate','verify','air-draw'] if a.stage=='cycle' else [a.stage]
    for stage in stages:
        if stage=='prepare':
            from calibration.markers import artwork
            artwork(C,ROOT/C['asset_dir']/'textures');check_renderers()
            subprocess.run([a.blender,'-b','--factory-startup','--threads','4','--python-exit-code','1','--python',str(ROOT/'src/calibration/station_blender.py'),'--','--config',str(config)],cwd=ROOT,check=True)
        elif stage in ('capture','preview'):
            check_renderers()
            extra=['--preview-only'] if stage=='preview' else []
            subprocess.run([a.isaac_python,'--no-ros-env',str(ROOT/'src/calibration/isaac_station.py'),'--config',str(config),*extra],cwd=ROOT,check=True,start_new_session=True)
            manifest=ROOT/C['output_dir']/'capture_manifest.json'
            if stage=='capture' and not manifest.exists():raise RuntimeError('Isaac capture did not finish; inspect its log')
        else:
            from calibration.pipeline import run
            run(stage,C,ROOT,config,a)


if __name__=='__main__':main()
