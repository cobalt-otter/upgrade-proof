"""Execute only the three byte-for-byte approved PocketLedger fixtures."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

# Each entry was reviewed with the fixture source and is independent of a recipe pin.
APPROVED = {
    "b8464b93121e3f8fee1fc2e598995c3b387992335341cb7b41b90a8b219ca242": "prepare-old",
    "dfb523525db2c4e77dcdc195ddc8e675a95fa8b4da6f2293cfa0adbcd4e50b77": "run-new",
    "2f56304f57942c49e69d3f08d15dc843181dd4f852dea5a5e01ab7e3f76cdd08": "run-new",
}


def approved_profile(source):
    digest = hashlib.sha256(source).hexdigest()
    if digest not in APPROVED:
        raise ValueError("unapproved fixture program; use the bundled PocketLedger versions")
    return {"sha256": digest, "source": source.decode("utf-8"), "operation": APPROVED[digest]}


def _invoke(profile, operation, payload):
    source = profile["source"].encode("utf-8")
    if approved_profile(source)["operation"] != operation:
        raise ValueError(f"this PocketLedger fixture does not support {operation}")
    with TemporaryDirectory(prefix="upgradeproof-ledger-") as directory:
        program = Path(directory) / "app.py"
        program.write_bytes(source)
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
        try:
            child = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(program), operation],
                cwd=directory, input=payload, capture_output=True, env=env,
                timeout=profile["_timeout_seconds"], check=False,
            )
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"PocketLedger {operation} timed out") from None
    if child.returncode:
        message = child.stderr.decode("utf-8", errors="replace").strip()
        if message.startswith("Traceback (most recent call last):"):
            message = message.splitlines()[-1]
        message = message[:600]
        raise ValueError(f"PocketLedger exited {child.returncode}: {message}")
    return child.stdout


def prepare(profile, seed):
    return _invoke(profile, "prepare-old", seed)


def open_artifact(profile, legacy):
    migrated = _invoke(profile, "run-new", legacy)
    obj = json.loads(migrated)
    accounts = obj["accounts"]
    normalized = {"accounts": sorted(accounts), "balance_cents": sum(accounts.values())}
    return migrated, normalized
