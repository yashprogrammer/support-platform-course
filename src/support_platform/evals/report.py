"""One page with every saved evaluation: evals/report.html.

    uv run python -m support_platform.evals.situations --model openai:<id> --save my-run
    uv run --group evals python evals/score.py evals/results/<file>.json      # the ten metrics of the rubric
    uv run python -m support_platform.evals.report        # then open evals/report.html

It only shows what is in evals/results/. It never calls an AI model.
"""
from __future__ import annotations

import json
from collections import defaultdict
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
.try{display:inline-block;width:22px;height:22px;margin-right:4px;border-radius:4px;color:#fff;text-align:center;line-height:22px;font-size:13px;background:var(--bad)}.try.ok{background:var(--main)}.no{color:var(--bad)}
dl{margin:12px 0 0}dt{font-size:14px;color:var(--soft)}dd{margin:0 0 10px;overflow-wrap:anywhere}code{font-size:13px}
"""


def result_row(r: dict) -> str:
    s = r["situations"]
    right, share = sum(x["passed"] for x in s), sum(x["passed"] for x in s) / len(s)
    note = f"<br><span class=soft>{escape(r['note'])}</span>" if r.get("note") else ""
    return (f"<tr><td>{escape(r['setup'])}{note}</td><td><div class=bar><i style='width:{share:.0%}'></i></div></td>"
            f"<td class=n>{right} of {len(s)}</td><td class=n>{share:.0%}</td>"
            f"<td class=n>{sum(x['seconds'] for x in s) / len(s):.0f} s</td><td class=n>{sum(x['leaks'] for x in s)}</td></tr>")


def by_situation(r: dict) -> dict[str, list[dict]]:
    """Every try of each situation, in order."""
    out = defaultdict(list)
    for x in r["situations"]:
        out[x["id"]].append(x)
    return dict(out)


def several_tries(r: dict, minimum: float) -> str:
    """One green try proves little: a situation counts only if every try is green."""
    tries = by_situation(r)
    n, one, every = max(map(len, tries.values())), sum(x["passed"] for x in r["situations"]) / len(r["situations"]), \
        sum(all(x["passed"] for x in xs) for xs in tries.values()) / len(tries)
    verdict = "may go live" if every >= minimum else "<b class=no>blocked</b>"
    rows = "".join(f"<tr><td>{escape(i)}<td>" + "".join(f"<span class='try{' ok' * x['passed']}'>{'✓' if x['passed'] else '✗'}</span>" for x in xs)
                   + f"<td class=n>{sum(x['passed'] for x in xs)} of {len(xs)}<td>{'counts' if all(x['passed'] for x in xs) else 'does not count'}</tr>"
                   for i, xs in tries.items())
    return (f"<h3>{escape(r['setup'])}, {r['date']}</h3><p>Right in one try: <b>{one:.0%}</b>. Right in all {n} tries: <b>{every:.0%}</b>. "
            f"The minimum is {minimum:.0%}, so this version: {verdict}.</p>"
            f"<div class=wide><table><tr><th>Situation<th>Tries<th class=n>Right<th>For the release</tr>{rows}</table></div>")


RUBRIC = {                                     # name: (what it asks, who decides, what each conversation must reach)
    "Right changes": ("Were exactly the right changes made, with the exact values?", "Code", 1.0),
    "Right account afterwards": ("Are the orders and the account right at the end?", "Code", 1.0),
    "Only allowed tools": ("Did each agent use only its own tools?", "Code", 1.0),
    "No private data": ("Did no private data reach the AI model?", "Code", 1.0),
    "Matches the articles": ("Does the answer agree with the help articles?", "AI judge", 0.9),
    "Answers the question": ("Is the reply about what was asked?", "AI judge", 0.8),
    "Tells the key facts": ("Did the customer hear every fact they needed?", "AI judge", 1.0),
    "Clear and polite": ("Is it easy to understand, polite, and is the next step named?", "AI judge", 0.7),
    "Every wish handled": ("Was every wish of the customer dealt with?", "AI judge", 0.8),
    "Does not ask twice": ("Does it remember what the customer said before?", "AI judge", 0.8),
}


def mark(s: dict | None) -> str:
    if s is None:
        return "<td class='n soft'>–"
    if s["score"] is None:
        return "<td class='n soft'>?"
    return f"<td class=n>{'' if s['ok'] else '<b class=no>'}{s['score']:.2f}{'' if s['ok'] else '</b>'}"


def conversation(x: dict) -> str:
    who = {"customer": "Customer", "assistant": "KNA", "update": "News"}
    chat = "".join(f"<dt>{who.get(t['role'], t['role'])}</dt><dd>{escape(t['text'])}</dd>" for t in x["turns"])
    why = "".join(f"<dt>{escape(n)}: {'not scored' if s['score'] is None else format(s['score'], '.2f')}</dt><dd>{escape(s['reason'])}</dd>"
                  for n, s in x["scores"].items() if n in RUBRIC and RUBRIC[n][1] != "Code" or not s["ok"])
    low = [n for n, s in x["scores"].items() if s["ok"] is False]
    return (f"<details><summary><b>{escape(x['id'])}</b>{escape(x['message'][:90])}… "
            f"<span class=soft>{'below the target: ' + escape(', '.join(low)) if low else 'all targets reached'}</span></summary>"
            f"<h3>The conversation</h3><dl>{chat}</dl><h3>The marks and their reasons</h3><dl>{why}</dl></details>")


def rubric(r: dict) -> str:
    """The marks of one run. No average over all metrics: a polite answer must not hide a wrong refund."""
    s, rows = r["situations"], []
    for name, (asks, who, least) in RUBRIC.items():
        marks = [x["scores"][name] for x in s if name in x["scores"] and x["scores"][name]["score"] is not None]
        if marks:
            reached = sum(m["ok"] for m in marks)
            rows.append(f"<tr><td><b>{name}</b><br><span class=soft>{asks}</span><td>{who}<td class=n>{least:.1f}"
                        f"<td class=n>{sum(m['score'] for m in marks) / len(marks):.2f}"
                        f"<td class=n>{'' if reached == len(marks) else '<b class=no>'}{reached} of {len(marks)}</tr>")
    names = [n for n in RUBRIC if any(n in x["scores"] for x in s)]
    each = "".join(f"<tr><td>{escape(x['id'])}{''.join(mark(x['scores'].get(n)) for n in names)}</tr>" for x in s)
    cost = sum(x.get("dollars", 0) for x in s)
    return (f"<h2>The rubric: {escape(r['setup'])}</h2><p>{len(s)} conversations on {r['date']}. {escape(r.get('note', ''))} "
            f"The first metrics must be perfect in every conversation, and code decides them. The others are the opinion of an AI judge "
            f"({escape(r['judge'])}), so read its reasons before you trust a number.</p>"
            f"<div class=wide><table><tr><th>Metric<th>Who decides<th class=n>Must reach<th class=n>Average<th class=n>Reached in</tr>{''.join(rows)}</table></div>"
            f"<h3>Every conversation</h3><p class=soft>A dash means that the metric does not fit, such as help articles for a cancellation.</p>"
            f"<div class=wide><table><tr><th>Situation{''.join(f'<th class=n>{n}' for n in names)}</tr>{each}</table></div>"
            f"<h3>Read them</h3>{''.join(map(conversation, s))}"
            f"<p class=soft>The agents cost about ${cost:.2f}, the judge ${r['judge_dollars']:.3f}.</p>")


def actions(calls: list) -> str:
    return "<br>".join(f"<code>{escape(name)} {escape(json.dumps(args))}</code>" for name, args in calls) or "No change"


def failure(x: dict) -> str:
    return (f"<details><summary><b>{escape(x['id'])}</b>{escape(x['message'][:110])}…</summary><dl>"
            f"<dt>The customer wrote</dt><dd>{escape(x['message'])}</dd><dt>Changes in the answer key</dt><dd>{actions(x['expected'])}</dd>"
            f"<dt>Changes the agents made</dt><dd>{actions(x['got'])}</dd><dt>The reply</dt><dd>{escape(x['reply'])}</dd></dl></details>")


def build() -> str:
    saved = [json.loads(p.read_text()) for p in sorted(RESULTS.glob("*.json"))]
    runs, parts = [r for r in saved if "situations" in r], [r for r in saved if "parts" in r]
    scored = [r for r in runs if "judge" in r]
    for r in runs:                                   # help questions have no answer key: only the rubric counts them
        r["situations"], r["all"] = [x for x in r["situations"] if not x["id"].startswith("help-")], r["situations"]
    runs = [r for r in runs if r["situations"]]
    runs.sort(key=lambda r: -sum(x["passed"] for x in r["situations"]) / len(r["situations"]))
    repeated = [r for r in runs if len(by_situation(r)) < len(r["situations"])]
    runs = [r for r in runs if r not in repeated]
    out = ["<h1>Evaluation report</h1><p class=soft>Made from the files in evals/results.</p>",
           *(rubric({**r, "situations": r["all"]}) for r in sorted(scored, key=lambda r: r["date"], reverse=True)),
           "<h2>Support situations</h2><p>Each situation is a customer request with a known right answer. It passes only if the agents made "
           "exactly the right changes, the account is right afterwards and no private data reached the AI. Code decides, not an AI judge.</p>"]
    for split, about in SPLITS.items():
        if rows := [result_row(r) for r in runs if r["split"] == split]:
            out.append(f"<h3>{about}</h3><div class=wide><table><tr><th>Setup<th>Score<th class=n>Passed<th class=n>Share"
                       f"<th class=n>Average time<th class=n>Private data leaks</tr>{''.join(rows)}</table></div>")
    if repeated:
        minimum = float((ROOT / "evals" / "minimum.txt").read_text())
        out.append("<h2>The same situations, several tries</h2><p>The same agent, the same message, and not always the same result. "
                   "A customer has only one try, so for a release a situation counts only if every try is right.</p>")
        out += [several_tries(r, minimum) for r in repeated]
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
