"""Create portable asset snapshots and verify received files without changing them."""
import fnmatch
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile

LFS_HEADER = b'version https://git-lfs.github.com/spec/v1'


def read_json(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict) or value.get('schema_version') != 1:
        raise ValueError('Expected schema_version 1')
    return value


def asset_path(value):
    if not isinstance(value, str) or '\\' in value or any(ord(c) < 32 for c in value):
        raise ValueError(f'Invalid asset path: {value!r}')
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or '..' in path.parts or len(path.parts) < 3 or path.parts[0] != 'assets':
        raise ValueError(f'Expected assets/group/file path: {value!r}')
    return path


def validate_config(config):
    release = config.get('release_id')
    if not isinstance(release, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', release):
        raise ValueError('release_id must be a safe filename')
    roots = config.get('roots')
    if not isinstance(roots, list) or not roots or len(set(roots)) != len(roots):
        raise ValueError('roots must be a nonempty unique list')
    for root in roots:
        path = asset_path(root + '/placeholder')
        if len(path.parts) != 3:
            raise ValueError('Each root must be assets/group')
    patterns = config.get('exclude_names', [])
    if not isinstance(patterns, list) or any(not isinstance(p, str) or '/' in p for p in patterns):
        raise ValueError('exclude_names must contain filename patterns')


def inventory(root, config):
    validate_config(config)
    files = {}
    patterns = config.get('exclude_names', [])
    for group in config['roots']:
        source = root / group
        if not source.is_dir():
            raise ValueError(f'Missing asset directory: {group}')
        for directory, dirs, names in os.walk(source, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not any(fnmatch.fnmatchcase(d, p) for p in patterns))
            for name in sorted(dirs + names):
                if any(fnmatch.fnmatchcase(name, p) for p in patterns):
                    continue
                path = Path(directory) / name
                relative = path.relative_to(root).as_posix()
                asset_path(relative)
                if path.is_symlink():
                    raise ValueError(f'Nested symlink is not distributable: {relative}')
                if path.is_dir():
                    continue
                if not path.is_file():
                    raise ValueError(f'Not a regular file: {relative}')
                files[relative] = path
    if not files:
        raise ValueError('No asset files found')
    return dict(sorted(files.items()))


def signature(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino, stat.st_dev


def file_hash(path):
    with path.open('rb') as stream:
        if stream.read(128).startswith(LFS_HEADER):
            raise ValueError(f'Git LFS pointer instead of asset: {path.name}')
        stream.seek(0)
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class HashReader:
    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()

    def read(self, size=-1):
        block = self.stream.read(size)
        self.digest.update(block)
        return block


def create(root, config, output):
    root, output = Path(root).absolute(), Path(output).absolute()
    files = inventory(root, config)
    if output.exists() or output.is_symlink():
        raise ValueError(f'Refusing to overwrite release directory: {output}')
    for group in config['roots']:
        if output.resolve().is_relative_to((root / group).resolve()):
            raise ValueError('Release output must be outside source asset directories')
    snapshots = {}
    entries = []
    for relative, path in files.items():
        before = signature(path)
        digest = file_hash(path)
        if signature(path) != before:
            raise ValueError(f'Source changed while hashing: {relative}')
        snapshots[relative] = before
        entries.append({'path': relative, 'size': before[0], 'sha256': digest})
    manifest = {'schema_version': 1, 'release_id': config['release_id'], 'roots': config['roots'],
                'exclude_names': config.get('exclude_names', []), 'files': entries}
    data = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.asset-release-', dir=output.parent))
    try:
        archive = staging / (config['release_id'] + '.tar.gz')
        with archive.open('wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0, compresslevel=1) as compressed:
            with tarfile.open(fileobj=compressed, mode='w|', format=tarfile.PAX_FORMAT) as bundle:
                for entry in entries:
                    path = files[entry['path']]
                    if signature(path) != snapshots[entry['path']]:
                        raise ValueError(f'Source changed before packing: {entry["path"]}')
                    info = tarfile.TarInfo(entry['path'])
                    info.size, info.mode = entry['size'], 0o644
                    with path.open('rb') as source:
                        reader = HashReader(source)
                        bundle.addfile(info, reader)
                    if reader.digest.hexdigest() != entry['sha256'] or signature(path) != snapshots[entry['path']]:
                        raise ValueError(f'Source changed during packing: {entry["path"]}')
                info = tarfile.TarInfo('release-manifest.json')
                info.size, info.mode = len(data), 0o644
                bundle.addfile(info, io.BytesIO(data))
        if list(inventory(root, config)) != list(files) or any(signature(path) != snapshots[name] for name, path in files.items()):
            raise ValueError('Source inventory changed during packing')
        (staging / 'release-manifest.json').write_bytes(data)
        sums = ''.join(f'{file_hash(staging / name)}  {name}\n' for name in [archive.name, 'release-manifest.json'])
        (staging / 'SHA256SUMS').write_text(sums, encoding='utf-8')
        if output.exists() or output.is_symlink():
            raise ValueError(f'Refusing to overwrite release directory: {output}')
        staging.rename(output)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return {'release_id': config['release_id'], 'file_count': len(entries),
            'uncompressed_bytes': sum(e['size'] for e in entries), 'directory': str(output),
            'archive': str(output / archive.name)}


def verify(root, manifest):
    root = Path(root)
    files = manifest.get('files')
    if not isinstance(files, list) or not files:
        raise ValueError('Manifest has no files')
    seen, failures = set(), []
    for entry in files:
        relative = asset_path(entry['path']).as_posix()
        if relative in seen:
            raise ValueError(f'Duplicate manifest path: {relative}')
        seen.add(relative)
        if type(entry.get('size')) is not int or entry['size'] < 0 or not re.fullmatch(r'[0-9a-f]{64}', entry.get('sha256', '')):
            raise ValueError(f'Invalid size or hash: {relative}')
        path = root / relative
        try:
            if not path.is_file():
                raise ValueError('Missing file')
            if path.stat().st_size != entry['size'] or file_hash(path) != entry['sha256']:
                raise ValueError('Size or SHA-256 mismatch')
        except (OSError, ValueError) as error:
            failures.append({'path': relative, 'error': str(error)})
    return {'release_id': manifest.get('release_id'), 'passed': not failures,
            'file_count': len(files), 'failures': failures}
