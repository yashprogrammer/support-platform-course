# 03 · First evals

"It looked fine" is how bad agents go live. We give the agent 25 real support situations with known right results, and count.

## Learn it first

Open `learn/03_scores.ipynb`. You give the agent of lesson 02 five situations and count: 3 of 5. You repair it and count again: 5 of 5. Then the same with DeepEval.

## What we build

```mermaid
flowchart LR
    S["Situation: a message + the right changes"] --> F["Fresh shop"] --> A["Our agent"]
    A --> T{"Right tools, exact values?"} --> P["Passed / failed"]
    A --> O{"Shop as it should be?"} --> P
```

We do not judge the words. There are a hundred good ways to say "it is cancelled", but only one right state of the shop.

| File | Job |
|---|---|
| `src/support_platform/evals/situations.py` | Runs a situation and compares the result. **Read this one** |
| `evals/test_situations.py` | The same as a DeepEval suite |
| `src/support_platform/evals/report.py` | A page with every failed situation |
| `data/tau2/tasks.json` | The situations. 25 of the 74 for practice need only the tools we have |

## Try it

Free, without a key:

```bash
uv run python -m support_platform.evals.situations
```

It says 25 of 25. That is **not** the score of an AI: the "oracle" copies the answer key through our tools. It proves that the shop can carry out every right answer. Now break it, and see if the evaluation notices:

```bash
uv run python -m support_platform.evals.situations --spoil wrong_value
```

With a real model:

```bash
uv run python -m support_platform.evals.situations --model openai:gpt-6-luna --save first
uv run python -m support_platform.evals.report
```

Then open `evals/report.html`.

### What we measured

On 26 December 2026, one try each:

| Model | Passed |
|---|---|
| `gpt-6-luna`, small and cheap | 22 of 25 |
| `gpt-6.2-sol`, large | 6 of the first 8 |

**Our first run said 9 of 25, and 1 of 8 for the large model.** We read the failed situations, and the agent was not the problem. Our test customer never said their name, and it stopped answering when the agent wrote "Please confirm" without a question mark. A low score can mean a bad agent or a bad evaluation. Always read the failures before you change anything.

## Tests

```bash
uv run pytest -q                 # code: right or wrong
uv run pytest -q evals -n 3      # behaviour: a score
```

They run separately, because `evals/` uses DeepEval's own runner.

## On AWS, this becomes…

…the same command, run by GitHub before each release (14 and 20).

## Still open

| Problem | Solved in |
|---|---|
| One pass can be luck. The same situation may fail the next time | 14 Release gate |
| We look at the same situations while we improve the agent, so the score gets too friendly | 14 Release gate |
