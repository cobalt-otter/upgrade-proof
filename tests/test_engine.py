import copy
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from upgradeproof import engine


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _slow_run_new(stage, *args):
    if stage == "run-new":
        time.sleep(60)
    else:
        engine._worker(stage, *args)


def _replace_run_new(stage, adapter, profile, source, artifact, receipt, limit):
    engine._worker(stage, adapter, profile, source, artifact, receipt, limit)
    if stage == "run-new" and artifact.is_file():
        artifact.write_bytes(b"synthetic changed artifact\n")


class EngineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.recipe_path = self.root / "recipe.json"
        self.seed = b'{"files":{"report.txt":"synthetic\\n"}}'
        (self.root / "seed.json").write_bytes(self.seed)
        self.old = {
            "profile_version": 1,
            "format": "zip-metadata-v1",
            "prepare": "fixture",
            "rules": {
                "version": 1,
                "requiredFiles": ["report.txt"],
                "allowedExtensions": [".txt"],
                "maxFileBytes": 1024,
                "maxZipBytes": 4096,
                "topLevel": "root",
            },
        }
        self.new = copy.deepcopy(self.old)
        del self.new["prepare"]
        self.recipe = {
            "schema": 1,
            "name": "Synthetic SubmitCheck fixture",
            "evidence": "backward-compatibility fixture",
            "adapter": "submitcheck",
            "old": self._pin_profile("old", self.old),
            "new": self._pin_profile("new", self.new),
            "seed": {"path": "seed.json", "sha256": _sha(self.seed), "synthetic": True},
            "operations": ["prepare-old", "run-new", "assert", "rollback"],
            "expect": {
                "files": [{"path": "report.txt", "bytes": 10}],
                "content": "unchecked",
            },
            "limits": {"timeout_ms": 5000, "max_bytes": 8192},
        }
        self._write_recipe()

    def _pin_profile(self, role, profile):
        folder = self.root / role
        folder.mkdir(exist_ok=True)
        data = json.dumps(profile).encode("utf-8")
        (folder / "profile.json").write_bytes(data)
        return {"path": role, "sha256": _sha(data)}

    def _write_recipe(self):
        self.recipe_path.write_text(json.dumps(self.recipe), encoding="utf-8")

    def _input_bytes(self):
        return {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def test_plan_accepts_pinned_inputs_without_executing_an_adapter(self):
        self.recipe["adapter"] = "future-adapter"
        self._write_recipe()
        result = engine.plan(self.recipe_path)
        self.assertEqual(result["inputs"]["seed"]["sha256"], _sha(self.seed))
        self.assertEqual(result["operations"], self.recipe["operations"])

    def test_run_normalizes_the_staged_candidate_artifact(self):
        report = engine.run(self.recipe_path)
        self.assertEqual(report["status"], "pass", report["stages"])
        self.assertEqual(report["normalized"], self.recipe["expect"])
        self.assertEqual(report["stages"][1].get("semantic_source"), "staged-artifact")
        hashes = report["hashes"]
        self.assertEqual(hashes["restored"], hashes["legacy_before"])
        self.assertNotEqual(hashes["legacy_after"], hashes["legacy_before"])

    def test_run_requires_artifact_to_match_worker_receipt(self):
        before = self._input_bytes()
        with patch.object(engine, "_worker", _replace_run_new):
            report = engine.run(self.recipe_path)
        self.assertEqual(report["status"], "error", report["stages"])
        self.assertEqual(
            [stage["status"] for stage in report["stages"]],
            ["pass", "error", "skipped", "pass"],
        )
        self.assertIn("SHA-256", report["stages"][1]["detail"])
        self.assertIsNone(report["normalized"])
        self.assertEqual(report["hashes"]["restored"], report["hashes"]["legacy_before"])
        self.assertEqual(self._input_bytes(), before)

    def test_incompatible_new_profile_still_rolls_back(self):
        self.new["rules"]["requiredFiles"].append("declaration.txt")
        self.recipe["new"] = self._pin_profile("new", self.new)
        self._write_recipe()
        report = engine.run(self.recipe_path)
        self.assertEqual(report["status"], "fail", report["stages"])
        self.assertEqual(
            [step["status"] for step in report["stages"]],
            ["pass", "fail", "skipped", "pass"],
        )
        self.assertIn("declaration.txt", report["stages"][1]["detail"])
        self.assertEqual(report["hashes"]["restored"], report["hashes"]["legacy_before"])

    def test_unknown_adapter_yields_unsupported_and_verified_empty_rollback(self):
        self.recipe["adapter"] = "future-adapter"
        self._write_recipe()
        report = engine.run(self.recipe_path)
        self.assertEqual(report["status"], "unsupported", report["stages"])
        self.assertEqual(
            [step["status"] for step in report["stages"]],
            ["unsupported", "skipped", "skipped", "pass"],
        )

    def test_hung_run_new_hits_deadline_and_rolls_back(self):
        self.recipe["limits"]["timeout_ms"] = 1500
        self._write_recipe()
        with patch.object(engine, "_worker", _slow_run_new):
            report = engine.run(self.recipe_path)
        self.assertEqual(report["status"], "error", report["stages"])
        self.assertEqual(
            [step["status"] for step in report["stages"]],
            ["pass", "error", "skipped", "pass"],
        )
        self.assertIn("1500 ms", report["stages"][1]["detail"])
        self.assertEqual(report["hashes"]["restored"], report["hashes"]["legacy_before"])

    def test_exact_assertion_mismatch_has_failure_location(self):
        self.recipe["expect"]["files"][0]["bytes"] = 999
        self._write_recipe()
        report = engine.run(self.recipe_path)
        self.assertEqual(report["status"], "fail", report["stages"])
        self.assertIn("/files/0/bytes", report["stages"][2]["detail"])
        self.assertEqual(report["stages"][3]["status"], "pass")

    def test_detects_tampered_seed_before_running(self):
        (self.root / "seed.json").write_bytes(self.seed + b" ")
        with self.assertRaisesRegex(engine.RecipeError, "SHA-256"):
            engine.plan(self.recipe_path)

    def test_rejects_nonportable_or_traversing_paths(self):
        for path in ("../seed.json", "old/../seed.json", "C:/seed.json", "seed\\.json"):
            with self.subTest(path=path):
                self.recipe["seed"]["path"] = path
                self._write_recipe()
                with self.assertRaises(engine.RecipeError):
                    engine.plan(self.recipe_path)

    def test_rejects_symlink_even_when_target_is_pinned(self):
        alias = self.root / "alias.json"
        try:
            alias.symlink_to("seed.json")
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"Symbolic link creation unavailable: {exc}")
        self.recipe["seed"]["path"] = alias.name
        self._write_recipe()
        with self.assertRaisesRegex(engine.RecipeError, "symbolic link"):
            engine.plan(self.recipe_path)

    def test_rejects_unpinned_file_in_version_directory(self):
        (self.root / "old" / "extra.txt").write_bytes(b"unused")
        with self.assertRaisesRegex(engine.RecipeError, "profile.json"):
            engine.plan(self.recipe_path)

    def test_rejects_duplicate_json_keys(self):
        self.recipe_path.write_text('{"schema":1,"schema":2}', encoding="utf-8")
        with self.assertRaisesRegex(engine.RecipeError, "Duplicate JSON key"):
            engine.plan(self.recipe_path)

    def test_rejects_byte_limit_before_reading_large_artifact(self):
        self.recipe["limits"]["max_bytes"] = 32
        self._write_recipe()
        with self.assertRaisesRegex(engine.RecipeError, "32-byte"):
            engine.plan(self.recipe_path)
