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

    def test_ledger_report_shows_account_level_evidence(self):
        with tempfile.TemporaryDirectory() as scratch:
            area = Path(scratch)
            result = cli("run", FIXTURES / "ledger-happy.json", "--out", area / "out")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads((area / "out" / "report.json").read_bytes())
            document = (area / "out" / "report.html").read_text(encoding="utf-8")
            self.assertIn("Account balances", document)
            self.assertIn("<td>950</td><td>950</td>", document)
            self.assertIn("<td>300</td><td>300</td>", document)

            incomplete = dict(data)
            incomplete.pop("recipe_sha256")
            incomplete["source_hashes_after"] = dict(data["source_hashes_after"])
            incomplete["source_hashes_after"].pop("recipe")
            self.assertIn("Review required", render(incomplete))

            # Earlier schema-1 reports contain only aggregate ledger evidence.
            data.pop("account_balances", None)
            data["stages"][1].pop("semantic_source", None)
            saved = area / "old.json"
            saved.write_text(json.dumps(data), encoding="utf-8")
            historical = area / "historical.html"
            replay = cli("report", saved, "--out", historical)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertIn("Review required", historical.read_text(encoding="utf-8"))

            # The candidate marker alone does not establish account preservation.
            data["stages"][1]["semantic_source"] = "staged-artifact"
            self.assertIn("Review required", render(data))
            data["account_balances"] = {"before": {"alpha": 950}, "after": {"alpha": 300}}
            self.assertIn("Review required", render(data))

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
