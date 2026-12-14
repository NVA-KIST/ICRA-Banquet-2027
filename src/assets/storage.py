"""Read-only checks for project asset paths and per-user external storage."""
import hashlib
import json
import os
from pathlib import Path


class StorageConfigError(ValueError):
    pass


def read_json(path):
    with Path(path).open(encoding='utf-8') as stream:
        value = json.load(stream)
    if not isinstance(value, dict) or value.get('schema_version') != 1:
        raise StorageConfigError(f'{path}: expected an object with schema_version 1')
    return value


def require_asset_storage(root, destination=None, *, local=None):
    """Check an opted-in external asset root before a command can write assets."""
    root = Path(root).absolute()
    if local is None:
        config = root/'config/assets/paths.local.json'
        if not config.exists():
            return
        local = read_json(config)
    for field in ('enforce_asset_root', 'require_external_filesystem'):
        if field in local and not isinstance(local[field], bool):
            raise StorageConfigError(f'{field} must be a boolean')
    if not local.get('enforce_asset_root', False):
        return
    assets = root/'assets'
    if destination is not None:
        path = Path(destination)
        path = path if path.is_absolute() else root/path
        if not (path.absolute().is_relative_to(assets) or path.resolve().is_relative_to(assets.resolve())):
            return
    roots = local.get('roots', {})
    value = roots.get('external_assets') if isinstance(roots, dict) else None
    if not isinstance(value, str) or not Path(value).expanduser().is_absolute():
        raise StorageConfigError('roots.external_assets must be an absolute path')
    external = Path(value).expanduser()
    try:
        if not assets.is_symlink():
            raise StorageConfigError(f'{assets}: expected the configured external asset root symlink')
        if not external.is_dir():
            raise StorageConfigError(f'{external}: external assets unavailable; mount the drive before writing')
        if assets.resolve(strict=True) != external.resolve(strict=True):
            raise StorageConfigError(f'{assets}: symlink target does not match roots.external_assets')
        external_root = external.resolve(strict=True)
        if destination is not None and not path.resolve().is_relative_to(external_root):
            raise StorageConfigError(f'{path}: asset destination escapes the external asset root')
        for directory, folders, files in os.walk(external_root, followlinks=False):
            for name in folders + files:
                child = Path(directory)/name
                if child.is_symlink() and not child.resolve().is_relative_to(external_root):
                    raise StorageConfigError(f'{child}: asset link escapes the external asset root')
        if local.get('require_external_filesystem', False) and external.stat().st_dev == root.stat().st_dev:
            raise StorageConfigError(f'{external}: expected a different filesystem; mount the external drive before writing')
    except OSError as exc:
        raise StorageConfigError(f'External asset storage is inaccessible: {exc}') from exc


def relative_path(value):
    if not isinstance(value, str) or not value or Path(value).is_absolute() or not Path(value).parts or '..' in Path(value).parts:
        raise StorageConfigError(f'Expected a project-relative path without ..: {value!r}')
    return Path(value)


