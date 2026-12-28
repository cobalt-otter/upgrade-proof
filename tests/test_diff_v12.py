"""Round 2 tests for structural semantic differences in HTML reports."""
import copy
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from test_entrypoint import cli, FIXTURES
from upgradeproof.diff import diff_json
from upgradeproof.reporting import render


class SemanticDiffTests(unittest.TestCase):
    def happy_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            run = cli("run", FIXTURES / "ledger-happy.json", "--out", out)
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads((out / "report.json").read_text(encoding="utf-8"))

    def test_diff_distinguishes_bool_from_int_and_handles_lists(self):
        diff = diff_json({"a": True, "b": [1, 2]}, {"a": 1, "b": [1, 3, 4]})
        kinds = [(i["path"], i["kind"]) for i in diff["items"]]
        self.assertIn(("$['a']", "changed"), kinds)
        self.assertIn(("$['b'][1]", "changed"), kinds)
        self.assertIn(("$['b'][2]", "extra"), kinds)

    def test_html_diff_only_on_failed_assert_and_escaped(self):
        base = self.happy_report()
        clean_html = render(base)
        self.assertNotIn("Semantic differences", clean_html)

        failing = copy.deepcopy(base)
        failing["status"] = "fail"
        failing["stages"][2].update(status="fail", detail="Semantic mismatch")
        failing["normalized"] = {"accounts": ["<script>"], "balance_cents": 999}
        failing["expect"] = {"accounts": ["alpha"], "balance_cents": 1250}
        text = render(failing)
        self.assertIn("Semantic differences", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertEqual(text.count("<script>"), 1)

    def test_truncation_flag_bounded(self):
        result = diff_json({f"k{i}": i for i in range(30)}, {f"k{i}": i + 1 for i in range(30)},
                           max_items=5)
        self.assertEqual(len(result["items"]), 5)
        self.assertTrue(result["truncated"])


if __name__ == "__main__":
    unittest.main()
