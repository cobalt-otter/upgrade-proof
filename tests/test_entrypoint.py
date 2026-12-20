import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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

    def test_build_with_unicode_filename_and_legacy_redirect(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "离线 工具.pyz"
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools/build_zipapp.py"), str(app)],
                cwd=folder, capture_output=True, timeout=15,
                env={**os.environ, "PYTHONIOENCODING": "cp1252:strict"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(app.is_file())
            self.assertEqual(result.stdout.decode("utf-8").splitlines(), [str(app)])

    def test_portable_build_reports_unusable_output_without_overwriting(self):
        existing = self.out.parent / "旧 包.pyz"
        existing.write_bytes(b"keep")
        missing = self.out.parent / "未创建"
        cases = [(existing, b"already exists"), (missing / "tool.pyz", b"parent"),
                 (existing / "tool.pyz", b"parent")]
        if os.name == "posix" and os.geteuid() != 0:
            locked = self.out.parent / "只读 目录"
            locked.mkdir()
            self.addCleanup(locked.chmod, 0o700)
            locked.chmod(0o555)
            if not os.access(locked, os.W_OK):
                cases.append((locked / "tool.pyz", b"writable"))
        for path, reason in cases:
            with self.subTest(path=path):
                result = subprocess.run(
                    [sys.executable, str(ROOT / "tools/build_zipapp.py"), str(path)],
                    cwd=self.out.parent, capture_output=True, timeout=15,
                    env={**os.environ, "PYTHONIOENCODING": "ascii:strict"},
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason, result.stderr.lower())
                self.assertNotIn(b"Traceback", result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(existing.read_bytes(), b"keep")
                self.assertFalse(missing.exists())

    def test_limited_stdout_encoding_does_not_change_saved_results(self):
        examples = self.out.parent / "示例"
        with patch.dict(os.environ, {"PYTHONIOENCODING": "ascii:strict"}):
            exported = cli("examples", examples)
            self.assertTrue((examples / "ledger-happy.json").is_file())
            self.assertEqual(exported.returncode, 0, exported.stderr)
            for recipe, code in (("ledger-happy", 0), ("ledger-breaking", 1)):
                with self.subTest(recipe=recipe):
                    out = self.out.parent / ("报告-" + recipe)
                    result = cli("run", examples / (recipe + ".json"), "--out", out)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertIn("report.html", result.stdout)
                    regenerated = out / "副本.html"
                    saved = cli("report", out / "report.json", "--out", regenerated)
                    self.assertEqual(saved.returncode, 0, saved.stderr)
                    self.assertEqual(regenerated.read_bytes(), (out / "report.html").read_bytes())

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

    def test_output_directory_checks_pinned_versions_by_filesystem_identity(self):
        for role in ("old", "new"):
            with self.subTest(role=role):
                examples = self.out.parent / role
                self.assertEqual(cli("examples", examples).returncode, 0)
                recipe = examples / "ledger-happy.json"
                version = examples / "ledger" / role
                alternate = version.with_name(role.upper())
                alternate.mkdir(exist_ok=True)
                same = alternate.samefile(version)
                output = alternate / "results"
                result = cli("run", recipe, "--out", output)
                self.assertEqual(result.returncode, 2 if same else 0, result.stderr)
                self.assertEqual(output.exists(), not same)
                self.assertEqual(cli("plan", recipe).returncode, 0)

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
