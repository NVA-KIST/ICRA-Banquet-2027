"""Resolve machine-specific executables only when a stage needs to launch them."""
import json
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT = {'blender': 'BLENDER_BIN', 'isaac_python': 'ISAAC_PYTHON', 'zed_python': 'ZED_PYTHON'}


def resolve_executable(name, override=None, *, root=ROOT, environ=None):
    """CLI > environment > ignored local config > portable defaults.

    A selected but missing executable is an error, never a silent fallback.
    """
    if name not in ENVIRONMENT:
        raise ValueError(f'Unknown runtime executable: {name}')
    env = os.environ if environ is None else environ
    selected = override or env.get(ENVIRONMENT[name])
    if not selected and name == 'isaac_python' and env.get('ISAAC_SIM_DIR'):
        selected = str(Path(env['ISAAC_SIM_DIR']).expanduser()/'python.sh')
    config_path = Path(root)/'config/runtime/paths.local.json'
    if not selected and config_path.exists():
        with config_path.open(encoding='utf-8') as stream:
            config = json.load(stream)
        if not isinstance(config, dict) or config.get('schema_version') != 1 or not isinstance(config.get('executables'), dict):
            raise ValueError(f'{config_path}: expected schema_version 1 and executables object')
        selected = config['executables'].get(name)
        if selected is not None and (not isinstance(selected, str) or not selected.strip()):
            raise ValueError(f'{config_path}: executables.{name} must be a nonempty string')
    if not selected:
        selected = {'blender': 'blender', 'isaac_python': str(Path.home()/'isaacsim/python.sh'),
                    'zed_python': str(Path.home()/'zedenv/bin/python')}[name]
    executable = shutil.which(str(Path(selected).expanduser()), path=env.get('PATH'))
    if executable is None:
        raise ValueError(f'{name} executable not found or not executable: {selected}. '
                         f'Set --{name.replace("_", "-")}, {ENVIRONMENT[name]}, or {config_path}')
    return str(Path(executable).absolute())


def display_path(path, root=ROOT):
    """Keep project-relative report paths and allow external demo directories."""
    path = Path(path).absolute()
    root = Path(root).absolute()
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
