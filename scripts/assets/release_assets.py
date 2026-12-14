#!/usr/bin/env python3
"""Create asset handoff archives or verify extracted assets, without installing them."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from assets.releases import create, read_json, verify


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    pack = sub.add_parser('create', help='Create a new release directory; never overwrite')
    pack.add_argument('--root', type=Path, default=ROOT)
    pack.add_argument('--config', type=Path, default=ROOT / 'config/assets/release.json')
    pack.add_argument('--output', type=Path, required=True)
    pack.add_argument('--group', action='append', help='Build only this category; repeat for several categories')
    check = sub.add_parser('verify', help='Check files against a release manifest; read-only')
    check.add_argument('--root', type=Path, default=ROOT, help='Directory containing assets/')
    check.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'create':
            result = create(args.root, read_json(args.config), args.output, groups=args.group)
        else:
            result = verify(args.root, read_json(args.manifest))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({'passed': False, 'error': str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get('passed', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
