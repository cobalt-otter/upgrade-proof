import tempfile
import unittest
from pathlib import Path

from test_entrypoint import cli


class ExampleExportTests(unittest.TestCase):
    def test_portable_bundle_exports_and_runs_in_fresh_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            area = Path(temp)
            examples = area / "examples"
            result = cli("examples", examples)
            self.assertEqual(result.returncode, 0, result.stderr)
            recipe = examples / "ledger-happy.json"
            self.assertTrue(recipe.is_file())
            result = cli("run", recipe, "--out", area / "results")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(cli("examples", examples).returncode, 2)
