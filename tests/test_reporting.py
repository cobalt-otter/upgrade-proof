import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
from shutil import copytree
import tempfile
import unittest

from test_entrypoint import cli, FIXTURES
from upgradeproof.reporting import render


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nodes = []

    def handle_starttag(self, tag, attrs):
        self.nodes.append((tag, dict(attrs)))


class ReportingTests(unittest.TestCase):
    def test_report_rejects_pass_when_the_candidate_failed(self):
        with tempfile.TemporaryDirectory() as scratch:
            area = Path(scratch)
            result = cli("run", FIXTURES / "ledger-breaking.json", "--out", area / "run")
            self.assertEqual(result.returncode, 1, result.stderr)
            saved = area / "run" / "report.json"
            data = json.loads(saved.read_bytes())
            data["status"] = "pass"
            saved.write_text(json.dumps(data), encoding="utf-8")
            output = area / "regenerated.html"
            result = cli("report", saved, "--out", output)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("status", result.stderr)
            self.assertFalse(output.exists())

    def test_rollback_error_overrides_an_earlier_failure(self):
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch) / "run"
            result = cli("run", FIXTURES / "ledger-breaking.json", "--out", out)
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads((out / "report.json").read_bytes())
            data["stages"][-1].update(status="error", detail="Restoration failed")
            with self.assertRaisesRegex(ValueError, "status"):
                render(data)
            data["status"] = "error"
            self.assertIn("Restoration failed", render(data))

    def test_skipped_assertion_cannot_pass(self):
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch) / "run"
            result = cli("run", FIXTURES / "ledger-happy.json", "--out", out)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads((out / "report.json").read_bytes())
            data["stages"][2]["status"] = "skipped"
            with self.assertRaisesRegex(ValueError, "assert"):
                render(data)

    def test_report_escapes_dynamic_fields_and_repeats_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as scratch:
            area = Path(scratch)
            reports = []
            for dest in ("one", "two"):
                outcome = cli("run", FIXTURES / "ledger-happy.json", "--out", area / dest)
                self.assertEqual(outcome.returncode, 0, outcome.stderr)
                reports.append((area / dest / "report.json").read_bytes())
            self.assertEqual(*reports)
            data = json.loads(reports[0])
            data["name"] = 'quoted <example> & "sample"'
            document = render(data)
            parser = Elements()
            parser.feed(document)
            self.assertIn("&lt;example&gt;", document)
            self.assertNotIn(("example", {}), parser.nodes)
            self.assertEqual([tag for tag, attrs in parser.nodes if tag == "script"], ["script"])
            self.assertFalse(any("src" in attrs or "href" in attrs for _, attrs in parser.nodes))
            self.assertIn("default-src 'none'", document)

    def test_unsupported_has_distinct_cli_status_and_verified_source_hashes(self):
        with tempfile.TemporaryDirectory() as scratch:
            area = Path(scratch)
            copytree(FIXTURES, area / "fixtures")
            recipe = area / "fixtures" / "submitcheck-archive.json"
            spec = json.loads(recipe.read_bytes())
            spec["adapter"] = "unknown-format"
            recipe.write_text(json.dumps(spec), encoding="utf-8")
            result = cli("run", recipe, "--out", area / "out")
            self.assertEqual(result.returncode, 3, result.stderr)
            report = json.loads((area / "out" / "report.json").read_bytes())
            self.assertEqual(report["status"], "unsupported")
            self.assertTrue(report["source_unchanged"])
            self.assertEqual(report["source_hashes_after"]["recipe"], hashlib.sha256(recipe.read_bytes()).hexdigest())

    def test_historical_source_and_candidate_are_labeled_as_data_profiles(self):
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch) / "results"
            result = cli("run", FIXTURES / "submitcheck-archive.json", "--out", out)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((out / "report.json").read_bytes())
            self.assertIn("baseline profile", report["stages"][0]["detail"])
            self.assertIn("candidate data profile", report["stages"][1]["detail"])
            html = (out / "report.html").read_text(encoding="utf-8")
            self.assertIn("1,548 bytes", html)
