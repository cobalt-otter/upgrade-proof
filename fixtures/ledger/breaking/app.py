"""Intentional regression. This candidate dropped the ledger/1 importer."""
import json
import sys

if sys.argv[1:] != ["run-new"]:
    sys.exit("expected run-new")
document = json.loads(sys.stdin.buffer.read())
if document.get("format") != "ledger/2":
    sys.exit("E_FORMAT: new reader accepts ledger/2; received " + str(document.get("format")))
sys.stdout.buffer.write((json.dumps(document, sort_keys=True) + "\n").encode("utf-8"))
