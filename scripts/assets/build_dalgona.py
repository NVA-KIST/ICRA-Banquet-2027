#!/usr/bin/env python3
"""Build a dalgona model from front/back photos + measured dimensions.

Steps: mesh (Docker) -> packed .blend (host Blender) -> previews in outputs/ via scripts/assets/render_asset_previews.py.
Photos are always converted to PNG first (HEIC/JPEG -> <folder>/front.png, back.png; needs pillow-heif).
Code lives in src/dalgona_pipeline/. Does not infer thickness or groove depth.

  ~/zedenv/bin/python scripts/assets/build_dalgona.py --config config/dalgona/intact/umbrella/dalgona_umbrella_1_photos.yaml
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from runtime_paths import resolve_executable
from dalgona_pipeline.convert import convert_to_png  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--config')
    ap.add_argument('--trajectory-config', help='Extract a review-only image trajectory from a prepared reference')
    ap.add_argument('--image', default='3d-object-reconstruction:hyeonjin')
    ap.add_argument('--export-only', action='store_true')
    ap.add_argument('--no-blender', action='store_true')
    ap.add_argument('--blender')
    args = ap.parse_args()
    if args.trajectory_config:
        from dalgona_pipeline.photos import extract_trajectory
        extract_trajectory(args.trajectory_config)
        return
    if not args.config:
        ap.error('--config or --trajectory-config is required')
    root = Path(__file__).resolve().parents[2]
    config = Path(args.config).resolve()
    cfg = yaml.safe_load(config.read_text())
    if (config.parent / cfg.get('project_root', '..')).resolve() != root:
        raise ValueError('project_root must point to icra-demo')
    config_rel = config.relative_to(root)
    output = (root / cfg['output']).resolve()
    output_rel = output.relative_to(root)
    if output == root:
        raise ValueError('Refusing project root as output')
    workdir = Path('/workspace') / root.name  # container mount, named after the project folder
    def run_python(*argv):
        subprocess.run(['docker', 'run', '--rm', '--gpus', 'all',
                        '-e', 'NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics', '--user', f'{os.getuid()}:{os.getgid()}', '-e', 'PYTHONDONTWRITEBYTECODE=1',
                        '-v', f'{root}:{workdir}', '-w', str(workdir),
                        '-e', f'PYTHONPATH={workdir / "src"}',
                        '--entrypoint', 'python', args.image, *map(str, argv)], check=True)
    for role in ['front', 'back']:
        png = convert_to_png(root / cfg['photos'][role], role)
        print(f'{role}: {png.relative_to(root)}')
    if args.export_only:
        if not (output / 'report.json').is_file():
            raise ValueError('No completed pipeline report at output')
    else:
        run_python('-c', 'from dalgona_pipeline.run import main; main()', '--config', config_rel)
    if not args.no_blender:
        blender = resolve_executable('blender',args.blender)
        with (output / 'blender_export.log').open('w') as log:
            subprocess.run([blender, '-b', '-t', '2', '--python-exit-code', '1',
                            '--python', str(root / 'src/dalgona_pipeline/blender_export.py'),
                            '--', '--input', str(output / 'model.glb'),
                            '--output', str(output / 'model.blend')],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        # Render results stay in outputs/; asset promotion must not copy previews.
        subprocess.run([sys.executable, str(root / 'scripts/assets/render_asset_previews.py'),
                        '--asset', str(output_rel / 'model.blend'), '--blender', blender], cwd=root, check=True)
    print(f'Output: {output_rel}')


if __name__ == '__main__':
    main()
