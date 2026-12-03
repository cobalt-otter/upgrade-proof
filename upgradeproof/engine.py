"""Validate and run pinned, offline upgrade recipes."""

import hashlib
import json
import math
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import fixture_runner
from .adapters import Unsupported, open_artifact, prepare

OPERATIONS = ("prepare-old", "run-new", "assert", "rollback")
MAX_JSON_BYTES = 64 * 1024
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
MAX_TIMEOUT_MS = 60_000
MAX_DETAIL_CHARS = 1024
_PIN = re.compile(r"[0-9a-f]{64}\Z")
_ADAPTER = re.compile(r"[a-z][a-z0-9-]{0,63}\Z")
_WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])\Z")


class RecipeError(ValueError):
    """The recipe or a pinned input could not be validated."""


class _StageProblem(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


@dataclass(frozen=True)
class _Inputs:
    description: dict
    sources: dict
    old_profile: dict
    new_profile: dict
    seed: bytes


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key[:80]!r}")
        result[key] = value
    return result


def _check_json(value, depth=0):
    if depth > 20:
        raise ValueError("JSON nesting exceeds 20 levels")
    if type(value) is dict:
        for key, child in value.items():
            if type(key) is not str:
                raise ValueError("JSON object keys must be strings")
            key.encode("utf-8")
            _check_json(child, depth + 1)
    elif type(value) is list:
        for child in value:
            _check_json(child, depth + 1)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError("JSON numbers must be finite")
    elif type(value) is int:
        if abs(value) > 2 ** 53 - 1:
            raise ValueError("JSON integer exceeds the interoperable integer range")
    elif value is not None and type(value) is not bool:
        raise ValueError("Expected JSON data")


def _json_bytes(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def _json_object(data, label):
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
        _check_json(value)
    except (ValueError, RecursionError) as exc:
        raise RecipeError(f"{label}: {exc}") from None
    if type(value) is not dict:
        raise RecipeError(f"{label}: expected a JSON object")
    return value


def _object_keys(value, required, label):
    if type(value) is not dict:
        raise RecipeError(f"{label}: expected a JSON object")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required)
    if missing:
        raise RecipeError(f"{label}: missing {', '.join(sorted(missing))}")
    if extra:
        raise RecipeError(f"{label}: unexpected field {min(extra)[:80]!r}")


def _file_error(exc):
    return exc.strerror or type(exc).__name__


def _checked_stat(path, label):
    try:
        info = path.lstat()
    except OSError as exc:
        raise RecipeError(f"{label}: {_file_error(exc)}") from None
    reparse = getattr(info, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
    )
    if stat.S_ISLNK(info.st_mode) or reparse:
        raise RecipeError(f"{label}: symbolic link or reparse point is unsupported")
    return info


def _read_regular(path, limit, label):
    info = _checked_stat(path, label)
    if not stat.S_ISREG(info.st_mode):
        raise RecipeError(f"{label}: expected a regular file")
    if info.st_size > limit:
        raise RecipeError(f"{label}: exceeds the {limit}-byte limit")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                raise RecipeError(f"{label}: file changed while opening it")
            data = handle.read(limit + 1)
    except OSError as exc:
        raise RecipeError(f"{label}: {_file_error(exc)}") from None
    if len(data) > limit:
        raise RecipeError(f"{label}: exceeds the {limit}-byte limit")
    return data


def _relative_path(root, value, label):
    if type(value) is not str or not value or len(value.encode("utf-8")) > 1024:
        raise RecipeError(f"{label}: expected a portable relative path")
    parts = value.split("/")
    for part in parts:
        if (
            not part or part in (".", "..") or part.endswith((".", " "))
            or len(part.encode("utf-8")) > 255
            or any(character in '<>:"\\|?*' or ord(character) < 32 or ord(character) == 127
                   for character in part)
            or _WINDOWS_DEVICE.fullmatch(part.split(".", 1)[0].rstrip().upper())
        ):
            raise RecipeError(f"{label}: unsafe relative path {value[:100]!r}")
    path = root
    for part in parts:
        path = path / part
        _checked_stat(path, label)
    return path


def _version_file(path, filename, label):
    if not stat.S_ISDIR(_checked_stat(path, label).st_mode):
        raise RecipeError(f"{label}: expected a version directory")
    try:
        with os.scandir(path) as entries:
            item = next(entries, None)
            if item is None or item.name != filename or next(entries, None) is not None:
                raise RecipeError(f"{label}: directory must contain only {filename}")
    except OSError as exc:
        raise RecipeError(f"{label}: {_file_error(exc)}") from None
    return path / filename


