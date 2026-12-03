# Recipes and reports, schema 1

A recipe is a UTF-8 JSON object with ten required fields. Unknown fields and duplicate object keys are errors. Each source fits beneath the recipe's directory. Only a recipe supplied by the operator can select inputs. The offline examples use synthetic data throughout.

| Field | Accepted value |
| --- | --- |
| `schema` | Integer `1` |
| `name` | Nonblank display title, up to 120 characters |
| `evidence` | Nonblank description of what the measurement covers, up to 240 characters |
| `adapter` | Lowercase identifier. Built-ins are `fixture-ledger`, `submitcheck`, and `surveydelta`. |
| `old`, `new` | Object containing only `path` and `sha256`. Each path names a version directory with exactly one allowed file. The digest pins the bytes of that file. |
| `seed` | Includes `path`, `sha256`, and the required boolean declaration `synthetic: true`. The path names one regular synthetic input file. The operator declares its provenance and the digest identifies its exact bytes. |
| `operations` | The exact ordered array `["prepare-old","run-new","assert","rollback"]` |
| `expect` | Exact normalized JSON object. Object-key order is immaterial. Array order, key presence, value type, Unicode text and case are significant. |
| `limits` | Two integers. `timeout_ms` is 1–60,000 per stage. `max_bytes` is 1–8,388,608 per input or staged artifact. |

Digests are lowercase 64-character SHA-256 hex strings computed over the literal file bytes, including the final newline if present. Version directories contain exactly `app.py` for PocketLedger or `profile.json` for either data adapter. Recipe and version files have a 65,536-byte ceiling. Normalized JSON has the same ceiling when encoded compactly. The parser limits JSON nesting to 20 levels, requires finite numbers, and accepts integers in the interoperable ±(2⁵³−1) range.

Use relative path components separated by a slash. Dot components, absolute paths, traversal, Windows device names and reserved path characters, symlinks inside the recipe directory, and special files are rejected. An output directory must be fresh, with an existing parent, and outside the pinned version directories. The runtime also checks source pins. JSON Schema tools alone cannot check filesystem contents. [Machine-readable recipe schema](../schemas/recipe-v1.json)

## Author a data-profile case

1. Copy the complete demo tree to a fresh directory using `upgradeproof examples my-fixtures`. Start with the SubmitCheck archive recipe.
2. Give a copy of its candidate profile directory a new name. In the copied `profile.json`, add `"cover.pdf"` to `rules.requiredFiles`. Point the copied recipe's `new.path` at that directory.
3. Compute the digest of the changed profile and enter it in `new.sha256`. Keep the original seed pin. For example, run `python3 -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('my-fixtures/versions/my-reader/profile.json').read_bytes()).hexdigest())"` from the directory containing the export.
4. Run `upgradeproof plan my-fixtures/my-case.json` followed by `upgradeproof run my-fixtures/my-case.json --out case-results`. An absent required member fails at `run-new` with its name in the report. Restore the baseline rule in a separate candidate to exercise a passing case.

Data profiles define a bounded import protocol. A newly calculated digest alone cannot authorize another executable. Adding an executable protocol requires reviewing and shipping a new fixed adapter with its own program allowlist. [Profile fields and archive limits](FORMATS.md)

## Stage behavior

| Stage | Outcome recorded |
| --- | --- |
| `prepare-old` | Execute the approved legacy fixture or use the typed data profile to generate or validate a synthetic artifact. Snapshot the staged bytes and record their digest and size. |
| `run-new` | Give the candidate the staged artifact. On success, read back the staged candidate output and derive the observed semantic object from those bytes. For data profiles, check that the worker receipt identifies the output by SHA-256. Missing or inconsistent candidate evidence ends the stage without a pass. The approved fixture uses an isolated Python process with fixed arguments. |
| `assert` | For PocketLedger, sum the staged `ledger/1` entries by account and compare each balance with the candidate’s `ledger/2` account map. An account added, lost or changed fails even if the ledger total is unchanged. Compare the semantic object to `expect`. A mismatch records the first differing JSON Pointer, escaping `/` and `~` in member names. |
| `rollback` | Restore the staged artifact from its pre-upgrade snapshot, read the restored bytes back and compare them byte for byte. Re-read the recipe, versions and seed to verify source hashes. If preparation never produced a snapshot, verify the staged artifact is absent. |

Data adapter workers can be stopped at the per-stage deadline. The trusted fixture wrapper applies the remaining deadline to its sole child and reaps it. Bounded parent-side file I/O and comparison are checked when control returns. Rollback gets its own time budget and still attempts restoration after an earlier failure. A rollback error takes precedence over a compatibility failure in the overall verdict. Source validation and final report rendering occur outside the stage budgets.

## Read a result

The plan contains the recipe digest, input paths and digests, limits, operations, and expected semantics. A result adds the following fields.

| Field | Interpretation |
| --- | --- |
| `status` | Overall `pass`, `fail`, `unsupported`, or `error` |
| `stages` | Four ordered entries with `name`, `status` and `detail`. Successful creation/import stages also include `artifact`, `bytes` and `sha256`. A verified import adds `semantic_source: "staged-artifact"` to its stage. Unreached steps are `skipped`. |
| `normalized` | Observed semantic object, or `null` until an import succeeds |
| `account_balances` | PocketLedger records `before` and `after` maps of account names to integer cents when both snapshots can be read. Existing aggregate recipe expectations retain their original shape. |
| `hashes` | `seed`, `legacy_before`, `legacy_after`, `restored`. Missing observations use `null`. After a rejected reader, `legacy_after` can equal the original staged digest. |
| `source_hashes_after` | SHA-256 values observed while re-reading the `recipe`, `old`, `new`, and `seed` sources. An unreadable file can have a null value. |
| `source_unchanged` | `true` if originals were rechecked and matched, `false` if an input changed or became unavailable, `null` if the check could not begin |

Rendering a saved JSON file displays the evidence recorded during its run. A saved pass with missing or inconsistent evidence is labeled **Review required** in HTML. Re-run the pinned recipe to obtain fresh observations.

Timing is measured by the separate benchmark. Reports omit clocks, machine names, and absolute temp paths so the supplied offline demos reproduce byte for byte. [Machine-readable report schema](../schemas/report-v1.json) · [Example result](demo-breaking/report.json)
