"""Exercise the test entry point with temporary repositories."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class TestCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)

    def run_command(self):
        code = (
            'import sys; sys.path.insert(0, sys.argv[1]); '
            'from run_tests import run; sys.exit(run(sys.argv[2]))'
        )
        return subprocess.run(
            [sys.executable, '-c', code, str(ROOT / 'scripts'), str(self.root)],
            cwd=self.temp.name, capture_output=True, text=True,
        )

    def test_discovers_both_roots_without_packages_or_module_collisions(self):
        test = 'import unittest\nclass Example(unittest.TestCase):\n    def test_ok(self): pass\n'
        self.fixture('tests/nested/test_same.py', test)
        self.fixture('scripts/tests/test_same.py', test)
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Suites: 2, failed: 0', result.stdout)

    def test_nested_packages_are_not_run_twice(self):
        test = """import unittest
from pathlib import Path
class Example(unittest.TestCase):
    def test_once(self):
        marker = Path(__name__ + '.ran')
        self.assertFalse(marker.exists())
        marker.touch()
"""
        self.fixture('tests/group/test_parent.py', test)
        self.fixture('tests/group/child/__init__.py', '')
        self.fixture('tests/group/child/test_child.py', test)
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count('test_once ('), 2)

    def test_failure_does_not_hide_later_suites(self):
        self.fixture('tests/a/test_bad.py', "raise RuntimeError('broken import')\n")
        self.fixture('tests/z/test_later.py', """import unittest
from pathlib import Path
class Example(unittest.TestCase):
    def test_later(self): Path('later-ran').write_text('yes')
""")
        result = self.run_command()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.root / 'later-ran').exists())
        self.assertIn('FAILED: tests/a', result.stderr)

    def test_no_files_fails(self):
        result = self.run_command()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No test files found', result.stderr)

    def test_file_without_test_cases_fails(self):
        self.fixture('tests/empty/test_empty.py', '# no test cases\n')
        result = self.run_command()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No tests discovered', result.stderr)


if __name__ == '__main__':
    unittest.main()
