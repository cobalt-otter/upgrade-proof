"""Deterministic JUnit XML export for saved UpgradeProof reports."""
import xml.etree.ElementTree as ET

from .reporting import validate


def _clean(value, limit=2000):
    """Strip characters XML 1.0 forbids and bound attribute/text length."""
    text = "".join(
        char for char in str(value)
        if char in "\t\n\r"
        or 0x20 <= ord(char) <= 0xD7FF
        or 0xE000 <= ord(char) <= 0xFFFD
        or 0x10000 <= ord(char) <= 0x10FFFF
    )
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render_junit(report):
    """Render the four ordered stages as a JUnit testsuite with tests="4"."""
    validate(report)
    stages = report["stages"]
    failures = sum(stage["status"] == "fail" for stage in stages)
    errors = sum(stage["status"] == "error" for stage in stages)
    skipped = sum(stage["status"] in ("unsupported", "skipped") for stage in stages)

    suite = ET.Element("testsuite", {
        "name": _clean(report["name"]),
        "tests": str(len(stages)),
        "failures": str(failures),
        "errors": str(errors),
        "skipped": str(skipped),
    })
    for stage in stages:
        status = stage["status"]
        case = ET.SubElement(suite, "testcase", {
            "classname": "upgradeproof",
            "name": _clean(stage["name"]),
        })
        detail = _clean(stage.get("detail", ""))
        if status == "fail":
            node = ET.SubElement(case, "failure", {"message": detail or "failed"})
            node.text = detail
        elif status == "error":
            node = ET.SubElement(case, "error", {"message": detail or "error"})
            node.text = detail
        elif status == "unsupported":
            node = ET.SubElement(case, "skipped", {"message": "unsupported: " + detail})
            node.text = detail
        elif status == "skipped":
            node = ET.SubElement(case, "skipped", {"message": detail or "skipped"})
            node.text = detail

    body = ET.tostring(suite, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"
