"""Score a saved run with the rubric in evals/metrics.py.

    uv run --group evals python evals/score.py evals/results/<file>.json
    uv run --group evals python evals/score.py evals/results/<file>.json --judge none      # only the free part

The agents do not run again. So you can change a metric, or ask another judge, and pay
only for the judge. The marks are saved in the same file, and evals/report.html shows them.
"""
import argparse
import json
import pathlib
from concurrent.futures import ThreadPoolExecutor

from metrics import Judge, gates, quality


def score(case: dict, judge: Judge | None) -> dict:
    out = {}
    for name, (metric, test_case) in {**gates(case), **(quality(case, judge) if judge else {})}.items():
        try:
            metric.measure(test_case, _show_indicator=False)
            out[name] = {"score": round(float(metric.score), 3), "ok": bool(metric.is_successful()), "reason": str(metric.reason or "")}
        except Exception as e:  # noqa: BLE001 - one broken answer of the judge must not lose the other marks
            out[name] = {"score": None, "ok": None, "reason": f"Not scored: {type(e).__name__}: {str(e)[:300]}"}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", type=pathlib.Path)
    ap.add_argument("--judge", default="openai:gpt-6-luna", help="another model than the agents use, or: none")
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    run = json.loads(a.file.read_text())
    cases = run["situations"]
    if not all("turns" in c for c in cases):
        raise SystemExit("This run was saved before the rubric, so it has only the last reply. Make a new one.")
    judge = None if a.judge == "none" else Judge(a.judge)
    with ThreadPoolExecutor(a.jobs) as pool:
        for case, scores in zip(cases, pool.map(lambda c: score(c, judge), cases), strict=True):
            case["scores"] = {**case.get("scores", {}), **scores}          # without a judge, its earlier marks stay
    if judge or "judge" not in run:
        run["judge"], run["judge_dollars"] = a.judge, round(judge.dollars, 4) if judge else 0
    a.file.write_text(json.dumps(run, indent=1, ensure_ascii=False))
    for name in dict.fromkeys(n for c in cases for n in c["scores"]):
        marks = [c["scores"][name] for c in cases if name in c["scores"] and c["scores"][name]["score"] is not None]
        if marks:
            print(f"{name:26} {sum(m['score'] for m in marks) / len(marks):.2f}   reached in {sum(m['ok'] for m in marks)} of {len(marks)}")
    lost = [c["id"] for c in cases for s in c["scores"].values() if s["score"] is None]
    print(f"judge {a.judge}: ${run['judge_dollars']:.3f}" + (f", {len(lost)} marks are missing: {lost}" if lost else ""))


if __name__ == "__main__":
    main()
