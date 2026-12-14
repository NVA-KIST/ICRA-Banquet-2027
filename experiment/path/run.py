#!/usr/bin/env python3
"""Run geometry -> Blender stereo/GT -> reconstruction/evaluation, using one config."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=ROOT/'banquet_umbrella_synthetic_path_261129/config/umbrella_1.json')
    parser.add_argument('--blender',default='blender')
    parser.add_argument('--stage',choices=['all','geometry','render','evaluate','validate','real-path'],default='all')
    args=parser.parse_args();config=args.config.resolve()
    cfg=json.loads(config.read_text())
    exp=config.parent.parent
    log=exp/'log'/datetime.now(ZoneInfo('Asia/Seoul')).strftime('%y%m%d_%H%M%S_%f')
    log.mkdir(parents=True,exist_ok=False)
    (log/'config.json').write_text(json.dumps(cfg,indent=2)+'\n')
    record={'stage':args.stage,'config':str(config),'commands':[]}
    def run(name,command):
        if name=='render':
            active=[]
            for proc in Path('/proc').iterdir():
                if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
                try:exe=(proc/'cmdline').read_bytes().split(b'\0')[0].decode()
                except (OSError,UnicodeError):continue
                if Path(exe).name=='blender' or '/isaacsim/kit/' in exe:active.append(int(proc.name))
            if active:raise SystemExit(f'Close existing Blender/Isaac Sim processes before rendering: {active}')
        print(f'{name}: {log/(name+".log")}',flush=True)
        with (log/(name+'.log')).open('w') as stream:
            result=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT)
        record['commands'].append({'name':name,'argv':command,'returncode':result.returncode})
        (log/'run.json').write_text(json.dumps(record,indent=2)+'\n')
        result.check_returncode()
    if args.stage == 'real-path':
        run('real_path',[sys.executable,str(ROOT/'src/real_path.py'),str(config)])
        return
    commands={
        'geometry':[sys.executable,str(ROOT/'src/geometry.py'),str(config)],
        'render':[args.blender,'-b','-t','4','--python-exit-code','1','--python',str(ROOT/'src/render_stereo.py'),'--',str(config)],
        'evaluate':[sys.executable,str(ROOT/'src/evaluate.py'),str(config)]}
    for name,command in commands.items():
        if args.stage in ['all',name]:run(name,command)
    if args.stage in ['all','evaluate','validate']:
        run('validate',[sys.executable,str(ROOT/'src/validate.py'),str(config),'--read-only'])


if __name__=='__main__':main()
