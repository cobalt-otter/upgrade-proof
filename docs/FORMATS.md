# Archive fixture adapters

The SubmitCheck and SurveyDelta recipes verify that UpgradeProof can import exact copies of synthetic artifacts published with each project's v0.1 source snapshot. The old profile stages the original artifact bytes. The new profile describes the built-in reader, which emits a canonical UTF-8 JSON snapshot for comparison. The evidence applies to UpgradeProof's fixture readers. Upstream application runtime behavior requires a separate upgrade run.

| Recipe | Public synthetic seed | Seed SHA-256 |
| --- | --- | --- |
| [SubmitCheck ZIP](../fixtures/submitcheck-archive.json) | [normal.zip at `bf096fb`](https://github.com/cobalt-otter/submit-check/blob/bf096fb4a98dd596466f33797ee9538fa30c1f26/examples/normal.zip) | `06e6abc7443c62f846de5f160cac7973cfe04bc2d80b25c7f34a491ff2b0ebb5` |
| [SurveyDelta XLSX](../fixtures/surveydelta-archive.json) | [example-zh.xlsx at `f701506`](https://github.com/cobalt-otter/survey-delta/blob/f7015063b2ff6f946c2fb228f6abdc6dd2025a3b/examples/example-zh.xlsx) | `b16ddcdff8b7287f12757e4e479e05c73332f9f8cd2b4e8be68b5ec01b7e1b9d` |

Both recipes pin the seed and the `profile.json` bytes of each version directory. Set `prepare` to `copy` or omit it to stage a synthetic archive unchanged. The rollback stage restores the pre-import artifact in the temporary workspace and verifies its hash. [Third-party notices](../THIRD-PARTY-NOTICES)

## SubmitCheck

Use adapter `submitcheck` with `profile_version` set to `1`, `format` set to `zip-metadata-v1`, and `rules` containing the six validated fields from the SubmitCheck v1 rules template. Choose `root`, `single-folder`, or `any` as the `topLevel` policy. The adapter checks required path names, allowed extensions, and declared sizes. Its `files` array contains `{path, bytes}` objects sorted by path. The `content` value is `unchecked` because the reader examines ZIP metadata and skips payload reads. [SubmitCheck v0.1 rules](https://github.com/cobalt-otter/submit-check/blob/bf096fb4a98dd596466f33797ee9538fa30c1f26/rules-template.json)

For a generated synthetic archive, set `prepare` to `fixture` on the old profile and supply UTF-8 JSON of the form `{"files":{"report.txt":"synthetic text"}}`. The old stage writes a deterministic stored ZIP with fixed member timestamps. The new profile can change a known rule to exercise a regression. A newly required absent file produces a `run-new` failure containing its path.

## SurveyDelta

Use adapter `surveydelta` with `profile_version` set to `1` and `format` set to `xlsx-definition-v1`. The narrow XLSX reader accepts the v0.1 fixture structure with `Questions` and `Options` sheets and plain inline-text cells. Questions sort by `question_id` and keep their exact type and wording. Options retain row order, exact text codes, and labels. The fixture exercises both `01` and `1` on Q8. [SurveyDelta v0.1 definition format](https://github.com/cobalt-otter/survey-delta/blob/f7015063b2ff6f946c2fb228f6abdc6dd2025a3b/README.md)

Unsupported workbook features include additional sheets or ZIP parts, shared strings, rich text, and external worksheet relationships. Formula cells, duplicate IDs and codes, and incorrect headers fail validation. Use only questionnaire definitions with synthetic content.

## Adapter bounds

Both readers use an in-memory archive capped at 2 MiB and 256 members. Stored and Deflate members are supported. Encryption, special entries, ZIP64 member versions, archive comments, and other unsupported flags produce an unsupported verdict. The SurveyDelta adapter caps each XML part at 128 KiB, each sheet at 512 rows, and each cell at 4,096 characters. It rejects document types and entity declarations before parsing. Recipes can impose tighter byte and time limits.
