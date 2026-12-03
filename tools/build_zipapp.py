"""Build a portable, reproducible UpgradeProof .pyz with only the standard library."""
import argparse
from pathlib import Path
import runpy
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MAIN = b"from upgradeproof.cli import main\nif __name__ == '__main__':\n    raise SystemExit(main())\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new .pyz file under an existing directory")
    out = parser.parse_args().output
    members = {"__main__.py": MAIN}
    for path in sorted((ROOT / "upgradeproof").glob("*.py")):
        members["upgradeproof/" + path.name] = path.read_bytes()
    fixture_names = runpy.run_path(str(ROOT / "upgradeproof" / "examples.py"))["FILES"]
    for name in fixture_names:
        members["upgradeproof/_examples/" + name] = (ROOT / "fixtures" / name).read_bytes()
    for name in ("LICENSE", "THIRD-PARTY-NOTICES"):
        members[name] = (ROOT / name).read_bytes()
    with zipfile.ZipFile(out, mode="x") as app:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            app.writestr(info, data)
    print(out)


if __name__ == "__main__":
    main()