def _pin_file(path, limit, digest, label):
    data = _read_regular(path, limit, label)
    actual = _sha(data)
    if actual != digest:
        raise RecipeError(f"{label}: SHA-256 mismatch (expected {digest}, got {actual})")
    return data


def _read_profile(adapter, data, label):
    if adapter == "fixture-ledger":
        from .fixture_runner import approved_profile

        try:
            return approved_profile(data)
        except ValueError as exc:
            raise RecipeError(f"{label}: {exc}") from None
    return _json_object(data, label)


def _load(recipe_path):
    path = Path(recipe_path).absolute()
    try:
        root = path.parent.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise RecipeError(f"recipe directory: {exc}") from None
    path = root / path.name
    raw_recipe = _read_regular(path, MAX_JSON_BYTES, "recipe")
    recipe = _json_object(raw_recipe, "recipe")
    _object_keys(
        recipe,
        ("schema", "name", "evidence", "adapter", "old", "new", "seed",
         "operations", "expect", "limits"),
        "recipe",
    )
    if type(recipe["schema"]) is not int or recipe["schema"] != 1:
        raise RecipeError("recipe.schema: supported version is integer 1")
    for key, cap in (("name", 120), ("evidence", 240)):
        value = recipe[key]
        if type(value) is not str or not value.strip() or len(value) > cap:
            raise RecipeError(f"recipe.{key}: expected 1 to {cap} characters")
    adapter = recipe["adapter"]
    if type(adapter) is not str or not _ADAPTER.fullmatch(adapter):
        raise RecipeError("recipe.adapter: expected a lowercase adapter identifier")
    if recipe["operations"] != list(OPERATIONS):
        raise RecipeError(f"recipe.operations: expected {', '.join(OPERATIONS)} in order")
    if type(recipe["expect"]) is not dict:
        raise RecipeError("recipe.expect: expected a normalized JSON object")
    limits = recipe["limits"]
    _object_keys(limits, ("timeout_ms", "max_bytes"), "recipe.limits")
    for key, cap in (("timeout_ms", MAX_TIMEOUT_MS), ("max_bytes", MAX_ARTIFACT_BYTES)):
        value = limits[key]
        if type(value) is not int or not 1 <= value <= cap:
            raise RecipeError(f"recipe.limits.{key}: expected an integer from 1 to {cap}")

    recipe_digest = _sha(raw_recipe)
    sources = {"recipe": (path, recipe_digest, MAX_JSON_BYTES)}
    refs = {}
    data_by_role = {}
    filename = "app.py" if adapter == "fixture-ledger" else "profile.json"
    for role in ("old", "new", "seed"):
        ref = recipe[role]
        required = ("path", "sha256", "synthetic") if role == "seed" else ("path", "sha256")
        _object_keys(ref, required, f"recipe.{role}")
        if role == "seed" and ref["synthetic"] is not True:
            raise RecipeError("recipe.seed.synthetic must be true for a controlled synthetic input")
        digest = ref["sha256"]
        if type(digest) is not str or not _PIN.fullmatch(digest):
            raise RecipeError(f"recipe.{role}.sha256: expected 64 lowercase hexadecimal characters")
        source = _relative_path(root, ref["path"], role)
        label = f"{role} ({ref['path']})"
        limit = limits["max_bytes"]
        if role != "seed":
            source = _version_file(source, filename, label)
            limit = min(limit, MAX_JSON_BYTES)
        data = _pin_file(source, limit, digest, label)
        sources[role] = (source, digest, limit)
        refs[role] = {**ref, "file": source.relative_to(root).as_posix()}
        data_by_role[role] = data if role == "seed" else _read_profile(adapter, data, label)

    description = {
        "schema": 1,
        "name": recipe["name"],
        "evidence": recipe["evidence"],
        "adapter": adapter,
        "recipe_sha256": recipe_digest,
        "inputs": refs,
        "operations": list(OPERATIONS),
        "limits": limits,
        "expect": recipe["expect"],
    }
    return _Inputs(description, sources, data_by_role["old"], data_by_role["new"],
                   data_by_role["seed"])


def plan(recipe_path: Path) -> dict:
    """Validate inputs and describe the staged job without running an adapter."""
    return _load(recipe_path).description


