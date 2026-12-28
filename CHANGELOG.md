# Changelog

## 1.1.0

- Round 2: HTML reports for failed `assert` stages now include a bounded, escaped table of path-level semantic differences (type-strict for booleans vs integers), while passing and pre-assert failure HTML bytes remain unchanged.

- Added `upgradeproof junit RESULT.json --out NEW_XML` to export the four ordered stages as a deterministic JUnit XML testsuite for CI. XML 1.0-invalid control characters are stripped; successful conversion returns 0 independently of the report verdict, and invalid input or an existing target returns 2 without leaving partial files.
- Fixed `plan` / `run --dry-run` failing with exit 2 under legacy `PYTHONIOENCODING` (such as `ascii:strict` or `cp1252`) when recipe text contains non-encodable characters; JSON now falls back to ASCII escapes cleanly before writing to stdout.
- Hardened `report` HTML regeneration against partial files and overwrite races by writing a complete sibling temporary file and atomically linking it to the new target name.
