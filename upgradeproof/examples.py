"""Export the bundled, synthetic examples to a fresh directory."""
from importlib import resources
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

RECIPES = ("ledger-happy", "ledger-breaking", "submitcheck-archive", "surveydelta-archive")
FILES = (
    *(name + ".json" for name in RECIPES),
    "ledger/seed.json", "ledger/old/app.py", "ledger/new/app.py", "ledger/breaking/app.py",
    "seeds/submitcheck-v0.1-normal.zip", "seeds/surveydelta-v0.1-example-zh.xlsx",
    *(f"versions/{name}-{role}/profile.json" for name in ("submitcheck-archive", "surveydelta-archive")
      for role in ("baseline", "reader")),
)


def export(destination):
    from .engine import plan

    root = resources.files("upgradeproof").joinpath("_examples")
    if not root.is_dir():
        root = Path(__file__).resolve().parent.parent / "fixtures"
    if isinstance(root, Path) and (destination.resolve() == root.resolve()
                                   or root.resolve() in destination.resolve().parents):
        raise ValueError("choose an export directory outside the bundled fixture inputs")
    with TemporaryDirectory(prefix="upgradeproof-examples-") as scratch:
        staged = Path(scratch)
        for name in FILES:
            source = root
            for part in name.split("/"):
                source = source.joinpath(part)
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        for name in RECIPES:
            plan(staged / (name + ".json"))
        # An exclusive mkdir also prevents simultaneous exports replacing each other.
        destination.mkdir()
        for name in FILES:
            output = destination / name
            output.parent.mkdir(parents=True, exist_ok=True)
            with (staged / name).open("rb") as source, output.open("xb") as target:
                shutil.copyfileobj(source, target)
