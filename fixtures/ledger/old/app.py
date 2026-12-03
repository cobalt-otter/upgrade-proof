"""Synthetic PocketLedger 0.1 fixture. Input and output are UTF-8 JSON."""
import json
import sys


def main():
    if sys.argv[1:] != ["prepare-old"]:
        raise ValueError("0.1 accepts the prepare-old operation")
    seed = json.loads(sys.stdin.buffer.read())
    if set(seed) != {"kind", "entries"} or seed["kind"] != "synthetic-ledger":
        raise ValueError("expected a synthetic-ledger seed")
    entries = seed["entries"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        raise ValueError("expected 1–100 synthetic ledger entries")
    for item in entries:
        if not isinstance(item, list) or len(item) != 2:
            raise ValueError("each entry must be [account, cents]")
        account, cents = item
        if (not isinstance(account, str) or not account.isascii() or not account.isalpha()
                or len(account) > 24 or type(cents) is not int or abs(cents) > 1000000):
            raise ValueError("invalid synthetic account or cent amount")
    archive = json.dumps({"format": "ledger/1", "entries": entries}, separators=(",", ":"))
    sys.stdout.buffer.write((archive + "\n").encode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
