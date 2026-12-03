"""Synthetic PocketLedger 1.0 fixture. Migrate the previous disk format."""
import json
import sys


def main():
    if sys.argv[1:] != ["run-new"]:
        raise ValueError("1.0 accepts the run-new operation")
    old = json.loads(sys.stdin.buffer.read())
    if old.get("format") != "ledger/1":
        raise ValueError("expected ledger/1")
    accounts = {}
    for account, cents in old["entries"]:
        accounts[account] = accounts.get(account, 0) + cents
    migrated = json.dumps({"format": "ledger/2", "accounts": accounts}, sort_keys=True)
    sys.stdout.buffer.write((migrated + "\n").encode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
