"""Verify portable handoff archives using temporary source and receiver folders."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from assets.releases import create, read_json, verify


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'project'
        self.source = self.root / 'assets/booth'
        self.source.mkdir(parents=True)
        (self.source / 'scene.blend').write_bytes(b'model bytes')
        (self.source / 'texture.png').write_bytes(b'texture bytes')
        (self.source / 'scene.blend1').write_bytes(b'backup')
        self.config = {'schema_version': 1, 'release_id': 'demo-r1',
                       'roots': ['assets/booth'], 'exclude_names': ['*.blend[0-9]*']}
        self.output = self.base / 'release'

    def test_roundtrip_hashes_and_tamper(self):
        result = create(self.root, self.config, self.output)
        self.assertEqual(result['file_count'], 2)
        receiver = self.base / 'receiver'
        receiver.mkdir()
        with tarfile.open(result['archive']) as archive:
            self.assertTrue(all(member.isfile() for member in archive.getmembers()))
            archive.extractall(receiver, filter='data')
        manifest = read_json(receiver / 'release-manifest.json')
        self.assertTrue(verify(receiver, manifest)['passed'])
        for line in (self.output / 'SHA256SUMS').read_text().splitlines():
            digest, name = line.split('  ')
            self.assertEqual(hashlib.sha256((self.output / name).read_bytes()).hexdigest(), digest)
        (receiver / 'assets/booth/scene.blend').write_bytes(b'bad')
        self.assertFalse(verify(receiver, manifest)['passed'])
        (receiver / 'assets/booth/scene.blend').unlink()
        self.assertFalse(verify(receiver, manifest)['passed'])

    def test_root_symlink_is_copied_as_regular_files(self):
        external = self.base / 'external'
        self.source.rename(external)
        self.source.symlink_to(external, target_is_directory=True)
        create(self.root, self.config, self.output)
        manifest = read_json(self.output / 'release-manifest.json')
        self.assertTrue(verify(self.root, manifest)['passed'])
        self.assertNotIn(str(external), json.dumps(manifest))

    def test_nested_symlink_rejected(self):
        (self.source / 'linked.png').symlink_to(self.source / 'texture.png')
        with self.assertRaisesRegex(ValueError, 'Nested symlink'):
            create(self.root, self.config, self.output)
        self.assertFalse(self.output.exists())

    def test_existing_output_is_not_changed(self):
        self.output.mkdir()
        marker = self.output / 'keep'
        marker.write_bytes(b'original')
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            create(self.root, self.config, self.output)
        self.assertEqual(marker.read_bytes(), b'original')

    def test_lfs_pointer_rejected(self):
        (self.source / 'scene.blend').write_text('version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 999\n')
        with self.assertRaisesRegex(ValueError, 'LFS pointer'):
            create(self.root, self.config, self.output)

    def test_changed_source_leaves_no_release(self):
        from assets import releases
        original = releases.HashReader.read
        changed = False
        def mutate(reader, size=-1):
            nonlocal changed
            block = original(reader, size)
            if not changed:
                changed = True
                (self.source / 'scene.blend').write_bytes(b'changed source')
            return block
        with patch.object(releases.HashReader, 'read', mutate):
            with self.assertRaisesRegex(ValueError, 'changed'):
                create(self.root, self.config, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.base.glob('.asset-release-*')))

    def test_unsafe_manifest_path_rejected(self):
        with self.assertRaises(ValueError):
            verify(self.root, {'files': [{'path': 'assets/../outside', 'size': 1, 'sha256': 'a' * 64}]})

    def test_identical_sources_produce_identical_archive(self):
        create(self.root, self.config, self.output)
        second = self.base / 'second'
        create(self.root, self.config, second)
        self.assertEqual((self.output / 'SHA256SUMS').read_bytes(), (second / 'SHA256SUMS').read_bytes())


class GroupedReleaseTests(unittest.TestCase):
    def setUp(self):
        ReleaseTests.setUp(self)
        self.config.update(layout='by_group', roots=['assets/booth', 'assets/cameras'])
        camera = self.root / 'assets/cameras'
        camera.mkdir()
        (camera / 'camera.usdc').write_bytes(b'camera model')

    def test_independent_packages_extract_together_without_manifest_collision(self):
        result = create(self.root, self.config, self.output)
        catalog = read_json(self.output / 'catalog.json')
        self.assertEqual(result['file_count'], 3)
        self.assertEqual([g['group'] for g in catalog['groups']], ['booth', 'cameras'])
        receiver = self.base / 'receiver'
        receiver.mkdir()
        for group in catalog['groups']:
            name = group['group']
            archive_path = self.output / group['archive']['path']
            self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), group['archive']['sha256'])
            self.assertEqual(archive_path.stat().st_size, group['archive']['size'])
            with tarfile.open(archive_path) as archive:
                self.assertTrue(all(m.isfile() for m in archive.getmembers()))
                self.assertTrue(all(m.name.startswith(f'assets/{name}/') or m.name == f'.asset-release-manifests/demo-r1/{name}.json' for m in archive.getmembers()))
                archive.extractall(receiver, filter='data')
            manifest = read_json(self.output / group['manifest']['path'])
            self.assertEqual(manifest['roots'], [f'assets/{name}'])
            self.assertTrue(verify(receiver, manifest)['passed'])
            self.assertEqual((receiver / f'.asset-release-manifests/demo-r1/{name}.json').read_bytes(), (self.output / group['manifest']['path']).read_bytes())
        (receiver / 'assets/booth/scene.blend').unlink()
        self.assertTrue(verify(receiver, read_json(self.output / 'cameras/cameras.manifest.json'))['passed'])
        self.assertFalse(verify(receiver, read_json(self.output / 'booth/booth.manifest.json'))['passed'])

    def test_subset_does_not_require_unselected_assets(self):
        import shutil
        shutil.rmtree(self.root / 'assets/cameras')
        result = create(self.root, self.config, self.output, groups=['booth'])
        self.assertEqual([g['group'] for g in result['groups']], ['booth'])
        self.assertFalse((self.output / 'cameras').exists())
        receiver = self.base / 'receiver'
        receiver.mkdir()
        with tarfile.open(self.output / result['groups'][0]['archive']['path']) as archive:
            archive.extractall(receiver, filter='data')
        self.assertTrue(verify(receiver, read_json(self.output / 'booth/booth.manifest.json'))['passed'])

    def test_invalid_selection_rejected(self):
        for selection in [[], ['booth', 'booth'], ['missing'], ['../booth']]:
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                create(self.root, self.config, self.output, groups=selection)
        self.assertFalse(self.output.exists())

    def test_existing_grouped_release_is_not_changed(self):
        create(self.root, self.config, self.output)
        before = {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob('*') if p.is_file()}
        (self.source / 'scene.blend').write_bytes(b'new content')
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            create(self.root, self.config, self.output)
        after = {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_later_package_failure_publishes_nothing(self):
        (self.root / 'assets/cameras/camera.usdc').write_text('version https://git-lfs.github.com/spec/v1\n')
        with self.assertRaisesRegex(ValueError, 'LFS pointer'):
            create(self.root, self.config, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.base.glob('.asset-release-*')))

    def test_previously_packed_group_change_is_rejected(self):
        from assets import releases
        original = releases._create_single
        def mutate(root, config, output, group=None):
            result = original(root, config, output, group)
            if group == 'cameras':
                (self.source / 'scene.blend').write_bytes(b'changed earlier group')
            return result
        with patch.object(releases, '_create_single', mutate), self.assertRaisesRegex(ValueError, 'changed'):
            create(self.root, self.config, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.base.glob('.asset-release-*')))


if __name__ == '__main__':
    unittest.main()
