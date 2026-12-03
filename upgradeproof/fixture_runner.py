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


class LedgerProofUnavailable(ValueError):
    """A staged artifact cannot establish the ledger's account balances."""


_ENTRY_LIMIT = 100
_ENTRY_CENTS_LIMIT = 1_000_000


def _unique_members(pairs):
    members = dict(pairs)
    if len(members) != len(pairs):
        raise ValueError("duplicate JSON member")
    return members


def _ledger_payload(data, version, member):
    try:
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_members)
    except (ValueError, RecursionError) as exc:
        raise LedgerProofUnavailable(f"Cannot read {version} artifact. {exc}") from None
    if type(document) is not dict or document.keys() != {"format", member}:
        raise LedgerProofUnavailable(f"Expected a {version} artifact with a {member} field")
    if document["format"] != version:
        raise LedgerProofUnavailable(f"Expected the {version} artifact format")
    return document[member]


def _valid_account(account):
    return (type(account) is str and len(account) <= 24
            and account.isascii() and account.isalpha())


def _migrated_balances(migrated):
    accounts = _ledger_payload(migrated, "ledger/2", "accounts")
    if type(accounts) is not dict:
        raise LedgerProofUnavailable("Expected a ledger/2 object keyed by account")
    for account, cents in accounts.items():
        if not _valid_account(account):
            raise LedgerProofUnavailable("Invalid account identifier in the ledger/2 artifact")
        if type(cents) is not int or abs(cents) > _ENTRY_LIMIT * _ENTRY_CENTS_LIMIT:
            raise LedgerProofUnavailable("Expected bounded integer cents in the ledger/2 artifact")
    return accounts


def normalize(migrated):
    """Summarize balances from ledger/2 artifact bytes."""
    accounts = _migrated_balances(migrated)
    return {"accounts": sorted(accounts), "balance_cents": sum(accounts.values())}


def compare_balances(legacy, migrated):
    """Return observed account balances and the first account that differs."""
    entries = _ledger_payload(legacy, "ledger/1", "entries")
    if type(entries) is not list or not 1 <= len(entries) <= _ENTRY_LIMIT:
        raise LedgerProofUnavailable("Expected 1–100 entries in the ledger/1 artifact")

    before = {}
    for index, entry in enumerate(entries):
        if type(entry) is not list or len(entry) != 2:
            raise LedgerProofUnavailable(f"Expected an account and cents at ledger/1 entry {index}")
        account, cents = entry
        if not _valid_account(account):
            raise LedgerProofUnavailable(f"Invalid account identifier at ledger/1 entry {index}")
        if type(cents) is not int or abs(cents) > _ENTRY_CENTS_LIMIT:
            raise LedgerProofUnavailable(f"Expected bounded integer cents at ledger/1 entry {index}")
        before[account] = before.get(account, 0) + cents

    after = _migrated_balances(migrated)
    differing_account = next(
        (account for account in sorted(before.keys() | after.keys())
         if before.get(account) != after.get(account)),
        None,
    )
    return {"before": before, "after": after}, differing_account


def open_artifact(profile, legacy):
    migrated = _invoke(profile, "run-new", legacy)
    return migrated, normalize(migrated)
