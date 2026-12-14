#!/usr/bin/env python3
"""Run a versioned asset implementation in an isolated Blender process.

Example: python3 scripts/assets/build_asset.py --asset needle_tool_v01
Implementations in src/assets/build_<asset>.py own overwrite protection.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"src"))
from runtime_paths import resolve_executable
from assets.storage import require_asset_storage

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--asset')
    mode.add_argument('--export-scenes', type=Path, help='Export standalone .blend files using a scene profile JSON')
    parser.add_argument('--blender')
    parser.add_argument('--config', type=Path, help='Override config for a configurable asset builder')
    parser.add_argument('--update-scope', choices=['monitor_expressions', 'monitor_working', 'buttons'], help='Apply a selective update in an existing configurable asset')
    args = parser.parse_args()
    extra = []
    if args.export_scenes:
        profile = args.export_scenes.resolve()
        if not profile.is_file():
            parser.error(f'Profile not found: {profile}')
        source = ROOT / 'src/assets/export_blender_scenes.py'
        extra = ['--', '--config', str(profile)]
    else:
        if not re.fullmatch(r'[a-z0-9_]+', args.asset):
            parser.error('Use an asset name containing lowercase letters, digits and underscores.')
        source = ROOT / 'src/assets' / f'build_{args.asset}.py'
        if args.config:
            if not args.config.is_file():parser.error(f'Config not found: {args.config}')
            extra = ['--', '--config', str(args.config.resolve())]
    if not source.is_file():
        parser.error(f'Implementation not found: {source}')
    if args.update_scope:
        if not args.config or args.export_scenes:parser.error('--update-scope requires --asset and --config')
        extra += ['--update-scope',args.update_scope]
    try:
        require_asset_storage(ROOT)
        executable = resolve_executable('blender',args.blender)
    except ValueError as exc:
        parser.error(str(exc))
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        try:cmd=(proc/'cmdline').read_bytes();exe=cmd.split(b'\0')[0].decode()
        except (OSError,UnicodeError):continue
        # The ROS 2 CLI daemon runs on Isaac's Python but never uses the GPU.
        if b'ros2cli.daemon' in cmd:continue
        if Path(exe).name=='blender' or '/isaacsim/kit/' in exe:
            parser.error(f'Close existing Blender/Isaac Sim process first: {proc.name}')
    subprocess.run([executable, '--background', '--factory-startup', '--threads', '2',
                    '--python-exit-code', '1', '--python', str(source), *extra], check=True, cwd=ROOT)

if __name__ == '__main__':
    main()
