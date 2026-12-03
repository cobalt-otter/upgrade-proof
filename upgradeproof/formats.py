"""Bounded data adapters for synthetic SubmitCheck ZIP and SurveyDelta XLSX fixtures."""

import io
import json
import re
import stat
import xml.etree.ElementTree as ET
import zipfile
import zlib


class Unsupported(ValueError):
    """A profile or artifact uses a format feature outside the adapter's scope."""


_MAX_ARCHIVE_BYTES = 2 * 1024 * 1024
_MAX_XML_BYTES = 128 * 1024
_MAX_MEMBERS = 256
_MAX_ROWS = 512
_MAX_TEXT = 4096
_FORMATS = {"submitcheck": "zip-metadata-v1", "surveydelta": "xlsx-definition-v1"}
_RULES = {"version", "requiredFiles", "allowedExtensions", "maxFileBytes", "maxZipBytes", "topLevel"}
_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WORKBOOK = "xl/workbook.xml"
_WORKBOOK_RELS = "xl/_rels/workbook.xml.rels"
_BASE_XLSX_PARTS = {"[Content_Types].xml", "_rels/.rels", _WORKBOOK, _WORKBOOK_RELS}
_OPTIONAL_XLSX_PARTS = {"docProps/app.xml", "docProps/core.xml", "xl/styles.xml", "xl/theme/theme1.xml"}


def _profile(adapter, profile):
    if adapter not in _FORMATS:
        raise Unsupported(f"unknown artifact adapter: {adapter}")
    required = {"profile_version", "format"}
    if adapter == "submitcheck":
        required.add("rules")
    if (
        not isinstance(profile, dict)
        or not required <= profile.keys() <= required | {"prepare"}
        or type(profile["profile_version"]) is not int
        or profile["profile_version"] != 1
        or profile["format"] != _FORMATS[adapter]
    ):
        raise Unsupported(f"{adapter} requires a version 1 {_FORMATS[adapter]} profile")
    mode = profile.get("prepare", "copy")
    if mode != "copy" and (adapter != "submitcheck" or mode != "fixture"):
        raise Unsupported(f"unsupported preparation mode for {adapter}")
    if adapter == "submitcheck":
        _validate_rules(profile["rules"])
    return mode


def _path(name):
    if (
        not isinstance(name, str)
        or len(name) > 512
        or "\\" in name
        or ":" in name
        or any(ord(char) < 32 for char in name)
        or any(part in ("", ".", "..") for part in name.split("/"))
    ):
        raise ValueError(f"unsafe ZIP member path: {name!r}")
    return name


def _validate_rules(rules):
    if not isinstance(rules, dict) or rules.keys() != _RULES:
        raise Unsupported("submitcheck rules must use the six SubmitCheck v1 rule fields")
    if type(rules["version"]) is not int or rules["version"] != 1:
        raise Unsupported("submitcheck rule version must be 1")
    for name in ("maxFileBytes", "maxZipBytes"):
        if type(rules[name]) is not int or not 1 <= rules[name] <= 2**53 - 1:
            raise Unsupported(f"submitcheck {name} must be a positive safe integer")
    if rules["topLevel"] not in ("root", "single-folder", "any"):
        raise Unsupported("submitcheck topLevel must be root, single-folder, or any")
    paths = rules["requiredFiles"]
    if not isinstance(paths, list) or len(paths) > _MAX_MEMBERS:
        raise Unsupported(f"submitcheck requiredFiles must list at most {_MAX_MEMBERS} paths")
    try:
        if len({_path(name) for name in paths}) != len(paths):
            raise ValueError("required paths must be unique")
    except ValueError as exc:
        raise Unsupported(f"submitcheck requiredFiles: {exc}") from exc
    extensions = rules["allowedExtensions"]
    if (
        not isinstance(extensions, list)
        or not 1 <= len(extensions) <= 64
        or any(
            not isinstance(ext, str) or not re.fullmatch(r"\.[^\s./\\\x00-\x1f]{1,31}", ext)
            for ext in extensions
        )
    ):
        raise Unsupported("submitcheck allowedExtensions must list 1 to 64 dotted extensions")


