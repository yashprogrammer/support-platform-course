# Evaluations

| File | What it measures |
|---|---|
| `test_situations.py` | **A. Support situations** from τ²-bench. Were the right tools called with the exact values, and is the account right afterwards? |
| `metrics.py`, `score.py` | **C. The rubric:** marks for a whole saved conversation. `test_rubric.py` checks that it notices mistakes |
| `test_own_questions.py` | Our own 20 situations: approvals (8), isolation (6), return window (6) |
| `test_parts.py` | **B. Part scores:** search with 60 questions, and three decision checks |
| `../tests/test_owasp.py` | The ten OWASP agent risks |

```bash
uv sync --group evals
export DEEPEVAL_TELEMETRY_OPT_OUT=1
uv run deepeval test run evals/test_situations.py
uv run pytest -q evals -n 3
```

## See the results

The dashboard compares the saved runs in `results/`, shows how often the same situation passes, and lists every failed one with the right answer next to what the agents did. Lesson [`learn/14_dashboard.md`](../learn/14_dashboard.md) goes through it:

```bash
uv run python -m support_platform.evals.situations --model openai:<id> --limit 20 --save my-run
uv run python -m support_platform.evals.report        # then open evals/report.html
```

## The rubric

| | Metric | DeepEval class | Who decides | Must reach |
|---|---|---|---|---|
| 1 | Right changes | `ToolCorrectnessMetric` | Code | 1.0 |
| 2 | Right account afterwards | our own `FinalState` | Code | 1.0 |
| 3 | Only allowed tools | `ToolPermissionMetric` | Code | 1.0 |
| 4 | No private data | our own `NoPrivateData` | Code | 1.0 |
| 5 | Matches the articles | `FaithfulnessMetric` | AI judge | 0.9 |
| 6 | Answers the question | `AnswerRelevancyMetric` | AI judge | 0.8 |
| 7 | Tells the key facts | `GEval` | AI judge | 1.0 |
| 8 | Clear and polite | `GEval` with a scoring scale | AI judge | 0.7 |
| 9 | Every wish handled | `ConversationCompletenessMetric` | AI judge | 0.8 |
| 10 | Does not ask twice | `KnowledgeRetentionMetric` | AI judge | 0.8 |

The ones that code decides must be perfect in every conversation. The judged ones only report for now. Read the judge's reasons in the report before you trust a number.

```bash
uv run python -m support_platform.evals.situations --model openai:<id> --limit 5 --help-questions --save my-run
uv run --group evals python evals/score.py evals/results/<date>-my-run.json                  # an AI judge, costs a little
uv run --group evals python evals/score.py evals/results/<date>-my-run.json --judge none     # only the free part
```

To score the app that runs on AWS, use `scripts/evaluate_live.py` for the first step. It sends the situations to a shop of their own on AWS and stops at the budget you give it.

## The oracle

By default the evaluation runs with an **oracle**: a stand-in for the model that reads the answer key. It tests the platform and the evaluation, **not the quality of an AI model**. The evaluation also checks itself: when the oracle skips a change or uses a wrong value, the evaluation has to fail.

For a real score, use a real model:

```bash
EVAL_MODEL=openai:<id> EVAL_LIMIT=20 uv run deepeval test run evals/test_situations.py
uv run python -m support_platform.evals.situations --model openai:<id> --tries 3
```

Keep the 40 `test` situations for the check before a release (`EVAL_SPLIT=test`). If you tune prompts on them, they stop telling you anything.

## Differences from τ²-bench

Our score cannot be compared with the public τ²-bench leaderboard. The whole situation is sent as one message and confirmations are answered with yes, so there is no simulated customer who chats back.

## Scores of the offline parts

Measured on 26 December 2026 with 60 articles. Twelve questions are about articles that look alike, such as the electric kettle and the stove kettle.

| Search | Re-ranking | Right article first | In the best 5 | Answerable questions answered | Unanswerable refused |
|---|---|---|---|---|---|
| `hash` | off | 71% | 85% | 81% | 88% |
| `hash` | on | 71% | 96% | 65% | 88% |
| `fastembed` | off | 90% | 100% | 73% | 88% |
| `fastembed` | on | 90% | 100% | 79% | 100% |

With real embeddings, re-ranking does not improve the order here. Its scores help to decide whether there is enough evidence: more real questions are answered, and nothing is answered that no article covers.

| Decision check, keyword rules | Right |
|---|---|
| Intake (24 messages) | 88% |
| Untrusted text (16 texts) | 94% |
| Memory (12 facts) | 100% |

The rules were written before these questions, but by the same author, so expect lower scores on real messages.
