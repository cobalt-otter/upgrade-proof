"""Command-line interface and exclusive delivery of finished reports."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from . import __version__


def _parser():
    parser = argparse.ArgumentParser(
        prog="upgradeproof", description="Check a pinned legacy artifact against an offline upgrade."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    actions = parser.add_subparsers(dest="action", required=True)
    examples = actions.add_parser("examples", help="export the bundled synthetic fixtures for offline use")
    examples.add_argument("directory", type=Path, metavar="NEW_DIR")
    plan = actions.add_parser("plan", aliases=["dry-run"], help="verify pins and print the execution plan")
    plan.add_argument("recipe", type=Path)
    run = actions.add_parser("run", help="execute a recipe and save HTML and JSON evidence")
    run.add_argument("recipe", type=Path)
    run.add_argument("--out", type=Path, default=Path("upgradeproof-results"), metavar="NEW_DIR",
                     help="fresh results directory in an existing parent (default: upgradeproof-results)")
    run.add_argument("--dry-run", action="store_true", help="print the plan without staging inputs")
    report = actions.add_parser("report", help="render a saved JSON result as standalone HTML")
    report.add_argument("result", type=Path)
    report.add_argument("--out", required=True, type=Path, metavar="NEW_HTML")
    junit = actions.add_parser("junit", help="convert a saved JSON result to JUnit XML for CI")
    junit.add_argument("result", type=Path)
    junit.add_argument("--out", required=True, type=Path, metavar="NEW_XML")
    return parser


def _fresh(path):
    if path.exists() or path.is_symlink():
        raise ValueError(f"output already exists: {path}. Choose a fresh output name.")
    if not path.parent.is_dir():
        raise ValueError(f"output parent is missing: {path.parent}. Create it first.")


def _protect_sources(output, recipe, description):
    target = output.resolve()
    root = recipe.resolve().parent
    for role, item in description["inputs"].items():
        source = (root / item["path"]).resolve()
        # resolve() may retain a different spelling of the same directory on macOS.
        in_version = role in ("old", "new") and (
            source in target.parents or target.parent.samefile(source)
        )
        if target == source or in_version:
            raise ValueError(f"output overlaps the {role} input: {output}. Choose a separate directory.")


def _save_pair(output, result):
    from .reporting import render

    documents = {
        "report.html": render(result).encode("utf-8"),
        "report.json": (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    }
    output.mkdir(mode=0o700)
    written = []
    try:
        for filename, content in documents.items():
            path = output / filename
            with path.open("xb") as stream:
                written.append(path)
                stream.write(content)
    except OSError:
        for path in written:
            path.unlink(missing_ok=True)
        try:
            output.rmdir()
        except OSError:
            pass
        raise


def _print_output(path, prefix=""):
    # The file is already saved. A legacy console must not change its verdict.
    try:
        print(prefix + str(path))
    except UnicodeEncodeError:
        print(prefix + ascii(str(path)))


def _print_json(value):
    text = json.dumps(value, indent=2, sort_keys=True)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        payload = text + "\n"
    except (UnicodeEncodeError, LookupError):
        payload = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    sys.stdout.write(payload)


def _write_new_bytes(path, content):
    """Write a complete file beside the target, then atomically claim the new name."""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.action == "examples":
            from .examples import export

            _fresh(args.directory)
            export(args.directory)
            _print_output(args.directory)
            return 0
        if args.action == "report":
            from .reporting import read_result, render

            content = render(read_result(args.result)).encode("utf-8")
            _fresh(args.out)
            _write_new_bytes(args.out, content)
            _print_output(args.out)
            return 0
        if args.action == "junit":
            from .junit import render_junit
            from .reporting import read_result

            content = render_junit(read_result(args.result)).encode("utf-8")
            _fresh(args.out)
            _write_new_bytes(args.out, content)
            _print_output(args.out)
            return 0

        from .engine import plan, run

        description = plan(args.recipe)
        if args.action in ("plan", "dry-run") or args.dry_run:
            _print_json(description)
            return 0
        _fresh(args.out)
        _protect_sources(args.out, args.recipe, description)
        result = run(args.recipe)
        _protect_sources(args.out, args.recipe, result)
        _save_pair(args.out, result)
        _print_output(args.out / "report.html", result["status"].upper() + "  ")
        for stage in result["stages"]:
            if stage["status"] in ("fail", "error", "unsupported"):
                print(f"{stage['name']}: {stage['detail']}", file=sys.stderr)
        return {"pass": 0, "fail": 1, "error": 2, "unsupported": 3}[result["status"]]
    except (OSError, ValueError, RecursionError) as error:
        print(f"upgradeproof: {error}", file=sys.stderr)
        return 2
