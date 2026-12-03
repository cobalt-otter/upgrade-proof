import hashlib
import io
import json
from pathlib import Path
import unittest
import zipfile

from upgradeproof.formats import Unsupported, open_artifact, prepare


SEEDS = Path(__file__).resolve().parents[1] / "fixtures" / "seeds"
SURVEY = {"profile_version": 1, "format": "xlsx-definition-v1"}


def zip_profile(required, *, preparation="copy"):
    return {
        "profile_version": 1,
        "format": "zip-metadata-v1",
        "prepare": preparation,
        "rules": {
            "version": 1,
            "requiredFiles": required,
            "allowedExtensions": [".pdf", ".txt"],
            "maxFileBytes": 10485760,
            "maxZipBytes": 20971520,
            "topLevel": "root",
        },
    }


class FormatAdaptersTest(unittest.TestCase):
    def test_fixture_writer_produces_deterministic_zip_and_import_snapshot(self):
        seed = br'{"files":{"report.txt":"synthetic\n"}}'
        profile = zip_profile(["report.txt"], preparation="fixture")
        legacy = prepare("submitcheck", profile, seed)
        self.assertEqual(legacy, prepare("submitcheck", profile, seed))
        with zipfile.ZipFile(io.BytesIO(legacy)) as archive:
            self.assertEqual(archive.read("report.txt"), b"synthetic\n")
        result, semantics = open_artifact("submitcheck", zip_profile(["report.txt"]), legacy)
        self.assertEqual(semantics, {
            "content": "unchecked",
            "files": [{"path": "report.txt", "bytes": 10}],
        })
        self.assertEqual(json.loads(result), semantics)
        self.assertNotEqual(legacy, result)

    def test_new_requirement_is_a_regression_in_a_known_reader(self):
        seed = b'{"files":{"report.txt":"synthetic"}}'
        legacy = prepare("submitcheck", zip_profile(["report.txt"], preparation="fixture"), seed)
        profile = zip_profile(["report.txt", "declaration.txt"])
        with self.assertRaisesRegex(ValueError, r"required ZIP member is missing: declaration\.txt") as failure:
            open_artifact("submitcheck", profile, legacy)
        self.assertNotIsInstance(failure.exception, Unsupported)

    def test_pinned_public_submitcheck_zip_is_copied_and_opened(self):
        path = SEEDS / "submitcheck-v0.1-normal.zip"
        seed = path.read_bytes()
        self.assertEqual(hashlib.sha256(seed).hexdigest(),
                         "06e6abc7443c62f846de5f160cac7973cfe04bc2d80b25c7f34a491ff2b0ebb5")
        profile = zip_profile(["report.pdf", "declaration.pdf"])
        legacy = prepare("submitcheck", profile, seed)
        self.assertEqual(legacy, seed)
        _, semantics = open_artifact("submitcheck", profile, legacy)
        self.assertEqual(semantics, {
            "content": "unchecked",
            "files": [
                {"path": "declaration.pdf", "bytes": 604},
                {"path": "notes.txt", "bytes": 27},
                {"path": "report.pdf", "bytes": 599},
            ],
        })
        self.assertEqual(path.read_bytes(), seed)

    def test_pinned_public_survey_preserves_leading_zero_and_order(self):
        path = SEEDS / "surveydelta-v0.1-example-zh.xlsx"
        seed = path.read_bytes()
        self.assertEqual(hashlib.sha256(seed).hexdigest(),
                         "b16ddcdff8b7287f12757e4e479e05c73332f9f8cd2b4e8be68b5ec01b7e1b9d")
        legacy = prepare("surveydelta", SURVEY, seed)
        self.assertEqual(legacy, seed)
        result, semantics = open_artifact("surveydelta", SURVEY, legacy)
        self.assertEqual(semantics, {
            "questions": [
                {
                    "question_id": "Q7", "type": "single_choice",
                    "wording": "我愿意继续使用这个服务。",
                    "options": [
                        {"code": "1", "label": "不同意"},
                        {"code": "2", "label": "有些同意"},
                        {"code": "3", "label": "非常同意"},
                    ],
                },
                {
                    "question_id": "Q8", "type": "single_choice",
                    "wording": "你多久使用一次这个服务？",
                    "options": [{"code": "01", "label": "每周"}, {"code": "1", "label": "每天"}],
                },
                {
                    "question_id": "Q9", "type": "text",
                    "wording": "还有哪些功能可以改进？", "options": [],
                },
            ],
        })
        self.assertEqual(json.loads(result), semantics)
        self.assertEqual(path.read_bytes(), seed)

    def test_bad_profile_and_bad_artifact_have_different_verdicts(self):
        with self.assertRaises(Unsupported):
            open_artifact("surveydelta", {**SURVEY, "profile_version": 2}, b"unused")
        with self.assertRaises(ValueError) as failure:
            open_artifact("surveydelta", SURVEY, b"PK\x03\x04")
        self.assertNotIsInstance(failure.exception, Unsupported)

    def test_unrecognized_zip_extract_version_returns_unsupported(self):
        fixture = io.BytesIO()
        with zipfile.ZipFile(fixture, "w") as archive:
            archive.writestr("report.txt", "synthetic")
        data = bytearray(fixture.getvalue())
        central = data.index(b"PK\x01\x02")
        data[central + 6] = 99
        with self.assertRaisesRegex(Unsupported, "unsupported ZIP"):
            open_artifact("submitcheck", zip_profile(["report.txt"]), bytes(data))

    def test_fixture_writer_rejects_duplicate_keys_and_unsafe_paths(self):
        profile = zip_profile([], preparation="fixture")
        with self.assertRaisesRegex(ValueError, "duplicate fixture key"):
            prepare("submitcheck", profile, b'{"files":{"a.txt":"one","a.txt":"two"}}')
        with self.assertRaisesRegex(ValueError, "unsafe ZIP member path"):
            prepare("submitcheck", profile, b'{"files":{"../a.txt":"one"}}')

    def test_xlsx_rejects_document_type_before_parsing_xml(self):
        changed = replace_workbook_part("xl/workbook.xml", lambda data: b"<!DOCTYPE workbook>" + data)
        with self.assertRaisesRegex(Unsupported, "document type"):
            open_artifact("surveydelta", SURVEY, changed)

    def test_xlsx_rejects_data_in_column_ab(self):
        cell = b'<c r="AB1" t="inlineStr"><is><t>unexpected</t></is></c>'
        changed = replace_workbook_part(
            "xl/worksheets/sheet1.xml", lambda data: data.replace(b"</row>", cell + b"</row>", 1)
        )
        with self.assertRaisesRegex(ValueError, "unexpected nonempty column in Questions!AB1"):
            open_artifact("surveydelta", SURVEY, changed)


def replace_workbook_part(member, transform):
    public = SEEDS / "surveydelta-v0.1-example-zh.xlsx"
    updated = io.BytesIO()
    with zipfile.ZipFile(public) as source, zipfile.ZipFile(updated, "w") as result:
        for name in source.namelist():
            body = source.read(name)
            result.writestr(name, transform(body) if name == member else body)
    return updated.getvalue()
