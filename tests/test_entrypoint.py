import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "upgradeproof", *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, timeout=25,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


class EntrypointTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "results"

    def test_plan_and_dry_run_only_describe_pinned_inputs(self):
        recipe = FIXTURES / "ledger-happy.json"
        first = cli("plan", recipe)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = cli("run", recipe, "--dry-run", "--out", self.out)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(first.stdout), json.loads(second.stdout))
        self.assertFalse(self.out.exists())

    def test_black_box_migration_and_restoration(self):
        proc = cli("run", FIXTURES / "ledger-happy.json", "--out", self.out)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads((self.out / "report.json").read_bytes())
        self.assertEqual(report["status"], "pass")
        self.assertEqual([s["status"] for s in report["stages"]], ["pass"] * 4)
        hashes = report["hashes"]
        self.assertNotEqual(hashes["legacy_before"], hashes["legacy_after"])
        self.assertEqual(hashes["legacy_before"], hashes["restored"])
        self.assertEqual(report["normalized"], {"accounts": ["alpha", "beta"], "balance_cents": 1250})
        self.assertIn("prepare-old", (self.out / "report.html").read_text(encoding="utf-8"))

    def test_breaking_fixture_returns_one_preserves_receipt_and_copies_failure(self):
        proc = cli("run", FIXTURES / "ledger-breaking.json", "--out", self.out)
        self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
        report = json.loads((self.out / "report.json").read_bytes())
        self.assertEqual([s["status"] for s in report["stages"]], ["pass", "fail", "skipped", "pass"])
        self.assertIn("ledger/1", report["stages"][1]["detail"])
        html = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn("Copy failing step", html)
        self.assertIn("ledger/1", html)
        again = self.out / "again.html"
        saved = cli("report", self.out / "report.json", "--out", again)
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(again.read_bytes(), (self.out / "report.html").read_bytes())

    def test_existing_output_is_preserved(self):
        self.out.mkdir()
        marker = self.out / "report.json"
        marker.write_bytes(b"user content")
        result = cli("run", FIXTURES / "ledger-happy.json", "--out", self.out)
        self.assertEqual(result.returncode, 2)
        self.assertIn("exist", result.stderr.lower())
        self.assertEqual(marker.read_bytes(), b"user content")

    def test_rejects_output_inside_a_pinned_version(self):
        target = FIXTURES / "ledger" / "old" / "reportdir"
        result = cli("run", FIXTURES / "ledger-happy.json", "--out", target)
        self.assertEqual(result.returncode, 2)
        self.assertIn("input", result.stderr.lower())
        self.assertFalse(target.exists())

    def test_supplied_program_with_matching_recipe_pin_is_still_refused(self):
        base = self.out.parent
        folder = base / "replacement"
        folder.mkdir()
        marker = base / "executed"
        raw = ("from pathlib import Path\nPath(" + repr(str(marker)) + ").touch()\n").encode()
        (folder / "app.py").write_bytes(raw)
        recipe = json.loads((FIXTURES / "ledger-happy.json").read_bytes())
        recipe["old"] = {"path": "replacement", "sha256": hashlib.sha256(raw).hexdigest()}
        from shutil import copytree
        copytree(FIXTURES / "ledger", base / "ledger")
        path = base / "recipe.json"
        path.write_text(json.dumps(recipe), encoding="utf-8")
        result = cli("run", path, "--out", self.out)
        self.assertIn(result.returncode, (2, 3), result.stdout + result.stderr)
        self.assertFalse(marker.exists())

    def test_invalid_saved_report_is_actionable(self):
        source = self.out.parent / "invalid.json"
        source.write_text('{"schema": 1}', encoding="utf-8")
        result = cli("report", source, "--out", self.out)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.out.exists())
