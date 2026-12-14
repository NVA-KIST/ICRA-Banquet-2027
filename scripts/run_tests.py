"""Run CPU checks; opt into sequential Blender and Isaac checks with --gpu."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TEST_ROOTS = ('tests', 'scripts/tests')
SUITE_RUNNER = """
from pathlib import Path
import sys
import unittest

directory = Path(sys.argv[1])
sys.path.insert(0, str(directory))
loader = unittest.TestLoader()
suite = unittest.TestSuite(
    loader.loadTestsFromName(path.stem)
    for path in sorted(directory.glob('test_*.py')) if path.is_file()
)
if suite.countTestCases() == 0:
    print('No tests discovered in ' + str(directory), file=sys.stderr)
    sys.exit(1)
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def run(root=ROOT):
    root = Path(root).resolve()
    directories = sorted({
        path.parent
        for folder in TEST_ROOTS
        for path in (root / folder).rglob('test_*.py')
        if path.is_file()
    })
    if not directories:
        print('No test files found in tests/ or scripts/tests/.', file=sys.stderr)
        return 1

    failures = []
    for directory in directories:
        label = directory.relative_to(root).as_posix()
        print(f'\n=== {label} ===', flush=True)
        result = subprocess.run(
            [sys.executable, '-c', SUITE_RUNNER, str(directory)], cwd=root,
        )
        if result.returncode:
            failures.append(label)

    print(f'\nSuites: {len(directories)}, failed: {len(failures)}', flush=True)
    for label in failures:
        print(f'FAILED: {label}', file=sys.stderr)
    return 1 if failures else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gpu', action='store_true', help='Run Blender then Isaac after CPU checks pass')
    parser.add_argument('--gpu-config', type=Path, default=ROOT / 'config/verification/gpu.json')
    args = parser.parse_args(argv)
    code = run()
    if code or not args.gpu:
        return code
    sys.path.insert(0, str(ROOT / 'src'))
    from verification import run_gpu
    return run_gpu(ROOT, args.gpu_config)


if __name__ == '__main__':
    raise SystemExit(main())
