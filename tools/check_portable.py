"""Check a fresh, offline portable installation through its real entry point."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def invoke(cwd, argv, expected=0):
    result = subprocess.run([sys.executable, "-B", *map(str, argv)], cwd=cwd,
                            capture_output=True, timeout=30)
    if result.returncode != expected:
        raise RuntimeError(f"expected {expected}, got {result.returncode}: "
                           + (result.stdout + result.stderr).decode("utf-8", "replace"))


def main():
    with tempfile.TemporaryDirectory(prefix="upgradeproof-clean-") as folder:
        area = Path(folder)
        first, second = area / "upgradeproof.pyz", area / "rebuild.pyz"
        for archive in (first, second):
            invoke(area, [ROOT / "tools" / "build_zipapp.py", archive])
        if first.read_bytes() != second.read_bytes():
            raise RuntimeError("portable builds differ")
        invoke(area, [first, "--version"])
        examples = area / "examples"
        invoke(area, [first, "examples", examples])
        expected = {"ledger-happy": "pass", "ledger-breaking": "fail",
                    "submitcheck-archive": "pass", "surveydelta-archive": "pass"}
        for name, status in expected.items():
            out = area / name
            recipe = examples / (name + ".json")
            invoke(area, [first, "plan", recipe])
            invoke(area, [first, "run", recipe, "--out", out], expected=int(status == "fail"))
            data = json.loads((out / "report.json").read_bytes())
            hashes = data["hashes"]
            if (data["status"] != status or not data["source_unchanged"]
                    or hashes["restored"] != hashes["legacy_before"] or not hashes["restored"]):
                raise RuntimeError(f"invalid result for {name}")
            sample = {"ledger-happy": "demo-compatible", "ledger-breaking": "demo-breaking"}.get(name)
            if sample:
                for filename in ("report.json", "report.html"):
                    reference = ROOT / "docs" / sample / filename
                    if reference.read_bytes() != (out / filename).read_bytes():
                        raise RuntimeError(f"{name} differs from the bundled {filename}")
            rendered = area / (name + ".html")
            invoke(area, [first, "report", out / "report.json", "--out", rendered])
            if rendered.read_bytes() != (out / "report.html").read_bytes():
                raise RuntimeError(f"HTML regeneration differed for {name}")
        print("Portable build reproducible. All four exported recipes, reports, and rollbacks verified.")
        print("SHA-256", hashlib.sha256(first.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