def _unique_keys(items):
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError(f"duplicate fixture key: {name}")
        result[name] = value
    return result


def _fixture_zip(seed):
    if len(seed) > _MAX_XML_BYTES:
        raise Unsupported("synthetic ZIP seed exceeds 128 KiB")
    try:
        fixture = json.loads(seed.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"invalid synthetic ZIP seed: {exc}") from exc
    if not isinstance(fixture, dict) or fixture.keys() != {"files"}:
        raise ValueError("synthetic ZIP seed must contain one files object")
    files = fixture["files"]
    if not isinstance(files, dict) or not 1 <= len(files) <= _MAX_MEMBERS:
        raise ValueError(f"synthetic ZIP seed must contain 1 to {_MAX_MEMBERS} files")
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", allowZip64=False) as archive:
        for name, body in sorted(files.items()):
            if not isinstance(body, str):
                raise ValueError(f"synthetic ZIP member must contain text: {name}")
            member = zipfile.ZipInfo(_path(name))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            try:
                archive.writestr(member, body.encode("utf-8"))
            except UnicodeError as exc:
                raise ValueError(f"synthetic ZIP member must contain valid UTF-8: {name!r}") from exc
    return result.getvalue()


def _members(archive):
    entries = archive.infolist()
    if len(entries) > _MAX_MEMBERS or archive.comment:
        raise Unsupported(f"ZIP adapter supports at most {_MAX_MEMBERS} members and no archive comment")
    members = {}
    for info in entries:
        name = _path(info.orig_filename.removesuffix("/"))
        if name in members:
            raise ValueError(f"duplicate ZIP member path: {name}")
        if (
            info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or info.extract_version > 20
            or info.flag_bits & ~0x080E
            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFDIR, stat.S_IFREG)
            or (not info.flag_bits & 0x0800 and not name.isascii())
        ):
            raise Unsupported(f"unsupported ZIP member feature: {name}")
        # Opening checks local headers. SubmitCheck never reads the member body.
        with archive.open(info):
            pass
        members[name] = info
    files = {name for name, info in members.items() if not info.is_dir()}
    for name in members:
        parts = name.split("/")
        for index in range(1, len(parts)):
            if "/".join(parts[:index]) in files:
                raise ValueError(f"ZIP file conflicts with a directory path: {name}")
    return members


def _submitcheck(members, rules, size):
    if size > rules["maxZipBytes"]:
        raise ValueError(f"ZIP has {size} bytes and exceeds maxZipBytes {rules['maxZipBytes']}")
    files = {name: member.file_size for name, member in members.items() if not member.is_dir()}
    policy = rules["topLevel"]
    enclosing = ""
    if policy == "root" and (len(members) != len(files) or any("/" in name for name in files)):
        raise ValueError("ZIP files must be at the archive root")
    if policy == "single-folder":
        folders = {path.split("/", 1)[0] for path in members}
        if len(folders) != 1 or not files or any("/" not in path for path in files):
            raise ValueError("ZIP files must share a single enclosing folder")
        enclosing = next(iter(folders)) + "/"
    for name in rules["requiredFiles"]:
        if enclosing + name not in files:
            raise ValueError(f"required ZIP member is missing: {enclosing}{name}")
    allowed = {extension.lower() for extension in rules["allowedExtensions"]}
    for name, count in sorted(files.items()):
        leaf = name.rsplit("/", 1)[-1]
        dot = leaf.rfind(".")
        if dot <= 0 or leaf[dot:].lower() not in allowed:
            raise ValueError(f"ZIP member extension is disallowed: {name}")
        if count > rules["maxFileBytes"]:
            raise ValueError(f"ZIP member exceeds maxFileBytes ({count} bytes): {name}")
    return {
        "content": "unchecked",
        "files": [{"path": name, "bytes": count} for name, count in sorted(files.items())],
    }