def _detail(value):
    rendered = str(value).encode("utf-8", errors="replace").decode("utf-8")
    if len(rendered) > MAX_DETAIL_CHARS:
        return rendered[:MAX_DETAIL_CHARS - 1] + "…"
    return rendered


def _exception_detail(exc):
    if isinstance(exc, OSError):
        return _file_error(exc)
    return f"{type(exc).__name__}: {exc}"


def _adapter_output(stage, adapter, profile, data, limit):
    try:
        if stage == "prepare-old":
            artifact = prepare(adapter, profile, data)
        else:
            artifact, _ = open_artifact(adapter, profile, data)
    except Unsupported as exc:
        raise _StageProblem("unsupported", str(exc)) from None
    except fixture_runner.LedgerProofUnavailable as exc:
        raise _StageProblem("unsupported", f"Review required: {exc}") from None
    except ValueError as exc:
        raise _StageProblem("fail", str(exc)) from None
    if type(artifact) is not bytes:
        raise _StageProblem("error", "Adapter returned an invalid artifact")
    if len(artifact) > limit:
        raise _StageProblem("error", f"Adapter artifact exceeds the {limit}-byte limit")
    return artifact


def _candidate_semantics(adapter, candidate_bytes):
    try:
        if adapter == "fixture-ledger":
            normalized = fixture_runner.normalize(candidate_bytes)
        else:
            normalized = _json_object(candidate_bytes, "candidate snapshot")
        _check_json(normalized, depth=1)
        if len(_json_bytes(normalized)) > MAX_JSON_BYTES:
            raise ValueError(f"Normalized output exceeds the {MAX_JSON_BYTES}-byte limit")
        return normalized
    except fixture_runner.LedgerProofUnavailable as exc:
        raise _StageProblem("unsupported", f"Review required: {exc}") from None
    except ValueError as exc:
        raise _StageProblem("error", f"Review required: {exc}") from None


def _worker(stage, adapter, profile, source, artifact, receipt, limit):
    try:
        data = _read_regular(source, limit, "staged input")
        output = _adapter_output(stage, adapter, profile, data, limit)
        artifact.write_bytes(output)
        outcome = {"status": "pass", "artifact_sha256": _sha(output)}
    except _StageProblem as exc:
        outcome = {"status": exc.status, "detail": _detail(exc)}
    except Exception as exc:
        outcome = {"status": "error", "detail": _detail(_exception_detail(exc))}
    receipt.write_bytes(_json_bytes(outcome))


def _timeout(timeout_ms):
    return _StageProblem("error", f"Operation exceeded the {timeout_ms} ms timeout")


def _require_time(deadline, timeout_ms):
    if time.monotonic() >= deadline:
        raise _timeout(timeout_ms)


def _invoke(stage, adapter, profile, source, deadline, timeout_ms, limit):
    _require_time(deadline, timeout_ms)
    if adapter == "fixture-ledger":
        # The approved fixture wrapper owns and reaps its only subprocess.
        data = _read_regular(source, limit, "staged input")
        _require_time(deadline, timeout_ms)
        options = {**profile, "_timeout_seconds": max(0.0, deadline - time.monotonic())}
        try:
            output = _adapter_output(stage, adapter, options, data, limit)
        except TimeoutError:
            raise _timeout(timeout_ms) from None
        _require_time(deadline, timeout_ms)
        return output

    # The worker executes only the packaged data adapters and sees staged paths.
    import multiprocessing

    artifact = source.parent / f"{stage}.bin"
    receipt = source.parent / f"{stage}.json"
    context = multiprocessing.get_context("spawn")
    process = context.Process(
        target=_worker,
        args=(stage, adapter, profile, source, artifact, receipt, limit),
        daemon=True,
    )
    try:
        process.start()
        process.join(max(0.0, deadline - time.monotonic()))
        if process.is_alive():
            raise _timeout(timeout_ms)
        _require_time(deadline, timeout_ms)
        if process.exitcode != 0:
            raise _StageProblem("error", f"Adapter worker exited with code {process.exitcode}")
    finally:
        if process.pid is not None and process.is_alive():
            process.kill()
            process.join()
        process.close()
    try:
        result = _json_object(_read_regular(receipt, MAX_JSON_BYTES, "adapter receipt"),
                              "adapter receipt")
        status = result.get("status")
        if status in ("fail", "error", "unsupported") and type(result.get("detail")) is str:
            raise _StageProblem(status, result["detail"])
        if status != "pass":
            raise RecipeError("adapter receipt: invalid status or detail")
        digest = result.get("artifact_sha256")
        if type(digest) is not str or not _PIN.fullmatch(digest):
            raise RecipeError("adapter receipt: missing or invalid artifact SHA-256")
        output = _read_regular(artifact, limit, "adapter artifact")
        if _sha(output) != digest:
            raise RecipeError("adapter artifact: SHA-256 does not match its receipt")
    except RecipeError as exc:
        raise _StageProblem("error", f"Review required: {exc}") from None
    return output


