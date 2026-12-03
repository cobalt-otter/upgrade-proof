"""Render saved evidence into a portable, network-free HTML report."""
import base64
import hashlib
import html
import json
from pathlib import Path

STAGES = ("prepare-old", "run-new", "assert", "rollback")
VERDICTS = {"pass", "fail", "error", "unsupported"}
LABELS = {
    "prepare-old": "Prepare legacy artifact",
    "run-new": "Open in candidate",
    "assert": "Compare semantics",
    "rollback": "Restore legacy bytes",
}
SCRIPT = """
const button = document.getElementById('copy');
const field = document.getElementById('failure');
if (button && field) {
  button.addEventListener('click', async () => {
    field.focus();
    field.select();
    let copied = false;
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(field.value);
        copied = true;
      }
    } catch (error) {}
    if (!copied) {
      try { copied = document.execCommand('copy'); } catch (error) {}
    }
    document.getElementById('copy-status').textContent =
      copied ? 'Copied.' : 'Text selected. Use your system copy shortcut.';
  });
}
"""
STYLE = """
:root{color-scheme:light;--ink:#172e36;--muted:#445e67;--line:#cbd9da;--green:#075846;
--bg:#f4f6f2;--paper:#fffefa;--red:#9b2d21;--mono:ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}body{background:var(--bg);color:var(--ink);font:16px/1.55 Inter,-apple-system,
BlinkMacSystemFont,"Segoe UI",sans-serif;margin:0}main,header>div{max-width:1050px;margin:auto}
header{background:var(--ink);color:white}header>div{padding:15px 32px;display:flex;gap:14px;align-items:center}
.mark{width:22px;height:22px;display:inline-block;border:2px solid #88dfb6;border-radius:3px;position:relative}
.mark:after{content:"";display:block;width:9px;height:5px;border:solid #88dfb6;border-width:0 0 2px 2px;
transform:rotate(-45deg);margin:5px 4px}header small{color:#c5dadf;margin-left:auto}
main{padding:36px 32px 56px}h1{font-size:clamp(30px,4vw,50px);line-height:1.12;letter-spacing:-.035em;
margin:13px 0}h2{font-size:23px;line-height:1.25;letter-spacing:-.02em;margin:0 0 14px}h3{margin:6px 0;font-size:18px}
p{margin:6px 0 12px}.muted,small{color:var(--muted)}.hero{padding-bottom:22px;border-bottom:2px solid var(--ink)}
.pill{display:inline-block;border:1px solid currentColor;border-radius:20px;padding:2px 10px;font:600 12px/1.6 var(--mono);
text-transform:uppercase;letter-spacing:.04em;color:#42545c;background:#f4f6f4}.pass{color:var(--green);background:#e6f7ed}
.fail,.error{background:#ffede7;color:var(--red)}.unsupported{background:#fff3cf;color:#77530a}
section{margin-top:30px}.grid{display:grid;gap:12px;grid-template-columns:repeat(2,minmax(0,1fr))}
.card,.panel{background:var(--paper);border:1px solid var(--line);border-radius:8px;padding:17px 19px;min-width:0}
.cardtop,.copyrow{display:flex;gap:12px;align-items:center;justify-content:space-between}.cardtop code{color:var(--muted)}
p,code,pre,td,dd{overflow-wrap:anywhere}code,pre,textarea{font-family:var(--mono);font-size:13px}
pre{white-space:pre-wrap;margin:6px 0 0;line-height:1.6}table{border-collapse:collapse;width:100%;text-align:left}
th,td{padding:8px 8px 8px 0;border-bottom:1px solid var(--line);vertical-align:top}
tr:last-child td{border-bottom:0}th{font-size:13px;color:var(--muted)}.digest{font-size:12px;word-break:break-all}
.failure{border-left:4px solid var(--red)}textarea{background:#f8f8f3;color:var(--ink);width:100%;min-height:82px;
border:1px solid var(--line);border-radius:5px;padding:10px;resize:vertical}button{background:var(--ink);color:white;
padding:8px 13px;border-radius:5px;border:0;cursor:pointer;font-weight:600}button:focus-visible,textarea:focus-visible{
outline:3px solid #017863;outline-offset:2px}summary{cursor:pointer;font-weight:600}details{margin-top:12px}
@media(max-width:650px){main,header>div{padding-left:16px;padding-right:16px}.grid{grid-template-columns:1fr}
.card,.panel{padding:14px}th,td{font-size:13px}.copyrow{flex-wrap:wrap}}
@media print{body{background:white}main{padding:14px}section,.card,.panel{break-inside:avoid}button{display:none}}
"""


