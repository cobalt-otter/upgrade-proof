# Verification record

## Candidate evidence checks in 1.0.1

On macOS with Python 3.9.6, the 40-test suite exercised a changed candidate file, an equal-total account imbalance, a missing zero-balance account and incomplete saved evidence. A fresh synthetic ledger passed through the CLI with repeated entries, a zero balance and a negative balance. The portable build and installed wheel both ran all four example recipes. Headless Microsoft Edge loaded the saved compatible report and its two balance rows.

## Version 1.0.0 local release checks

The local acceptance run used macOS 27.2.1 on Apple Silicon (arm64), system Python 3.9.6, and the source CLI. Both the portable build and the wheel were exercised from a disposable directory outside the source checkout.

| Check | Observed result |
| --- | --- |
| Unit and CLI tests | 33 passed, including content pins, synthetic declarations, timeout, immutable input, rollback, normalized differences, unsupported features, deterministic output and report rendering |
| Clean wheel | Built using installed setuptools and wheel with network indexes disabled. Installed only UpgradeProof into a fresh virtual environment. The console entry point exported the four examples and produced the expected verdicts. |
| Portable app | Repeated standard-library builds produced identical bytes. Each exported recipe passed preflight. The runs returned 0, 1, 0 and 0 for compatible ledger, breaking ledger, SubmitCheck and SurveyDelta. Saved JSON regenerated identical HTML. |
| Browser | Actual Safari on this Mac opened the failure report through a local file URL. It displayed four stage verdicts, the rejection text and restored digest. Selecting **Copy failing step** selected the exact message and displayed **Copied.** |
| Public artifacts | Both pinned historical seeds round-tripped with unchanged original hashes. The ZIP reader observed three files. The XLSX reader preserved Chinese wording and distinguished the codes `01` and `1`. |

The compatible ledger had the following SHA-256 values.

| Observation | Digest |
| --- | --- |
| Old artifact and rollback | `973947a2b068ceb1c60b38db43ddd4d384796d5d2a5ef5b80eb4be1174dab81b` |
| After compatible migration | `f93206bf03ee8e9f8ffda09b122b5cd1b18f98edbcd895cccdb455c95a511905` |

The intentionally incompatible reader exited 1 with `E_FORMAT: new reader accepts ledger/2; received ledger/1`. Its semantic assertion was skipped. Its rollback passed. [Compatible JSON](demo-compatible/report.json) · [Breaking JSON](demo-breaking/report.json)

## Timing

Command: `python3 -B tools/benchmark.py --runs 15`. Each observation launched a fresh interpreter. One warm-up was excluded per recipe. Job times include staging, both adapters or fixture processes, assertion, source verification, rollback, and writing both reports. The 95th percentile uses the nearest-rank method.

| Job | Median | p95 |
| --- | ---: | ---: |
| CLI help | 26.8 ms | 30.9 ms |
| PocketLedger compatible | 127.0 ms | 137.8 ms |
| SurveyDelta historic XLSX | 146.5 ms | 149.1 ms |

## Scope

The hosted workflow runs the full suite and the portable smoke test on Linux, macOS, and Windows. It checks CLI output bytes against the bundled reference reports. GitHub records each matrix job against its commit. [Compatibility runs](https://github.com/cobalt-otter/upgrade-proof/actions/workflows/test.yml)

The local browser check covers Safari desktop. Mobile browsers and assistive-technology user studies were outside the local checks. The historical adapters validate compatibility with the named public v0.1 fixtures. Actual upstream v0.1-to-v1.0 application upgrades remain unverified.