def _first_difference(expected, actual, pointer=""):
    if type(expected) is not type(actual):
        return pointer
    if type(expected) is dict:
        for key in sorted(expected.keys() | actual.keys()):
            child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in expected or key not in actual:
                return child
            difference = _first_difference(expected[key], actual[key], child)
            if difference is not None:
                return difference
        return None
    if type(expected) is list:
        for index, (left, right) in enumerate(zip(expected, actual)):
            difference = _first_difference(left, right, f"{pointer}/{index}")
            if difference is not None:
                return difference
        if len(expected) != len(actual):
            return f"{pointer}/{min(len(expected), len(actual))}"
        return None
    if _json_bytes(expected) != _json_bytes(actual):
        return pointer
    return None


def _record(report, stage, status, detail, **evidence):
    report["stages"].append({"name": stage, "status": status, "detail": _detail(detail),
                             **evidence})
    if status not in ("pass", "skipped") and (report["status"] == "pass" or stage == "rollback"):
        report["status"] = status


def _verify_sources(report, inputs):
    root = inputs.sources["recipe"][0].parent
    changed = []
    for role, (path, expected, limit) in inputs.sources.items():
        digest = None
        problem = None
        try:
            if role in ("old", "new"):
                directory = _relative_path(root, report["inputs"][role]["path"], role)
                path = _version_file(directory, path.name, role)
            elif role == "seed":
                path = _relative_path(root, report["inputs"][role]["path"], role)
            digest = _sha(_read_regular(path, limit, role))
        except RecipeError as exc:
            problem = str(exc)
        report["source_hashes_after"][role] = digest
        if digest != expected:
            changed.append(problem or f"{role}: SHA-256 became {digest}")
    report["source_unchanged"] = not changed
    return changed


def _rollback(report, inputs, staged, baseline, limit, timeout_ms):
    deadline = time.monotonic() + timeout_ms / 1000
    issues = []
    hashes = report["hashes"]
    if baseline is not None and hashes["legacy_after"] is None:
        try:
            hashes["legacy_after"] = _sha(_read_regular(staged, limit, "staged artifact"))
        except RecipeError:
            # Restoration still proceeds when the failed upgrade left no readable artifact.
            pass
    try:
        if baseline is None:
            staged.unlink(missing_ok=True)
            if staged.exists() or staged.is_symlink():
                raise _StageProblem("error", "Staged legacy artifact still exists")
            result = "Verified no staged legacy artifact remains"
        else:
            staged.write_bytes(baseline)
            restored = _read_regular(staged, limit, "restored artifact")
            hashes["restored"] = _sha(restored)
            if restored != baseline:
                raise _StageProblem("error", "Restored artifact differs from the old snapshot")
            result = "Restored and verified the old artifact byte for byte"
    except (_StageProblem, OSError, RecipeError) as exc:
        issues.append(_file_error(exc) if isinstance(exc, OSError) else str(exc))
        result = "Staged restoration failed"
    issues.extend(_verify_sources(report, inputs))
    if time.monotonic() >= deadline:
        issues.append(str(_timeout(timeout_ms)))
    if issues:
        _record(report, "rollback", "error", f"{result}. {'. '.join(issues)}",
                sha256=hashes["restored"])
    else:
        _record(report, "rollback", "pass", f"{result}. Verified all source hashes.",
                sha256=hashes["restored"])


