import json
from pathlib import Path
from shutil import copytree
import tempfile
import unittest

from test_entrypoint import cli, FIXTURES


class SeedDeclarationTests(unittest.TestCase):
    def test_preflight_requires_positive_synthetic_declaration(self):
        with tempfile.TemporaryDirectory() as scratch:
            area = Path(scratch)
            copytree(FIXTURES, area / "fixtures")
            recipe = area / "fixtures" / "ledger-happy.json"
            value = json.loads(recipe.read_bytes())
            for declared in (None, False, 1):
                with self.subTest(declared=declared):
                    value["seed"]["synthetic"] = declared
                    if declared is None:
                        del value["seed"]["synthetic"]
                    recipe.write_text(json.dumps(value), encoding="utf-8")
                    output = area / f"out-{declared}"
                    outcome = cli("run", recipe, "--out", output)
                    self.assertEqual(outcome.returncode, 2, outcome.stdout)
                    self.assertIn("synthetic", outcome.stderr)
                    self.assertFalse(output.exists())
