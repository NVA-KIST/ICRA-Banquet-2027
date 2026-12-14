"""Check orchestration failures without launching GPU programs in CPU CI."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))
import run_tests
import verification


class GPUVerificationTests(unittest.TestCase):
    def test_cpu_default_never_starts_gpu(self):
        with patch.object(run_tests, 'run', return_value=0), patch.object(verification, 'run_gpu') as gpu:
            self.assertEqual(run_tests.main([]), 0)
            gpu.assert_not_called()

    def test_cpu_failure_stops_gpu(self):
        with patch.object(run_tests, 'run', return_value=1), patch.object(verification, 'run_gpu') as gpu:
            self.assertEqual(run_tests.main(['--gpu']), 1)
            gpu.assert_not_called()

    def test_blender_failure_preserves_evidence_and_never_starts_isaac(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'assets/booth'
            source.mkdir(parents=True)
            (source / 'model').write_text('original')
            (root / 'blender.json').write_text(json.dumps({'captures': [{'name': 'view', 'camera': 'front', 'frame': 1}], 'resolution': [10, 10]}))
            (root / 'booth.json').write_text(json.dumps({'usd_dir': 'assets/booth', 'isaac': {}}))
            config = root / 'gpu.json'
            config.write_text(json.dumps({'blender_profile': 'blender.json', 'isaac_config': 'booth.json'}))
            calls = []
            def execute(command, cwd, log):
                calls.append(log.stem)
                if log.stem == 'assets':
                    log.write_text('{"passed":true}')
                else:
                    log.write_text('Blender failure evidence')
                    raise RuntimeError('Blender failed')
            with patch.object(verification, 'require_gpu_idle'), patch.object(verification, 'resolve_executable', return_value='/fake/runtime'), patch.object(verification, 'execute', side_effect=execute):
                self.assertEqual(verification.run_gpu(root, config), 1)
            self.assertEqual(calls, ['assets', 'blender'])
            report_path = next((root / 'outputs/verification').glob('gpu-*/summary.json'))
            self.assertEqual(json.loads(report_path.read_text())['status'], 'FAIL')
            self.assertTrue((report_path.parent / 'blender.log').exists())
            self.assertEqual(list((root / 'verification').iterdir()), [])
            self.assertEqual((source / 'model').read_text(), 'original')

    def test_nonzero_child_exit_is_a_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(RuntimeError, 'exited 7'):
                verification.execute([sys.executable, '-c', 'raise SystemExit(7)'], Path(temp), Path(temp) / 'failure.log')


if __name__ == '__main__':
    unittest.main()
