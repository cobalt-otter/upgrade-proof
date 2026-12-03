import hashlib
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_entrypoint import FIXTURES, cli
from upgradeproof import engine, fixture_runner


def _legacy(entries):
    return json.dumps({"format": "ledger/1", "entries": entries}).encode("utf-8")


def _candidate(accounts):
    return json.dumps({"format": "ledger/2", "accounts": accounts}).encode("utf-8")


class LedgerBalanceTests(unittest.TestCase):
    def test_cli_checks_each_account_for_legacy_aggregate_recipe(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            copytree(FIXTURES / "ledger", root / "ledger")
            seed = json.dumps({
                "kind": "synthetic-ledger",
                "entries": [["moss", 100], ["birch", 0], ["moss", -40], ["reed", -15]],
            }).encode("utf-8")
            (root / "ledger" / "seed.json").write_bytes(seed)
            recipe = json.loads((FIXTURES / "ledger-happy.json").read_bytes())
            recipe["seed"]["sha256"] = hashlib.sha256(seed).hexdigest()
            recipe["expect"] = {"accounts": ["birch", "moss", "reed"], "balance_cents": 45}
            recipe_path = root / "recipe.json"
            recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
            output = root / "output"

            result = cli("run", recipe_path, "--out", output)

            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads((output / "report.json").read_bytes())
            self.assertEqual(report["normalized"], recipe["expect"])
            balances = {"birch": 0, "moss": 60, "reed": -15}
            self.assertEqual(report.get("account_balances"), {"before": balances, "after": balances})
            self.assertEqual([stage["status"] for stage in report["stages"]], ["pass"] * 4)

    def test_detects_account_drift_when_the_total_matches(self):
        observed, differing_account = fixture_runner.compare_balances(
            _legacy([["birch", 20], ["moss", 40]]),
            _candidate({"birch": 30, "moss": 30}),
        )
        self.assertEqual(differing_account, "birch")
        self.assertEqual(observed["before"], {"birch": 20, "moss": 40})
        self.assertEqual(observed["after"], {"birch": 30, "moss": 30})

    def test_engine_fails_assert_when_account_balances_drift(self):
        legacy = _legacy([["beta", 300], ["alpha", 1000], ["alpha", -50]])
        candidate = _candidate({"alpha": 900, "beta": 350})
        with patch.object(engine, "_invoke", side_effect=(legacy, candidate)):
            report = engine.run(FIXTURES / "ledger-happy.json")

        self.assertEqual(report["status"], "fail", report["stages"])
        self.assertEqual(
            [stage["status"] for stage in report["stages"]], ["pass", "pass", "fail", "pass"],
        )
        self.assertIn("/account_balances/after/alpha", report["stages"][2]["detail"])
        self.assertEqual(report["normalized"], report["expect"])
        self.assertEqual(report["account_balances"], {
            "before": {"alpha": 950, "beta": 300},
            "after": {"alpha": 900, "beta": 350},
        })
        self.assertEqual(report["hashes"]["restored"], report["hashes"]["legacy_before"])
        self.assertTrue(report["source_unchanged"])

    def test_detects_a_missing_zero_balance_account(self):
        _, differing_account = fixture_runner.compare_balances(
            _legacy([["birch", 0], ["moss", 40]]),
            _candidate({"moss": 40}),
        )
        self.assertEqual(differing_account, "birch")

    def test_requires_integer_cent_balances_for_verification(self):
        with self.assertRaisesRegex(fixture_runner.LedgerProofUnavailable, "integer cents"):
            fixture_runner.compare_balances(
                _legacy([["birch", 1]]),
                _candidate({"birch": True}),
            )