def _exercise(report, inputs, workspace):
    adapter = report["adapter"]
    limit = report["limits"]["max_bytes"]
    timeout = report["limits"]["timeout_ms"]
    seed_path = workspace / "seed.bin"
    staged = workspace / "legacy.bin"
    baseline = None
    stage = "prepare-old"

    try:
        deadline = time.monotonic() + timeout / 1000
        seed_path.write_bytes(inputs.seed)
        output = _invoke(stage, adapter, inputs.old_profile, seed_path, deadline,
                         timeout, limit)
        staged.write_bytes(output)
        baseline = _read_regular(staged, limit, "old staged artifact")
        report["hashes"]["legacy_before"] = _sha(baseline)
        _require_time(deadline, timeout)
        if adapter == "fixture-ledger":
            detail = "PocketLedger 0.1 created the staged ledger/1 artifact"
        elif inputs.old_profile.get("prepare", "copy") == "copy":
            detail = "Validated and staged the pinned historical artifact with the baseline profile"
        else:
            detail = "Created the synthetic legacy artifact with the baseline profile"
        _record(report, stage, "pass", detail,
                artifact=staged.name, bytes=len(baseline), sha256=report["hashes"]["legacy_before"])

        stage = "run-new"
        deadline = time.monotonic() + timeout / 1000
        output = _invoke(stage, adapter, inputs.new_profile, staged, deadline, timeout, limit)
        try:
            staged.write_bytes(output)
            candidate_bytes = _read_regular(staged, limit, "new staged artifact")
        except (OSError, RecipeError) as exc:
            raise _StageProblem("error", f"Review required: {_exception_detail(exc)}") from None
        report["hashes"]["legacy_after"] = _sha(candidate_bytes)
        if candidate_bytes != output:
            raise _StageProblem("error", "Review required: staged candidate differs from adapter output")
        normalized = _candidate_semantics(adapter, candidate_bytes)
        _require_time(deadline, timeout)
        report["normalized"] = normalized
        detail = ("PocketLedger candidate opened and migrated the staged ledger"
                  if adapter == "fixture-ledger" else "The candidate data profile imported the staged artifact")
        _record(report, stage, "pass", detail,
                artifact=staged.name, bytes=len(candidate_bytes), sha256=report["hashes"]["legacy_after"],
                semantic_source="staged-artifact")

        stage = "assert"
        deadline = time.monotonic() + timeout / 1000
        detail = "Normalized result matches the explicit expectation"
        if adapter == "fixture-ledger":
            try:
                balances, differing_account = fixture_runner.compare_balances(baseline, candidate_bytes)
            except fixture_runner.LedgerProofUnavailable as exc:
                raise _StageProblem(
                    "unsupported", f"Per-account verification requires review. {exc}",
                ) from None
            report["account_balances"] = balances
            _require_time(deadline, timeout)
            if differing_account is not None:
                location = f"/account_balances/after/{differing_account}"
                raise _StageProblem("fail", f"Per-account balance differs at {location}")
            detail += " and per-account balances match the legacy snapshot"
        difference = _first_difference(report["expect"], normalized)
        _require_time(deadline, timeout)
        if difference is not None:
            raise _StageProblem("fail", f"Normalized result differs at {difference or '/'}")
        _record(report, stage, "pass", detail)
    except _StageProblem as exc:
        _record(report, stage, exc.status, exc)
    except Exception as exc:
        _record(report, stage, "error", _exception_detail(exc))
    finally:
        for skipped in OPERATIONS[len(report["stages"]):-1]:
            _record(report, skipped, "skipped", f"Stopped after {stage}")
        _rollback(report, inputs, staged, baseline, limit, timeout)


def run(recipe_path: Path) -> dict:
    """Run a pinned recipe in a disposable workspace and return its report."""
    inputs = _load(recipe_path)
    report = {
        **inputs.description,
        "status": "pass",
        "stages": [],
        "hashes": {
            "seed": inputs.description["inputs"]["seed"]["sha256"],
            "legacy_before": None,
            "legacy_after": None,
            "restored": None,
        },
        "normalized": None,
        "source_unchanged": None,
        "source_hashes_after": {},
    }
    try:
        with tempfile.TemporaryDirectory(prefix="upgradeproof-") as workspace:
            _exercise(report, inputs, Path(workspace))
    except OSError as exc:
        detail = f"Temporary workspace: {_file_error(exc)}"
        if report["stages"] and report["stages"][-1]["name"] == "rollback":
            rollback = report["stages"][-1]
            rollback["status"] = "error"
            rollback["detail"] = _detail(f"{rollback['detail']}. {detail}")
        else:
            for stage in OPERATIONS[:-1]:
                _record(report, stage, "skipped", detail)
            _record(report, "rollback", "error", detail)
        report["status"] = "error"
    return report
