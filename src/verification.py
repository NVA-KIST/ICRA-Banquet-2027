"""Sequential GPU smoke checks using the existing rendering entry points."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import shutil

from runtime_paths import resolve_executable


def require_gpu_idle():
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            command = (proc / 'cmdline').read_bytes().split(b'\0')
            executable = command[0].decode()
        except (OSError, UnicodeError):
            continue
        if (Path(executable).name == 'blender' or '/isaacsim/kit/' in executable
                or any(Path(arg.decode(errors='replace')).name == 'open_banquet_isaac.py'
                       for arg in command[1:])):
            raise RuntimeError(f'Close the existing Blender/Isaac process first: {proc.name}')


def execute(command, root, log, timeout=600):
    with log.open('w') as stream:
        process = subprocess.Popen(command, cwd=root, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=timeout)
        except BaseException:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise
    if code:
        raise RuntimeError(f'Command exited {code}; see {log}')


def check_captures(folder, names):
    from PIL import Image
    for name in names:
        path = folder / (name + '.jpg')
        with Image.open(path) as image:
            image.verify()


def run_gpu(root, config):
    root = Path(root).resolve()
    config = json.loads(Path(config).read_text())
    output_base = root / 'outputs/verification'
    output_base.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix='gpu-', dir=output_base))
    report = {'status': 'RUNNING', 'stages': [], 'output': str(output)}
    scratch = None
    try:
        require_gpu_idle()
        blender = resolve_executable('blender', root=root)
        isaac = resolve_executable('isaac_python', root=root)
        profile = json.loads((root / config['blender_profile']).read_text())
        booth = json.loads((root / config['isaac_config']).read_text())
        external = (root / 'assets').resolve(strict=True)
        source = (root / booth['usd_dir']).resolve(strict=True)
        if not source.is_relative_to(external):
            raise ValueError('Isaac source must be inside the configured assets root')
        # Keep model copies on the source asset disk, including when assets is a symlink.
        scratch_base = external.parent / 'verification'
        scratch_base.mkdir(exist_ok=True)
        scratch = Path(tempfile.mkdtemp(prefix='gpu-', dir=scratch_base))
        shutil.copytree(source, scratch / 'scene')
        names = [entry['name'] for entry in profile['captures']]
        profile.update(device='GPU', output_dir=str(output / 'blender'))
        profile_file = output / 'blender_config.json'
        profile_file.write_text(json.dumps(profile, indent=2) + '\n')
        booth['usd_dir'] = str(scratch / 'scene')
        booth['output_dir'] = str(output / 'isaac')
        booth['isaac'].update(capture_resolution=profile['resolution'], capture_format='jpg',
                             captures=[[c['name'], c['camera'], c['frame']] for c in profile['captures']])
        isaac_config = output / 'isaac_config.json'
        isaac_config.write_text(json.dumps(booth, indent=2) + '\n')
        commands = [
            ('assets', [sys.executable, str(root / 'scripts/assets/check_assets.py'), '--json']),
            ('blender', [sys.executable, str(root / 'scripts/assets/render_asset_previews.py'),
                         '--blender', blender, '--captures', str(profile_file)]),
            ('isaac', [isaac, '--no-ros-env', str(root / 'scripts/simulation/open_banquet_isaac.py'),
                       '--config', str(isaac_config), '--headless', '--capture']),
        ]
        for name, command in commands:
            entry = {'name': name, 'command': command, 'status': 'RUNNING'}
            report['stages'].append(entry)
            print(f'GPU verification: {name} (log: {output / (name + ".log")})', flush=True)
            try:
                require_gpu_idle()
                execute(command, root, output / (name + '.log'))
                require_gpu_idle()
                if name == 'assets':
                    if not json.loads((output / 'assets.log').read_text())['passed']:
                        raise RuntimeError('Asset checks failed')
                elif name == 'blender':
                    if 'CAPTURE_DEVICE GPU' not in (output / 'blender.log').read_text():
                        raise RuntimeError('Blender did not confirm GPU rendering')
                    json.loads((output / 'blender/capture_manifest.json').read_text())
                    check_captures(output / 'blender', names)
                else:
                    result = json.loads((output / 'isaac/isaacsim/validation.json').read_text())
                    if (result['unresolved_assets'] or result['animated_prim_count'] <= 0
                            or [c['name'] for c in result['captures']] != names):
                        raise RuntimeError('Incomplete Isaac scene or captures')
                    check_captures(output / 'isaac/isaacsim', names)
                entry['status'] = 'PASS'
            except Exception:
                entry['status'] = 'FAIL'
                raise
        report['status'] = 'PASS'
    except (Exception, KeyboardInterrupt) as error:
        report.update(status='FAIL', error=str(error))
        print(f'GPU verification failed: {error}', file=sys.stderr)
    finally:
        if scratch is not None:
            # Only remove the unique directory this invocation created.
            try:
                shutil.rmtree(scratch)
            except OSError as error:
                report.update(status='FAIL', cleanup_error=str(error))
        (output / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
        print(f'GPU evidence: {output}', flush=True)
    return 0 if report['status'] == 'PASS' else 1
