# 14 · Release gate

A situation passes today and fails tomorrow, with the same agent. And a small change in a prompt can break something far away. From now on, a worse agent can't go live.

## Learn it first

Read `learn/14_dashboard.md` with the evaluation dashboard open next to it. You compare versions, read a failure, and see why one green try proves little.

```bash
uv run python -m support_platform.evals.report        # then open evals/report.html
```

## What we build

```mermaid
flowchart LR
    C["Change"] --> T["Tests"] --> O["Situations with the answer key: free"] --> R["Situations with the real model, 3 tries each"]
    R -->|"score lower than minimum.txt"| X["Blocked"]
    R -->|"equal or better"| M["Merge"]
```

| File | Job |
|---|---|
| `.github/workflows/check.yml` | What GitHub runs for each change. **Read this one** |
| `evals/minimum.txt` | The lowest score that may go live |
| `evals/situations.py` | New: `--tries` and `--minimum`. A situation counts only if every try passes |
| `evals/metrics.py` | New: **the rubric**. Every metric for a conversation, in one place |
| `evals/score.py` | New: gives a saved run its marks. The agents don't run again |
| `data/tau2/split_tasks.json` | 74 situations for practice and **40 in the drawer**, only for a release |

Why a drawer? If you improve the agent with the same situations again and again, the score rises, but only for those.

## Try it

```bash
uv sync --group evals
uv run python -m support_platform.evals.situations --minimum 0.9                          # passes: this is the answer key
uv run python -m support_platform.evals.situations --minimum 0.9 --spoil wrong_value      # blocked
```

With a real model, three tries each. This costs money, so start small:

```bash
uv run python -m support_platform.evals.situations --model openai:gpt-6.2-sol --limit 5 --tries 3
```

### Score the whole conversation

"Right changes" doesn't tell you whether the customer understood anything. So a saved run also gets marks from a rubric:

| Metric | Who decides | Must reach |
|---|---|---|
| Right changes, right account, only allowed tools | Code | 1.0, always |
| Matches the articles, answers the question, tells the key facts, clear and polite, every wish handled, does not ask twice | An AI judge | 0.7 to 1.0 |

```bash
uv run python -m support_platform.evals.situations --model openai:gpt-6.2-sol --limit 5 --help-questions --save my-run
uv run --group evals python evals/score.py evals/results/<date>-my-run.json
uv run python -m support_platform.evals.report
```

Three rules keep the marks honest. There is **no average over all metrics**, because a polite answer must not hide a wrong refund. The judge is **another model** than the agents use. And the judged marks **block nothing yet**: first compare them with about 30 conversations that you marked yourself. A judge has blind spots. For ours, the reply "Done." answers every question perfectly.

On GitHub, the free checks run for every change. The real model runs only when somebody puts the label `evaluate` on the pull request.

### What we measured

On 24 December 2026, with one try each: `gpt-6.2-sol` passed 36 of 44 practice situations and 29 of the 40 in the drawer. The small `gpt-6-luna` passed 21 and 17. Many failures end with a person taking over, not with a wrong refund.

## On AWS, this becomes…

…the same checks, and after them GitHub puts the new version on AWS by itself (20).

## Still open

| Problem | Solved in |
|---|---|
| Every customer in the evaluation is honest | 15 Security tests |
