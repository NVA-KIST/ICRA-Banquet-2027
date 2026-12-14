"""Storage checks run only against isolated temporary paths."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import runpy

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from assets.storage import StorageConfigError, check_assets, init_local, load_manifest, require_asset_storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base/'project'
        self.external = self.base/'drive/assets'
        (self.root/'assets').mkdir(parents=True)
        self.external.mkdir(parents=True)
        self.manifest = {'schema_version': 1, 'external_groups': [],
                         'required_assets': [{'path': 'assets/tools/model.blend'}],
                         'dependency_configs': []}
        for group in ['tools', 'cameras']:
            (self.external/group).mkdir()
            (self.root/'assets'/group).symlink_to(self.external/group, target_is_directory=True)
            self.manifest['external_groups'].append({'project_path': 'assets/'+group, 'relative_target': group})
        (self.external/'tools/model.blend').write_bytes(b'BLENDER fixture')
        self.local = {'schema_version': 1, 'roots': {'external_assets': str(self.external)}}

    def check(self):return check_assets(self.root, self.manifest, self.local)
    def statuses(self):return {row['status'] for row in self.check()['checks']}

    def root_link(self):
        for child in (self.root/'assets').iterdir():
            child.unlink()
        (self.root/'assets').rmdir()
        (self.root/'assets').symlink_to(self.external, target_is_directory=True)
        self.local['enforce_asset_root'] = True

    def test_root_link_allows_new_categories_and_init(self):
        self.root_link()
        require_asset_storage(self.root, 'assets/new_category/model.blend', local=self.local)
        inferred = init_local(self.root, self.manifest, self.root/'paths.json')
        self.assertEqual(inferred['roots'], self.local['roots'])
        self.assertTrue(self.check()['passed'])

    def test_policy_rejects_local_assets_and_mismatched_root(self):
        self.local['enforce_asset_root'] = True
        with self.assertRaisesRegex(StorageConfigError, 'symlink'):
            require_asset_storage(self.root, local=self.local)
        self.root_link()
        self.local['roots']['external_assets'] = str(self.base)
        with self.assertRaisesRegex(StorageConfigError, 'does not match'):
            require_asset_storage(self.root, local=self.local)

    def test_offline_drive_and_same_filesystem_rejected(self):
        self.root_link()
        self.local['roots']['external_assets'] = str(self.base/'offline')
        with self.assertRaisesRegex(StorageConfigError, 'unavailable'):
            require_asset_storage(self.root, local=self.local)
        self.local['roots']['external_assets'] = str(self.external)
        self.local['require_external_filesystem'] = True
        with self.assertRaisesRegex(StorageConfigError, 'different filesystem'):
            require_asset_storage(self.root, local=self.local)

    def test_mounted_filesystem_accepted(self):
        self.root_link()
        self.local['require_external_filesystem'] = True
        original = Path.stat
        def mounted(path, *args, **kwargs):
            result = original(path, *args, **kwargs)
            if path == self.external:
                result = mock.Mock(wraps=result, st_mode=result.st_mode, st_dev=result.st_dev + 1)
            return result
        with mock.patch.object(Path, 'stat', mounted):
            require_asset_storage(self.root, local=self.local)

    def test_no_policy_and_output_only_leave_storage_unmanaged(self):
        require_asset_storage(self.root, local=self.local)
        require_asset_storage(self.root)
        self.local['enforce_asset_root'] = True
        require_asset_storage(self.root, 'outputs/demo/model.blend', local=self.local)
        self.local['enforce_asset_root'] = 'false'
        with self.assertRaisesRegex(StorageConfigError, 'boolean'):
            require_asset_storage(self.root, local=self.local)

    def test_nested_asset_link_cannot_escape_external_root(self):
        self.root_link()
        local_models=self.base/'local-models';local_models.mkdir()
        (self.external/'escaped').symlink_to(local_models, target_is_directory=True)
        for destination in (None, 'assets/escaped/new.blend'):
            with self.subTest(destination=destination):
                with self.assertRaisesRegex(StorageConfigError, 'escapes'):
                    require_asset_storage(self.root, destination, local=self.local)
        self.assertFalse((local_models/'new.blend').exists())

    def test_unreadable_drive_is_actionable(self):
        self.root_link()
        original = Path.stat
        def inaccessible(path, *args, **kwargs):
            if path == self.external:
                raise PermissionError('drive permission denied')
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, 'stat', inaccessible):
            with self.assertRaisesRegex(StorageConfigError, 'inaccessible'):
                require_asset_storage(self.root, local=self.local)

    def test_builder_stops_before_launch_when_policy_fails(self):
        namespace = runpy.run_path(str(ROOT/'scripts/assets/build_asset.py'))
        main = namespace['main']
        with mock.patch.object(sys, 'argv', ['build_asset.py', '--asset', 'needle_tool_v01']), mock.patch.dict(main.__globals__, {
            'require_asset_storage': mock.Mock(side_effect=StorageConfigError('drive offline')),
            'resolve_executable': mock.Mock(side_effect=AssertionError('must not resolve Blender')),
        }), mock.patch('subprocess.run') as launch:
            with self.assertRaises(SystemExit) as stopped:
                main()
            self.assertEqual(stopped.exception.code, 2)
            launch.assert_not_called()

    def test_preview_outputs_follow_root_link_without_writing_assets(self):
        self.root_link()
        namespace = runpy.run_path(str(ROOT/'scripts/assets/render_asset_previews.py'))
        resolve = namespace['resolve_output']
        resolve.__globals__['ROOT'] = self.root
        model = self.root/'assets/tools/model.blend'
        self.assertEqual(resolve(model, {}), self.root/'outputs/tools')
        with self.assertRaisesRegex(ValueError, 'assets'):
            resolve(model, {}, self.external/'previews')

    def test_valid_and_read_only(self):
        before = {p: p.readlink() for p in (self.root/'assets').iterdir()}
        self.assertTrue(self.check()['passed'])
        self.assertEqual(before, {p: p.readlink() for p in (self.root/'assets').iterdir()})
        self.assertEqual((self.external/'tools/model.blend').read_bytes(), b'BLENDER fixture')

    def test_missing_external_root(self):
        self.local['roots']['external_assets'] = str(self.base/'missing')
        self.assertIn('missing_root', self.statuses())
        self.assertFalse(self.check()['passed'])

    def test_dangling_link(self):
        link=self.root/'assets/cameras';link.unlink();link.symlink_to(self.base/'offline')
        self.assertIn('broken_link',self.statuses())

    def test_mismatched_connection(self):
        other=self.base/'other';other.mkdir()
        link=self.root/'assets/cameras';link.unlink();link.symlink_to(other)
        self.assertIn('target_mismatch',self.statuses())

    def test_missing_required_file(self):
        (self.external/'tools/model.blend').unlink()
        self.assertIn('missing_asset',self.statuses())

    def test_lfs_pointer_and_optional_hash(self):
        model=self.external/'tools/model.blend'
        model.write_text('version https://git-lfs.github.com/spec/v1\noid sha256:123\n')
        self.assertIn('lfs_pointer',self.statuses())
        model.write_bytes(b'model')
        self.manifest['required_assets'][0]['sha256']=hashlib.sha256(b'model').hexdigest()
        self.assertTrue(self.check()['passed'])
        model.write_bytes(b'changed')
        self.assertIn('hash_mismatch',self.statuses())

    def test_selected_config_dependencies(self):
        (self.root/'config.json').write_text(json.dumps({'nested': [{'source':'assets/tools/missing.png'}]}))
        self.manifest['dependency_configs']=['config.json']
        self.assertIn('missing_asset',self.statuses())
        (self.root/'config.json').write_text('{broken')
        self.assertIn('config_error',self.statuses())

    def test_init_preserves_connections_and_refuses_overwrite(self):
        before = {p: p.readlink() for p in (self.root/'assets').iterdir()}
        path=self.root/'config/paths.local.json'
        self.assertEqual(init_local(self.root,self.manifest,path),self.local)
        self.assertEqual(before,{p:p.readlink() for p in (self.root/'assets').iterdir()})
        original=path.read_bytes()
        with self.assertRaises(StorageConfigError):init_local(self.root,self.manifest,path)
        self.assertEqual(path.read_bytes(),original)

    def test_init_rejects_inconsistent_or_missing_links(self):
        link=self.root/'assets/cameras';link.unlink()
        other=self.base/'other/cameras';other.mkdir(parents=True);link.symlink_to(other)
        path=self.root/'paths.local.json'
        with self.assertRaises(StorageConfigError):init_local(self.root,self.manifest,path)
        self.assertFalse(path.exists())
        link.unlink()
        with self.assertRaises(StorageConfigError):init_local(self.root,self.manifest,path)
        self.assertFalse(path.exists())

    def test_init_rejects_target_shorter_than_suffix(self):
        self.manifest['external_groups'][0]['relative_target']='/'.join(['deep']*50)
        with self.assertRaises(StorageConfigError):
            init_local(self.root,self.manifest,self.root/'local.json')
        self.assertFalse((self.root/'local.json').exists())

    def test_cli_json_failure_and_schema_validation(self):
        manifest=self.root/'manifest.json';manifest.write_text(json.dumps(self.manifest))
        local=self.root/'local.json';local.write_text(json.dumps(self.local))
        cmd=[sys.executable,str(ROOT/'scripts/assets/check_assets.py'),'--root',str(self.root),'--manifest',str(manifest),'--local-config',str(local),'--json']
        run=subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertTrue(json.loads(run.stdout)['passed'])
        for bad in [{'schema_version':1,'external_groups':None}, {'schema_version':1,'external_groups':self.manifest['external_groups'],'required_assets':1}]:
            manifest.write_text(json.dumps(bad))
            run=subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(run.returncode,1)
            self.assertIn('error',json.loads(run.stdout))
            self.assertNotIn('Traceback',run.stderr)
        self.manifest['external_groups'][0]['project_path']='.'
        manifest.write_text(json.dumps(self.manifest))
        with self.assertRaises(StorageConfigError):load_manifest(manifest)
        self.manifest['external_groups'][0]['project_path']='../escape'
        manifest.write_text(json.dumps(self.manifest))
        with self.assertRaises(StorageConfigError):load_manifest(manifest)


if __name__=='__main__':unittest.main()