def load_manifest(path):
    manifest = read_json(path)
    groups = manifest.get('external_groups')
    if not isinstance(groups, list) or not groups:
        raise StorageConfigError('external_groups must be a nonempty list')
    seen = set()
    for group in groups:
        if not isinstance(group, dict):
            raise StorageConfigError('Each external group must be an object')
        relative_path(group.get('project_path'))
        relative_path(group.get('relative_target'))
        if group['project_path'] in seen:
            raise StorageConfigError('Duplicate external group: '+group['project_path'])
        seen.add(group['project_path'])
    if not isinstance(manifest.get('required_assets', []), list):
        raise StorageConfigError('required_assets must be a list')
    if not isinstance(manifest.get('dependency_configs', []), list):
        raise StorageConfigError('dependency_configs must be a list')
    for entry in manifest.get('required_assets', []):
        if not isinstance(entry, dict):
            raise StorageConfigError('Each required asset must be an object')
        relative_path(entry.get('path'))
        if entry.get('kind', 'file') not in {'file', 'directory'}:
            raise StorageConfigError('Asset kind must be file or directory')
        digest = entry.get('sha256')
        if digest is not None and (not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdefABCDEF' for c in digest)):
            raise StorageConfigError('sha256 must contain 64 hexadecimal characters')
    for value in manifest.get('dependency_configs', []):
        relative_path(value)
    return manifest


def init_local(root, manifest, local_path):
    """Infer existing links; create only the local JSON, never asset links."""
    local_path = Path(local_path)
    if local_path.exists() or local_path.is_symlink():
        raise StorageConfigError(f'Refusing to overwrite {local_path}')
    inferred = set()
    for group in manifest['external_groups']:
        project = root/relative_path(group['project_path'])
        if not (project.is_symlink() or (root/'assets').is_symlink()) or not project.is_dir():
            raise StorageConfigError(f'{project}: initialization requires an existing directory symlink')
        target = project.resolve(strict=True)
        suffix = relative_path(group['relative_target'])
        if len(target.parents) < len(suffix.parts):
            raise StorageConfigError(f'{project}: target is shorter than {suffix}')
        parent = target.parents[len(suffix.parts)-1]
        if parent/suffix != target:
            raise StorageConfigError(f'{project}: target does not end in {suffix}')
        inferred.add(parent)
    if len(inferred) != 1:
        raise StorageConfigError('Existing links do not share one external asset root')
    config = {'schema_version': 1, 'roots': {'external_assets': str(inferred.pop())}}
    local_path.parent.mkdir(parents=True, exist_ok=True)
    with local_path.open('x', encoding='utf-8') as stream:
        json.dump(config, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return config


def asset_strings(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from asset_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from asset_strings(child)
    elif isinstance(value, str) and value.startswith('assets/'):
        yield value


def check_assets(root, manifest, local):
    root = Path(root)
    roots = local.get('roots', {})
    value = roots.get('external_assets') if isinstance(roots, dict) else None
    if not isinstance(value, str) or not Path(value).expanduser().is_absolute():
        raise StorageConfigError('roots.external_assets must be an absolute path')
    external = Path(value).expanduser()
    results = []

    def add(path, status, detail):
        results.append({'path': str(path), 'status': status, 'detail': detail})

    add(external, 'ok' if external.is_dir() else 'missing_root',
        'External asset directory exists' if external.is_dir() else 'Mount the drive or correct roots.external_assets; no files were changed')
    try:
        require_asset_storage(root, local=local)
    except StorageConfigError as exc:
        add('assets', 'storage_policy_error', str(exc))
    for group in manifest['external_groups']:
        project = root/relative_path(group['project_path'])
        expected = external/relative_path(group['relative_target'])
        if not project.exists():
            add(group['project_path'], 'broken_link' if project.is_symlink() else 'missing_group',
                f'Expected {expected}; mount the drive or restore the existing connection')
        elif not project.is_dir():
            add(group['project_path'], 'not_directory', 'Expected an asset directory')
        elif project.resolve() != expected.resolve():
            add(group['project_path'], 'target_mismatch', f'Actual {project.resolve()}; configured {expected.resolve()}; correct the local config or connection explicitly')
        else:
            add(group['project_path'], 'ok', f'Resolves to {project.resolve()}')

    required = {entry['path']: dict(entry) for entry in manifest.get('required_assets', [])}
    for name in manifest.get('dependency_configs', []):
        try:
            with (root/relative_path(name)).open(encoding='utf-8') as stream:
                config = json.load(stream)
            for path in asset_strings(config):
                relative_path(path)
                required.setdefault(path, {'path': path, 'kind': 'any'})
        except (OSError, ValueError) as exc:
            add(name, 'config_error', str(exc))
    for name, entry in sorted(required.items()):
        path = root/relative_path(name)
        if not path.exists():
            add(name, 'broken_link' if path.is_symlink() else 'missing_asset', 'Required asset is unavailable')
            continue
        kind = entry.get('kind', 'file')
        if (kind == 'file' and not path.is_file()) or (kind == 'directory' and not path.is_dir()):
            add(name, 'wrong_kind', f'Expected {kind}')
            continue
        try:
            if path.is_file():
                with path.open('rb') as stream:
                    header = stream.read(128)
                    if header.startswith(b'version https://git-lfs.github.com/spec/v1'):
                        add(name, 'lfs_pointer', 'Git LFS pointer only; retrieve the asset contents')
                        continue
                if entry.get('sha256'):
                    with path.open('rb') as stream:
                        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                    if digest != entry['sha256'].lower():
                        add(name, 'hash_mismatch', f'Expected {entry["sha256"]}; actual {digest}')
                        continue
            add(name, 'ok', 'Available'+('; SHA256 verified' if entry.get('sha256') else ''))
        except OSError as exc:
            add(name, 'unreadable', str(exc))
    return {'passed': all(item['status'] == 'ok' for item in results),
            'scope': 'Configured external groups, required assets and explicit assets/ strings in selected JSON configs; not a full Blender/USD dependency inspection',
            'checks': results}
