"""One page with every saved evaluation: evals/report.html.

    uv run python -m support_platform.evals.situations --model openai:<id> --save my-run
    uv run python -m support_platform.evals.report        # then open evals/report.html

It only shows what is in evals/results/. It never calls an AI model.
"""
from __future__ import annotations

import json
from html import escape

from ..core.config import ROOT

RESULTS, PAGE = ROOT / "evals" / "results", ROOT / "evals" / "report.html"
SPLITS = {"practice": "Practice situations, also used while improving the app",
          "unseen": "Unseen situations, never used for a change. The honest score"}
CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#1d2320;--soft:#626b66;--line:#dcdad2;--main:#14614a;--tint:#e4efe9;--bad:#a3341f}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,sans-serif}
main{max-width:960px;margin:0 auto;padding:32px 20px 64px}h1{font-size:28px;margin:0 0 6px}h2{font-size:20px;margin:40px 0 4px}h3{font-size:16px;margin:22px 0 8px;font-weight:600}
p{margin:0 0 12px;max-width:70ch}.soft{color:var(--soft)}.wide{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line)}th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:14px;color:var(--soft);font-weight:600}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.bar{height:10px;min-width:140px;background:var(--line)}.bar i{display:block;height:100%;background:var(--main)}
details{background:var(--card);border:1px solid var(--line);margin-bottom:6px;padding:10px 14px}summary{cursor:pointer}summary b{color:var(--bad);margin-right:8px}
dl{margin:12px 0 0}dt{font-size:14px;color:var(--soft)}dd{margin:0 0 10px;overflow-wrap:anywhere}code{font-size:13px}
"""


def result_row(r: dict) -> str:
    s = r["situations"]
    right, share = sum(x["passed"] for x in s), sum(x["passed"] for x in s) / len(s)
    note = f"<br><span class=soft>{escape(r['note'])}</span>" if r.get("note") else ""
    return (f"<tr><td>{escape(r['setup'])}{note}</td><td><div class=bar><i style='width:{share:.0%}'></i></div></td>"
            f"<td class=n>{right} of {len(s)}</td><td class=n>{share:.0%}</td>"
            f"<td class=n>{sum(x['seconds'] for x in s) / len(s):.0f} s</td></tr>")


def actions(calls: list) -> str:
    return "<br>".join(f"<code>{escape(name)} {escape(json.dumps(args))}</code>" for name, args in calls) or "No change"


def failure(x: dict) -> str:
    return (f"<details><summary><b>{escape(x['id'])}</b>{escape(x['message'][:110])}…</summary><dl>"
            f"<dt>The customer wrote</dt><dd>{escape(x['message'])}</dd><dt>Changes in the answer key</dt><dd>{actions(x['expected'])}</dd>"
            f"<dt>Changes the agents made</dt><dd>{actions(x['got'])}</dd><dt>The reply</dt><dd>{escape(x['reply'])}</dd></dl></details>")


def build() -> str:
    saved = [json.loads(p.read_text()) for p in sorted(RESULTS.glob("*.json"))]
    runs, parts = [r for r in saved if "situations" in r], [r for r in saved if "parts" in r]
    runs.sort(key=lambda r: -sum(x["passed"] for x in r["situations"]) / len(r["situations"]))
    out = ["<h1>Evaluation report</h1><p class=soft>Made from the files in evals/results.</p>",
           "<h2>Support situations</h2><p>Each situation is a customer request with a known right answer. It passes only if the agents made "
           "exactly the right changes and the account is right afterwards. Code decides, not an AI judge.</p>"]
    for split, about in SPLITS.items():
        if rows := [result_row(r) for r in runs if r["split"] == split]:
            out.append(f"<h3>{about}</h3><div class=wide><table><tr><th>Setup<th>Score<th class=n>Passed<th class=n>Share"
                       f"<th class=n>Average time</tr>{''.join(rows)}</table></div>")
    for r in parts:
        rows = "".join(f"<tr><td>{escape(p['part'])}<td>{escape(p['measures'])}<td class=n>{p['score']:.0%}</tr>" for p in r["parts"])
        out.append(f"<h2>Single parts</h2><p>{escape(r['setup'])}, {r['date']}. {escape(r.get('note', ''))}</p><div class=wide><table>"
                   f"<tr><th>Part<th>What it measures<th class=n>Right</tr>{rows}</table></div>")
        out += [f"<p class=soft>Mistake: {escape(m)}</p>" for p in r["parts"] for m in p.get("mistakes", [])]
    for r in runs:
        if wrong := [x for x in r["situations"] if not x["passed"]]:
            out.append(f"<h2>What went wrong: {escape(r['setup'])}</h2><p>{len(wrong)} {r['split']} situations failed on {r['date']}. "
                       f"Open one to compare.</p>{''.join(map(failure, wrong))}")
    return ("<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Evaluation report</title><style>{CSS}</style></head><body><main>{''.join(out)}</main></body></html>")


if __name__ == "__main__":
    PAGE.write_text(build())
    print(f"Open {PAGE}")