def _xml(archive, info):
    if info.is_dir() or info.file_size > _MAX_XML_BYTES:
        raise Unsupported(f"XLSX XML part must be a file of at most 128 KiB: {info.filename}")
    with archive.open(info) as body:
        data = body.read(_MAX_XML_BYTES + 1)
    if len(data) > _MAX_XML_BYTES:
        raise Unsupported(f"XLSX XML part exceeds 128 KiB: {info.filename}")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Unsupported(f"XLSX XML part is not UTF-8: {info.filename}") from exc
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise Unsupported(f"XLSX XML document type, entity declaration, or encoding is unsupported: {info.filename}")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"malformed XLSX XML in {info.filename}: {exc}") from exc


def _sheet_paths(workbook, rels):
    sheets = workbook.findall(f"{_MAIN}sheets/{_MAIN}sheet")
    names = {item.get("name") for item in sheets}
    if len(sheets) != 2 or names != {"Questions", "Options"}:
        raise Unsupported("SurveyDelta fixture requires exactly the Questions and Options sheets")
    targets = {}
    for rel in rels.findall(f"{_PACKAGE}Relationship"):
        if rel.get("TargetMode", "Internal") != "Internal":
            raise Unsupported("external XLSX relationships are unsupported")
        if rel.get("Type") != f"{_OFFICE}/worksheet":
            continue
        target = rel.get("Target", "").removeprefix("/xl/")
        if not re.fullmatch(r"worksheets/sheet[1-9][0-9]{0,3}\.xml", target):
            raise Unsupported(f"unsupported XLSX worksheet target: {target}")
        identifier = rel.get("Id")
        if not identifier or identifier in targets:
            raise ValueError("XLSX worksheet relationship IDs must be present and unique")
        targets[identifier] = "xl/" + target
    paths = {}
    for sheet in sheets:
        relationship_id = sheet.get(f"{{{_OFFICE}}}id")
        if relationship_id not in targets:
            raise ValueError(f"XLSX sheet has no worksheet relationship: {sheet.get('name')}")
        paths[sheet.get("name")] = targets[relationship_id]
    if len(set(paths.values())) != 2:
        raise ValueError("XLSX worksheets must reference distinct XML parts")
    return paths


def _inline_value(cell, context):
    if cell.find(_MAIN + "f") is not None:
        raise ValueError(f"formula in SurveyDelta fixture cell {context}")
    inline = cell.find(_MAIN + "is")
    if inline is None and cell.find(_MAIN + "v") is None:
        return ""
    if cell.get("t") == "s":
        raise Unsupported(f"shared string in SurveyDelta fixture cell {context}")
    if cell.get("t") != "inlineStr" or inline is None:
        raise ValueError(f"SurveyDelta fixture cell must be text: {context}")
    children = list(inline)
    if len(children) != 1 or children[0].tag != _MAIN + "t" or len(children[0]):
        raise Unsupported(f"rich or compound text in SurveyDelta fixture cell {context}")
    value = children[0].text or ""
    if len(value) > _MAX_TEXT:
        raise Unsupported(f"SurveyDelta fixture cell exceeds {_MAX_TEXT} characters: {context}")
    return value


def _sheet_rows(worksheet, sheet, headers):
    elements = worksheet.findall(f"{_MAIN}sheetData/{_MAIN}row")
    if len(elements) > _MAX_ROWS:
        raise Unsupported(f"SurveyDelta fixture sheet exceeds {_MAX_ROWS} rows: {sheet}")
    rows = []
    previous = 0
    for row in elements:
        position = row.get("r", "")
        if not re.fullmatch(r"[1-9][0-9]{0,3}", position) or int(position) <= previous:
            raise ValueError(f"invalid or out-of-order row index in {sheet}: {position!r}")
        previous = int(position)
        cells = {}
        for cell in row.findall(_MAIN + "c"):
            ref = cell.get("r", "")
            match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,3})", ref)
            if match is None or match.group(2) != position or match.group(1) in cells:
                raise ValueError(f"invalid or duplicate cell reference in {sheet}: {ref!r}")
            column = match.group(1)
            cells[column] = _inline_value(cell, f"{sheet}!{ref}")
            if column not in ("A", "B", "C") and cells[column]:
                raise ValueError(f"unexpected nonempty column in {sheet}!{ref}")
        values = [cells.get(column, "") for column in "ABC"]
        if position == "1":
            if values != headers:
                raise ValueError(f"SurveyDelta sheet {sheet} requires headers {', '.join(headers)}")
        elif any(values):
            if not all(values):
                raise ValueError(f"missing required text at {sheet} row {position}")
            rows.append((position, values))
    if not elements or elements[0].get("r") != "1":
        raise ValueError(f"SurveyDelta sheet {sheet} has no header row")
    return rows


