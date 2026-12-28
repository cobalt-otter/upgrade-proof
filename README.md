# UpgradeProof

Can the candidate open what the old version created? Does the imported data mean the same thing? Can the artifact be restored byte for byte?

UpgradeProof checks a pinned, local upgrade recipe in a disposable workspace. It produces one readable HTML file and a matching JSON record with stage verdicts, exact errors, semantic comparisons, and SHA-256 evidence. Python 3.9 or newer is the only runtime requirement.

[简体中文快速开始](README.zh-CN.md) · [Sample failure report](docs/demo-breaking/report.html) · [Sample JSON](docs/demo-breaking/report.json)

## First run

From the extracted source directory, run the following. On Windows, use `py -3` in place of `python3`. Choose a fresh results directory each time.

```sh
python3 -m upgradeproof plan fixtures/ledger-happy.json
python3 -m upgradeproof run fixtures/ledger-happy.json --out happy-results
python3 -m upgradeproof run fixtures/ledger-breaking.json --out breaking-results
```

Open each directory's `report.html` in a browser. The compatible candidate migrates two accounts totaling 1,250 cents. The breaking candidate exits 1 and reports that its reader received `ledger/1` and accepts only `ledger/2`. Both runs restore the staged legacy bytes. The failure card has a copy button and selectable error text.

```sh
python3 -m upgradeproof report breaking-results/report.json --out failure.html
python3 -m upgradeproof junit breaking-results/report.json --out failure.junit.xml
python3 -m upgradeproof run fixtures/ledger-happy.json --dry-run
```

`report` regenerates the page from saved evidence. `junit` converts the four recorded stages to a JUnit XML `testsuite` for CI test-report ingestion (pass stages produce plain testcases; fail, error, unsupported and skipped map to `<failure>`, `<error>` and `<skipped>`; unsupported verdicts are marked skipped in XML while remaining `unsupported` in UpgradeProof's own status). Converting a valid report exits **0** even when the report's verdict is `fail`, `error` or `unsupported`; invalid input, an existing output path or an I/O error exits **2**. Output files are written completely before the final filename is atomically claimed, and existing files or symlinks are never overwritten. `plan`, `dry-run`, and `run --dry-run` verify the pins without running fixtures or writing results.

## Offline installation

Build a portable file containing the CLI, all four examples, and license notices. Choose a new filename in an existing writable directory. If you already built the file, skip the first command to reuse it.

```sh
python3 tools/build_zipapp.py upgradeproof.pyz
python3 upgradeproof.pyz --version
python3 upgradeproof.pyz examples demo-inputs
python3 upgradeproof.pyz run demo-inputs/surveydelta-archive.json --out survey-results
```

Copy the resulting `upgradeproof.pyz` to a machine with a compatible Python interpreter. This build needs only the standard library. For a console entry point, run `python3 -m pip install .` in a virtual environment. To build a wheel offline on a machine with setuptools and wheel available, run `python3 -m pip wheel --no-index --no-deps --no-build-isolation --wheel-dir dist .`. The installed command is `upgradeproof`. Export its bundled data using `upgradeproof examples demo-inputs`.

## Evidence by recipe

| Recipe in `fixtures/` | What runs | Expected evidence |
| --- | --- | --- |
| `ledger-happy.json` | Two reviewed, pinned PocketLedger fixture programs run as separate processes. | Disk format changes, semantics pass, old digest restored |
| `ledger-breaking.json` | A candidate program that dropped its old reader | Failure at `run-new`, assertion skipped, rollback passes |
| `submitcheck-archive.json` | Data profile over the public v0.1 synthetic ZIP | Three expected members with declared sizes |
| `surveydelta-archive.json` | Data profile over the public v0.1 synthetic XLSX | Three expected questions, preserving option codes `01` and `1` |

The archive recipes establish fixture backward compatibility for UpgradeProof's data readers. Upstream application upgrades require separate execution evidence. [Pinned sources and adapter limits](docs/FORMATS.md)

## Verdicts

| Exit | Meaning |
| --- | --- |
| 0 | Plan validated, export succeeded, or every run stage passed |
| 1 | Known reader rejected an artifact or the semantic expectation failed |
| 2 | Invalid input, pin mismatch, I/O, runtime limit, timeout, or rollback error |
| 3 | Unsupported adapter, profile, or artifact feature |

A run writes both reports for staged failures and unsupported outcomes. A preflight error prints its cause on stderr. Rollback verifies the old bytes in the disposable workspace and rehashes the original recipe, versions, and seed. The CLI accepts fixed operations and typed policies. Only the three reviewed, digest-allowlisted PocketLedger fixtures can execute. Use synthetic inputs for every recipe.

[Schema and authoring guide](docs/SCHEMA.md) · [Recipe schema](schemas/recipe-v1.json) · [Report schema](schemas/report-v1.json)

## Verification

```sh
python3 -B -m unittest discover -s tests -v
python3 -B tools/check_portable.py
python3 -B tools/check_wheel.py
python3 -B tools/benchmark.py
```

The portable check rebuilds twice, exports clean examples, runs all four recipes and compares regenerated HTML to its original bytes. The benchmark includes interpreter startup, execution, restoration and report output. [Verification record](docs/VERIFICATION.md) · [CI workflow](.github/workflows/test.yml)

[MITNC-1.0](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES)

This branch licenses original project material under [MITNC-1.0](LICENSE), to the extent the project can grant those rights. Previously released versions and material with separate notices, including third-party components and vendored snapshots, retain their original terms.
