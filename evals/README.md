# Evaluations

| File | What it measures |
|---|---|
| `test_situations.py` | **A. Support situations** from τ²-bench. Were the right tools called with the exact values, and is the account right afterwards? |
| `test_own_questions.py` | Our own 20 situations: approvals (8), isolation (6), return window (6) |
| `test_parts.py` | **B. Part scores:** search with 60 questions, and three decision checks |

```bash
uv sync --group evals
export DEEPEVAL_TELEMETRY_OPT_OUT=1
uv run deepeval test run evals/test_situations.py
uv run pytest -q evals -n 3
```

## See the results

The dashboard compares saved runs and lists every failed situation with the right answer next to what the agents did:

```bash
uv run python -m support_platform.evals.situations --model openai:<id> --limit 20 --save my-run
uv run python -m support_platform.evals.report        # then open evals/report.html
```

## The oracle

By default the evaluation runs with an **oracle**: a stand-in for the model that reads the answer key. It tests the platform and the evaluation, **not the quality of an AI model**. The evaluation also checks itself: when the oracle skips a change or uses a wrong value, the evaluation has to fail.

For a real score, use a real model:

```bash
EVAL_MODEL=openai:<id> EVAL_LIMIT=20 uv run deepeval test run evals/test_situations.py
```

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