def _surveydelta(archive, members):
    if _WORKBOOK not in members:
        raise Unsupported("ZIP does not contain an XLSX workbook part")
    missing = _BASE_XLSX_PARTS - members.keys()
    if missing:
        raise ValueError(f"missing XLSX part: {min(missing)}")
    workbook = _xml(archive, members[_WORKBOOK])
    rels = _xml(archive, members[_WORKBOOK_RELS])
    sheets = _sheet_paths(workbook, rels)
    required = set(sheets.values())
    missing = required - members.keys()
    if missing:
        raise ValueError(f"missing XLSX worksheet: {min(missing)}")
    extra = members.keys() - _BASE_XLSX_PARTS - _OPTIONAL_XLSX_PARTS - required
    if extra:
        raise Unsupported(f"unsupported extra XLSX part: {min(extra)}")
    question_rows = _sheet_rows(
        _xml(archive, members[sheets["Questions"]]), "Questions", ["question_id", "type", "wording"]
    )
    option_rows = _sheet_rows(
        _xml(archive, members[sheets["Options"]]), "Options", ["question_id", "code", "label"]
    )
    questions = {}
    for row, (identifier, kind, wording) in question_rows:
        if identifier in questions:
            raise ValueError(f"duplicate question ID at Questions!A{row}: {identifier}")
        questions[identifier] = {"question_id": identifier, "type": kind, "wording": wording, "options": []}
    seen = set()
    for row, (identifier, code, label) in option_rows:
        if identifier not in questions:
            raise ValueError(f"unknown question ID at Options!A{row}: {identifier}")
        if (identifier, code) in seen:
            raise ValueError(f"duplicate option code at Options!B{row} for {identifier}: {code}")
        seen.add((identifier, code))
        questions[identifier]["options"].append({"code": code, "label": label})
    return {"questions": [questions[identifier] for identifier in sorted(questions)]}


def _read(adapter, profile, data):
    if len(data) > _MAX_ARCHIVE_BYTES:
        raise Unsupported("ZIP or XLSX exceeds the 2 MiB adapter limit")
    if not data.startswith(b"PK"):
        raise Unsupported("expected a ZIP or XLSX container")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = _members(archive)
            if adapter == "submitcheck":
                return _submitcheck(members, profile["rules"], len(data))
            return _surveydelta(archive, members)
    except (NotImplementedError, zipfile.LargeZipFile) as exc:
        raise Unsupported(f"unsupported ZIP container: {exc}") from exc
    except (zipfile.BadZipFile, UnicodeDecodeError, EOFError, zlib.error) as exc:
        raise ValueError(f"invalid ZIP container: {exc}") from exc


def prepare(adapter: str, old_profile: dict, seed: bytes) -> bytes:
    """Generate a fixture ZIP or validate the bytes of a historical synthetic copy."""
    mode = _profile(adapter, old_profile)
    legacy = _fixture_zip(seed) if mode == "fixture" else seed
    _read(adapter, old_profile, legacy)
    return legacy


def open_artifact(adapter: str, new_profile: dict, legacy: bytes) -> tuple[bytes, dict]:
    """Read a staged artifact and return a canonical JSON import snapshot."""
    _profile(adapter, new_profile)
    semantics = _read(adapter, new_profile, legacy)
    payload = json.dumps(semantics, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    return payload.encode("utf-8"), semantics
