"""Fixed dispatch table for supported offline protocols."""
from . import fixture_runner, formats
from .formats import Unsupported


def prepare(adapter, profile, seed):
    if adapter == "fixture-ledger":
        return fixture_runner.prepare(profile, seed)
    return formats.prepare(adapter, profile, seed)


def open_artifact(adapter, profile, legacy):
    if adapter == "fixture-ledger":
        return fixture_runner.open_artifact(profile, legacy)
    return formats.open_artifact(adapter, profile, legacy)
