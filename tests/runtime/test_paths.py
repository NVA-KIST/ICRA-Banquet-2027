"""Executable selection and orchestration forwarding, without launching renderers."""
import json
import contextlib
import io
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'scripts/calibration'))
from runtime_paths import resolve_executable


class RuntimePathsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.bin=self.root/'bin';self.bin.mkdir()
        self.env={'PATH':str(self.bin)}
        self.local=self.root/'config/runtime/paths.local.json';self.local.parent.mkdir(parents=True)

    def exe(self,name):
        p=self.bin/name;p.write_text('#!/bin/sh\nexit 0\n');p.chmod(0o755);return str(p)

    def config(self,**values):
        self.local.write_text(json.dumps({'schema_version':1,'executables':values}))

    def test_precedence_and_path_with_spaces(self):
        cli=self.exe('cli blender');env=self.exe('env');local=self.exe('local');fallback=self.exe('blender')
        self.config(blender=local)
        self.env['BLENDER_BIN']=env
        self.assertEqual(resolve_executable('blender',cli,root=self.root,environ=self.env),cli)
        self.assertEqual(resolve_executable('blender',root=self.root,environ=self.env),env)
        self.env.pop('BLENDER_BIN')
        self.assertEqual(resolve_executable('blender',root=self.root,environ=self.env),local)
        self.local.unlink()
        self.assertEqual(resolve_executable('blender',root=self.root,environ=self.env),fallback)

    def test_invalid_explicit_value_never_falls_back(self):
        self.exe('blender')
        with self.assertRaisesRegex(ValueError,'not found'):
            resolve_executable('blender','/missing/blender',root=self.root,environ=self.env)

    def test_isaac_env_and_zed(self):
        sim=self.root/'Isaac Sim';sim.mkdir();(sim/'python.sh').write_text('');(sim/'python.sh').chmod(0o755)
        self.env['ISAAC_SIM_DIR']=str(sim)
        self.assertEqual(resolve_executable('isaac_python',root=self.root,environ=self.env),str(sim/'python.sh'))
        zed=self.exe('zed-python');self.env['ZED_PYTHON']=zed
        self.assertEqual(resolve_executable('zed_python',root=self.root,environ=self.env),zed)

    def test_bad_local_schema(self):
        self.local.write_text('{"executables":[]}')
        with self.assertRaisesRegex(ValueError,'schema_version'):
            resolve_executable('blender',root=self.root,environ=self.env)

    def test_calibration_cli_forwards_both_options(self):
        entry=runpy.run_path(str(ROOT/'scripts/calibration/run_calibration.py'))
        config=self.root/'config.json';config.write_text('{}')
        with patch.object(sys,'argv',['run_calibration.py','paths','--config',str(config),'--blender','custom-blender','--isaac-python','custom-isaac']),patch('calibration.booth_paths.run') as run:
            entry['main']()
            run.assert_called_once_with(config,'all',blender='custom-blender',isaac_python='custom-isaac')
        with patch.object(sys,'argv',['run_calibration.py','booth-motion','--config',str(config),'--blender','custom-blender']),patch('calibration.booth_motion.run') as run:
            entry['main']()
            run.assert_called_once_with(config,blender='custom-blender')

    def test_paths_uses_selected_programs(self):
        from calibration import booth_paths
        blender=self.exe('blender');isaac=self.exe('isaac')
        config=self.root/'config.json';config.write_text(json.dumps({'output_dir':str(self.root/'output')}))
        sys.path.insert(0,str(ROOT/'scripts/calibration'))
        with patch('calibration.markers.artwork'),patch.object(booth_paths,'extract'),patch('run_calibration.check_renderers'),patch.object(booth_paths.subprocess,'run') as run:
            booth_paths.run(config,'all',blender,isaac)
            self.assertEqual([c.args[0][0] for c in run.call_args_list],[blender,isaac])

    def test_motion_uses_selected_blender(self):
        from calibration import booth_motion
        blender=self.exe('blender')
        config={'output_dir':str(self.root),'motion':{'booth_config':'unused.json'},'hover_m':.01}
        booth={'scoring_cases':[{}]}
        with patch.object(booth_motion,'read',side_effect=[config,{'frames':1,'fps':24},booth]),patch.object(booth_motion,'write'),patch.object(booth_motion,'plan'),patch('run_calibration.check_renderers'),patch.object(booth_motion.subprocess,'run') as run:
            booth_motion.run(self.root/'cfg.json',blender=blender)
            self.assertEqual(run.call_args.args[0][0],blender)

    def test_dalgona_export_and_preview_share_blender_override(self):
        import yaml
        entry=runpy.run_path(str(ROOT/'scripts/assets/build_dalgona.py'))
        blender=self.exe('selected-blender')
        with tempfile.TemporaryDirectory(prefix='.runtime-test-',dir=ROOT) as td:
            folder=Path(td);relative=str(folder.relative_to(ROOT))
            config=folder/'config.yaml'
            config.write_text(yaml.safe_dump({'project_root':'..','output':relative,'photos':{'front':relative+'/front.png','back':relative+'/back.png'}}))
            (folder/'report.json').write_text('{}')
            with patch.object(sys,'argv',['build_dalgona.py','--config',str(config),'--export-only','--blender',blender]),patch.dict(entry['main'].__globals__,{'convert_to_png':lambda path,role:path}),patch('subprocess.run') as run,contextlib.redirect_stdout(io.StringIO()):
                entry['main']()
                self.assertEqual(run.call_count,2)
                self.assertEqual(run.call_args_list[0].args[0][0],blender)
                preview=run.call_args_list[1].args[0]
                self.assertEqual(preview[preview.index('--blender')+1],blender)

    def test_cpu_only_stage_does_not_require_render_programs(self):
        entry=runpy.run_path(str(ROOT/'scripts/calibration/run_calibration.py'))
        config=self.root/'cpu.json';config.write_text('{}')
        with patch.object(sys,'argv',['run_calibration.py','calibrate','--config',str(config),'--blender','/missing/blender','--isaac-python','/missing/isaac']),patch('calibration.pipeline.run') as run,patch.dict(entry['main'].__globals__,{'resolve_executable':lambda *a,**k: self.fail('must stay lazy')}):
            entry['main']()
            self.assertEqual(run.call_args.args[0],'calibrate')

    def test_help_does_not_resolve_executables(self):
        entry=runpy.run_path(str(ROOT/'scripts/calibration/run_calibration.py'))
        with patch.object(sys,'argv',['run_calibration.py','--help']),patch.dict(entry['main'].__globals__,{'resolve_executable':lambda *a,**k: self.fail('must stay lazy')}),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as exit:entry['main']()
            self.assertEqual(exit.exception.code,0)



class DisplayPathTests(unittest.TestCase):
    def test_external_and_project_report_paths(self):
        from runtime_paths import display_path
        root=Path('/project directory')
        self.assertEqual(display_path(root/'outputs/frame.jpg',root),'outputs/frame.jpg')
        self.assertEqual(display_path(Path('/external disk/demo/scene.usda'),root),'/external disk/demo/scene.usda')


class IsaacFailureTests(unittest.TestCase):
    def test_uncaught_error_closes_isaac_with_failure_exit_code(self):
        import ast
        from unittest import mock
        source=(ROOT/'scripts/simulation/open_banquet_isaac.py').read_text()
        function=next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name=='fail_stage')
        app=mock.Mock()
        namespace={'app':app}
        exec(compile(ast.Module(body=[function],type_ignores=[]), '<failure handler>', 'exec'), namespace)
        with mock.patch('traceback.print_exception'):
            namespace['fail_stage'](ValueError, ValueError('capture failed'), None)
        app.close.assert_called_once_with(exit_code=1)

if __name__=='__main__':unittest.main()
