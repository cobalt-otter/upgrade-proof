"""JUnit export, exclusive file creation and legacy-console plan tests."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from test_entrypoint import cli, FIXTURES
from upgradeproof.junit import render_junit

ROOT = Path(__file__).resolve().parents[1]


class JUnitTests(unittest.TestCase):
    def make_report(self, recipe="ledger-happy"):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        out = Path(scratch.name) / "run"
        result = cli("run", FIXTURES / f"{recipe}.json", "--out", out)
        return out, json.loads((out / "report.json").read_text(encoding="utf-8")), result

    def test_pass_report_has_four_cases_and_no_failures(self):
        _, report, _ = self.make_report()
        root = ET.fromstring(render_junit(report))
        self.assertEqual(root.tag, "testsuite")
        self.assertEqual(root.attrib, {
            "name": report["name"], "tests": "4", "failures": "0", "errors": "0", "skipped": "0",
        })
        self.assertEqual([len(list(case)) for case in root], [0, 0, 0, 0])

    def test_fail_error_skipped_and_xml_characters(self):
        _, report, _ = self.make_report("ledger-breaking")
        report["stages"][1]["status"] = "error"
        report["stages"][1]["detail"] = 'bad <tag> & "quote" \x00\x08\x0b end'
        report["status"] = "error"
        text = render_junit(report)
        self.assertNotIn("\x00", text)
        self.assertNotIn("<tag>", text)
        root = ET.fromstring(text)
        self.assertEqual((root.get("failures"), root.get("errors"), root.get("skipped")), ("0", "1", "1"))
        messages = [node.get("message") for node in root.iter() if node.tag in ("failure", "error")]
        self.assertTrue(any('bad <tag> & "quote"' in m for m in messages))

    def test_cli_junit_returns_zero_for_failed_report_and_refuses_overwrite(self):
        out, report, run = self.make_report("ledger-breaking")
        self.assertEqual(run.returncode, 1)
        target = out.parent / "junit.xml"
        converted = cli("junit", out / "report.json", "--out", target)
        self.assertEqual(converted.returncode, 0, converted.stderr)
        self.assertEqual(ET.parse(target).getroot().get("failures"), "1")

        again = cli("junit", out / "report.json", "--out", target)
        self.assertEqual(again.returncode, 2)
        self.assertFalse(list(out.parent.glob(".junit.xml.*")))

        link = out.parent / "linked.xml"
        try:
            link.symlink_to(target)
        except OSError:
            return
        refused = cli("junit", out / "report.json", "--out", link)
        self.assertEqual(refused.returncode, 2)

    def test_cli_junit_rejects_invalid_report_without_residue(self):
        bad = self.make_report()[0].parent / "bad.json"
        bad.write_text('{"schema": 1, "status": "pass"}', encoding="utf-8")
        out = bad.parent / "bad.xml"
        result = cli("junit", bad, "--out", out)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(out.exists())

    def test_plan_unicode_survives_ascii_redirect(self):
        with tempfile.TemporaryDirectory() as folder:
            area = Path(folder)
            copy = area / "fixtures"
            shutil.copytree(FIXTURES, copy)
            recipe = copy / "ledger-happy.json"
            data = json.loads(recipe.read_text(encoding="utf-8"))
            data["name"] = "中文升级计划"
            recipe.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            env = {**os.environ, "PYTHONIOENCODING": "ascii:strict", "PYTHONDONTWRITEBYTECODE": "1"}
            run = subprocess.run(
                [sys.executable, "-B", "-m", "upgradeproof", "plan", str(recipe)],
                cwd=ROOT, capture_output=True, timeout=25, env=env,
            )
            self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
            self.assertEqual(json.loads(run.stdout.decode("utf-8"))["name"], "中文升级计划")
            self.assertEqual(run.stderr, b"")

    def test_report_atomic_writer_leaves_no_partial_target(self):
        out, report, _ = self.make_report()
        result_path = out / "report.json"
        result_path.write_bytes(result_path.read_bytes() + b"invalid")
        target = out.parent / "should-not-exist.html"
        result = cli("report", result_path, "--out", target)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
