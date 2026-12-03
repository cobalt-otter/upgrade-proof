"""Offline-compatible packaging for established setuptools versions."""
from pathlib import Path
import runpy
from setuptools import setup

root = Path(__file__).resolve().parent
fixture_files = list(runpy.run_path(str(root / "upgradeproof" / "examples.py"))["FILES"])
setup(
    packages=["upgradeproof", "upgradeproof._examples"],
    package_dir={"upgradeproof._examples": "fixtures"},
    package_data={"upgradeproof._examples": fixture_files},
)