def _validate(report):
    if not isinstance(report, dict) or type(report.get("schema")) is not int or report["schema"] != 1:
        raise ValueError("expected an UpgradeProof report with schema 1")
    for key in ("name", "adapter", "evidence", "status"):
        if not isinstance(report.get(key), str):
            raise ValueError(f"invalid report field: {key}")
    if report["status"] not in VERDICTS:
        raise ValueError("unknown report status")
    stages = report.get("stages")
    if not isinstance(stages, list) or len(stages) != len(STAGES):
        raise ValueError("report needs the four ordered stage results")
    for stage, name in zip(stages, STAGES):
        if (not isinstance(stage, dict) or stage.get("name") != name
                or not isinstance(stage.get("status"), str)
                or stage["status"] not in VERDICTS | {"skipped"}
                or not isinstance(stage.get("detail"), str)):
            raise ValueError(f"invalid report stage: {name}")
    for key in ("inputs", "hashes", "expect"):
        if not isinstance(report.get(key), dict):
            raise ValueError(f"invalid report field: {key}")
    for role in ("old", "new", "seed"):
        item = report["inputs"].get(role)
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("path", "sha256")):
            raise ValueError(f"invalid report input: {role}")


def read_result(path):
    from .engine import _json_object, _read_regular

    return _json_object(_read_regular(Path(path), 2 * 1024 * 1024, "saved report"), "saved report")


def _escape(value):
    return html.escape(str(value), quote=True)


def _pill(status):
    return f'<span class="pill {status}">{status}</span>'


