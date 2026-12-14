#!/usr/bin/env python3
"""Refresh existing presentation media and its standalone video directory."""
import argparse
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from presentation.media import sync_media, sync_gifs

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    action = sync_gifs if config.get('format') == 'gif' else sync_media
    print(json.dumps(action(ROOT, config), indent=2))
