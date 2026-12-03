"""Build a wheel offline, install into a fresh venv, then exercise its console command."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import venv

ROOT = Path(__file__).resolve().parents[1]


def main():
    env = {**os.environ, "PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1",
           "PIP_NO_CACHE_DIR": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    env.pop("PYTHONPATH", None)
    with tempfile.TemporaryDirectory(prefix="upgradeproof-wheel-") as work:
        area = Path(work)
        source = area / "source"
        source.mkdir()
        for folder in ("upgradeproof", "fixtures", "schemas", "docs"):
            shutil.copytree(ROOT / folder, source / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for filename in ("pyproject.toml", "setup.cfg", "setup.py", "MANIFEST.in",
                         "LICENSE", "THIRD-PARTY-NOTICES", "README.md", "README.zh-CN.md"):
            shutil.copyfile(ROOT / filename, source / filename)
        wheels = area / "wheels"
        subprocess.run(
            [sys.executable, "-m", "pip", "wheel", "--no-build-isolation", "--no-index",
             "--no-deps", "--wheel-dir", str(wheels), str(source)],
            cwd=area, env=env, check=True, timeout=90,
        )
        wheel, = wheels.glob("upgradeproof-*.whl")
        target = area / "clean-environment"
        venv.EnvBuilder(with_pip=True).create(target)
        bin_dir = target / ("Scripts" if os.name == "nt" else "bin")
        python = bin_dir / ("python.exe" if os.name == "nt" else "python")
        exe = bin_dir / ("upgradeproof.exe" if os.name == "nt" else "upgradeproof")
        subprocess.run([str(python), "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)],
                       cwd=area, env=env, check=True, timeout=60)
        subprocess.run([str(exe), "--version"], cwd=area, env=env, check=True, timeout=10)
        subprocess.run([str(exe), "examples", "sample"], cwd=area, env=env, check=True, timeout=10)
        for recipe, code in (("ledger-happy", 0), ("ledger-breaking", 1),
                             ("submitcheck-archive", 0), ("surveydelta-archive", 0)):
            result = subprocess.run([str(exe), "run", f"sample/{recipe}.json", "--out", recipe],
                                    cwd=area, env=env, timeout=30)
            if result.returncode != code or not (area / recipe / "report.html").is_file():
                raise RuntimeError(f"installed console command failed for {recipe}")
        print("Fresh offline wheel installation and all four console-entry recipes verified.")


if __name__ == "__main__":
    main()
