"""Measure end-to-end CLI wall time, including the interpreter and both report files."""
import argparse
import math
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def measure(args):
    start = time.perf_counter()
    subprocess.run([sys.executable, "-B", "-m", "upgradeproof", *map(str, args)],
                   cwd=ROOT, capture_output=True, check=True, timeout=30)
    return (time.perf_counter() - start) * 1000


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=11)
    options = parser.parse_args()
    if not 3 <= options.runs <= 100:
        parser.error("--runs must be between 3 and 100")
    print(platform.platform(), platform.machine(), "Python", platform.python_version())
    with tempfile.TemporaryDirectory(prefix="upgradeproof-bench-") as scratch:
        for job in ("--help", "ledger-happy", "surveydelta-archive"):
            observations = []
            for i in range(options.runs + 1):
                args = [job] if job == "--help" else [
                    "run", ROOT / "fixtures" / (job + ".json"), "--out", Path(scratch) / f"{job}-{i}"
                ]
                elapsed = measure(args)
                if i:
                    observations.append(elapsed)
            ordered = sorted(observations)
            print(f"{job}: n={len(ordered)} median={statistics.median(ordered):.1f} ms "
                  f"p95={ordered[math.ceil(.95 * len(ordered)) - 1]:.1f} ms")


if __name__ == "__main__":
    main()
