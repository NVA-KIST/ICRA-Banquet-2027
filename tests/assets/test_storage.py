"""Storage checks run only against isolated temporary paths."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from assets.storage import StorageConfigError, check_assets, init_local, load_manifest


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