def _json(value):
    return _escape(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def _account_balances(report):
    balances = report.get("account_balances")
    if not isinstance(balances, dict):
        return None
    for phase in ("before", "after"):
        values = balances.get(phase)
        if not isinstance(values, dict) or any(type(cents) is not int for cents in values.values()):
            return None
    return balances


def _has_pass_evidence(report, balances):
    """Check the evidence recorded by a run before presenting its saved pass."""
    from .engine import _PIN

    before, candidate, _, rollback = report["stages"]
    hashes = report["hashes"]
    if (any(stage["status"] != "pass" for stage in report["stages"])
            or report.get("source_unchanged") is not True
            or candidate.get("semantic_source") != "staged-artifact"):
        return False
    checkpoints = ((before, "legacy_before"), (candidate, "legacy_after"), (rollback, "restored"))
    for stage, checkpoint in checkpoints:
        digest = hashes.get(checkpoint)
        if not isinstance(digest, str) or not _PIN.fullmatch(digest) or stage.get("sha256") != digest:
            return False
    sources = report.get("source_hashes_after")
    pins = {role: report["inputs"][role]["sha256"] for role in ("old", "new", "seed")}
    pins["recipe"] = report.get("recipe_sha256")
    if not isinstance(sources, dict) or hashes.get("seed") != pins["seed"]:
        return False
    for role, pin in pins.items():
        if not isinstance(pin, str) or not _PIN.fullmatch(pin) or sources.get(role) != pin:
            return False
    if hashes["legacy_before"] != hashes["restored"]:
        return False
    actual = report.get("normalized")
    if (not isinstance(actual, dict)
            or json.dumps(actual, sort_keys=True) != json.dumps(report["expect"], sort_keys=True)):
        return False
    if report["adapter"] == "fixture-ledger":
        if not balances or not balances["before"] or balances["before"] != balances["after"]:
            return False
        amounts = balances["after"]
        return (actual.get("accounts") == sorted(amounts)
                and type(actual.get("balance_cents")) is int
                and actual["balance_cents"] == sum(amounts.values()))
    return report["adapter"] in ("surveydelta", "submitcheck")


def _balance_table(balances):
    before, after = balances["before"], balances["after"]
    rows = []
    for account in sorted(before.keys() | after.keys()):
        previous, current = before.get(account, "Missing"), after.get(account, "Missing")
        rows.append(f'<tr><th scope="row">{_escape(account)}</th><td>{previous}</td><td>{current}</td></tr>')
    return ('<section><h2>Account balances</h2><div class="panel"><table><thead><tr>'
            '<th>Account</th><th>Legacy (cents)</th><th>Candidate (cents)</th></tr></thead><tbody>'
            + "".join(rows) + '</tbody></table></div></section>')


def render(report):
    _validate(report)
    escape = _escape
    title = escape(report["name"])
    sections = []
    balances = _account_balances(report) if report["adapter"] == "fixture-ledger" else None
    verdict = (_pill(report["status"]) if report["status"] != "pass"
               else '<span class="pill pass">Recorded pass</span>')
    if report["status"] == "pass" and not _has_pass_evidence(report, balances):
        verdict = '<span class="pill unsupported">Review required</span>'
        sections.append('<section class="panel"><h2>Saved pass needs verification</h2>'
                        '<p>This record has incomplete or inconsistent evidence. Run the pinned recipe '
                        'again to verify the candidate. The stages below show the recorded result.</p></section>')
    failures = [s for s in report["stages"] if s["status"] in ("fail", "error", "unsupported")]
    if failures:
        failure = "\n".join(f"{s['name']} [{s['status']}]: {s['detail']}" for s in failures)
        sections.append(f'''<section class="panel failure" aria-labelledby="fail-title">
<h2 id="fail-title">Failing step</h2><textarea id="failure" aria-label="Failing step details" readonly>{escape(failure)}</textarea>
<div class="copyrow"><button id="copy" type="button">Copy failing step</button>
<small role="status" id="copy-status"></small></div></section>''')
    cards = []
    for stage in report["stages"]:
        name = stage["name"]
        artifact = ""
        if isinstance(stage.get("artifact"), str) and type(stage.get("bytes")) is int:
            artifact = f'<small><code>{escape(stage["artifact"])}</code> · {stage["bytes"]:,} bytes</small>'
        cards.append(f'''<article class="card"><div class="cardtop"><code>{name}</code>{_pill(stage["status"])}</div>
<h3>{LABELS[name]}</h3><p>{escape(stage["detail"])}</p>{artifact}</article>''')
    sections.append('<section><h2>Execution stages</h2><div class="grid">' + "".join(cards) + '</div></section>')
    actual = "Unavailable" if report.get("normalized") is None else _json(report["normalized"])
    observed_heading = "Observed"
    if report["stages"][1].get("semantic_source") == "staged-artifact":
        observed_heading = "Observed in the staged candidate file"
    sections.append(f'''<section><h2>Semantic comparison</h2><div class="grid">
<div class="panel"><h3>Expected</h3><pre>{_json(report["expect"])}</pre></div>
<div class="panel"><h3>{observed_heading}</h3><pre>{actual}</pre></div></div></section>''')
    if balances is not None:
        sections.append(_balance_table(balances))
    rows = []
    for key, label in (("legacy_before", "Prepared legacy artifact"), ("legacy_after", "After candidate"),
                       ("restored", "After rollback")):
        digest = report["hashes"].get(key) or "Unavailable"
        rows.append(f'<tr><td>{label}</td><td><code class="digest">{escape(digest)}</code></td></tr>')
    unchanged = {True: "Verified unchanged", False: "Changed or unverifiable"}.get(
        report.get("source_unchanged") if isinstance(report.get("source_unchanged"), bool) else None, "Unavailable"
    )
    sections.append('''<section><h2>Artifact and restoration</h2><div class="panel"><table>
<thead><tr><th>Checkpoint</th><th>SHA-256</th></tr></thead><tbody>''' + "".join(rows) +
                    f'</tbody></table><p><strong>Original input check</strong> · {unchanged}</p></div></section>')
    pins = []
    for role in ("old", "new", "seed"):
        item = report["inputs"][role]
        pins.append(f'<tr><td>{role}</td><td><code>{escape(item["path"])}</code></td>'
                    f'<td><code class="digest">{escape(item["sha256"])}</code></td></tr>')
    sections.append('''<section><details class="panel"><summary>Pinned inputs</summary><table>
<thead><tr><th>Role</th><th>Local path</th><th>SHA-256</th></tr></thead><tbody>''' +
                    "".join(pins) + '</tbody></table></details></section>')
    script_hash = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    csp = (f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{script_hash}'; "
           "base-uri 'none'; form-action 'none'")
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}"><title>{title} | UpgradeProof</title><style>{STYLE}</style></head>
<body><header><div><span aria-hidden="true" class="mark"></span><b>UpgradeProof</b><small>Offline evidence report</small></div></header>
<main><div class="hero">{verdict}<h1>{title}</h1><p>{escape(report["evidence"])}</p>
<small>Adapter <code>{escape(report["adapter"])}</code> · Report schema 1</small></div>{"".join(sections)}</main>
<script>{SCRIPT}</script></body></html>
'''
