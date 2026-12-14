#!/usr/bin/env python3
"""Inspect asset connections without changing links, assets, or build settings."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from assets.storage import StorageConfigError, check_assets, init_local, load_manifest, read_json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=ROOT/'config/assets/storage.json')
    parser.add_argument('--local-config', type=Path, default=ROOT/'config/assets/paths.local.json')
    parser.add_argument('--root', type=Path, default=ROOT, help='Project root to inspect')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--init-local', action='store_true', help='Infer existing links and create local config only; never overwrite')
    mode.add_argument('--check', action='store_true', help='Read-only inspection, the default')
    parser.add_argument('--json', action='store_true', help='Machine-readable result')
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        if args.init_local:
            config = init_local(args.root, manifest, args.local_config)
            result = {'passed': True, 'created': str(args.local_config), 'config': config}
        else:
            result = check_assets(args.root, manifest, read_json(args.local_config))
    except (OSError, ValueError, RuntimeError) as exc:
        result = {'passed': False, 'error': str(exc), 'hint': 'Use --init-local for existing links, or copy paths.example.json and set your own absolute external asset root'}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif 'checks' in result:
        for check in result['checks']:
            print(f'{check["status"]}: {check["path"]} — {check["detail"]}')
        print('PASS' if result['passed'] else 'FAIL')
        print(result['scope'])
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
