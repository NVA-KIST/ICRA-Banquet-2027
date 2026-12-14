#!/usr/bin/env python3
"""Apply the project's saved table formatting defaults to an existing PPTX."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from presentation.format_defaults import apply_defaults

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pptx', type=Path)
    parser.add_argument('--config', type=Path, default=ROOT / 'config/presentation/format_defaults.json')
    args = parser.parse_args()
    print(json.dumps(apply_defaults(args.pptx, args.config)))
