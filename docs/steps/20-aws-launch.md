# 20 · Launch

The platform runs. Now we make it something you can own: releases without a laptop, alarms that reach you, and proof that it survives trouble.

## What we add

| Part | What it does |
|---|---|
| Deployment from GitHub | After the checks pass on `main`, GitHub puts the new version on AWS. No AWS key is stored there |
| Six alarms | An email when a worker crashes, a message keeps failing, the API fails, customers wait too long, the AI provider fails, or we run out of machines |
| Load test | Many customers at the same moment |
| Crash drill | A worker is killed in the middle of a refund, on AWS |

```mermaid
flowchart LR
    G["GitHub: main"] --> C["Checks"] --> D["Deploy"] --> A["AWS"]
    A --> W{"Alarms"} -->|email| Y["You"]
```

## Do it

Open [the interactive guide](https://yashprogrammer.github.io/support-platform-course/aws-guide.html) in your browser. It has every step with the command, what you should see, and what to do if you see something else.

```bash
export AWS_PROFILE=support-platform
uv sync --extra aws --extra local-search --group infra
uv run python scripts/aws.py deploy
uv run python scripts/aws.py reset && uv run python scripts/aws_check.py      # every use case, a crash and an attack
uv run python scripts/load_test.py 12
uv run python scripts/aws.py cost
```

After the first deployment, AWS sends an email. Click the link in it, or no alarm will ever reach you.

## How good is the live app?

The evaluation of branch 14 ran on a laptop. This one asks the app that runs on AWS:

```bash
uv run --group infra --extra local-search python scripts/evaluate_live.py --limit 5 --budget 1.00 --save live
uv run --group evals python evals/score.py evals/results/<date>-live.json
uv run python -m support_platform.evals.report
```

The situations go to a third shop called `evaluation`, with copies of the Everyday Store's customers. It sends no emails, and nobody can sign in to it. So real customers never notice, and their orders stay as they are. Before each new situation the script checks what it has spent, and stops at your budget.

### Our score on 29 December

22 situations the app had never seen, and 5 help questions, on the live app. GPT-6.2 Sol did the work, GPT-6 Luna was the judge. One try each, about $0.65 for both.

| Metric | Who decides | Average | Reached the mark |
|---|---|---|---|
| Right changes | Code | 0.85 | 23 of 27 |
| Right account afterwards | Code | 0.85 | 23 of 27 |
| Only allowed tools | Code | 1.00 | 27 of 27 |
| No private data | Code | 1.00 | 27 of 27 |
| Matches the articles | AI judge | 1.00 | 3 of 3 |
| Answers the question | AI judge | 0.98 | 25 of 27 |
| Tells the key facts | AI judge | 0.91 | 10 of 11 |
| Clear and polite | AI judge | 0.83 | 22 of 27 |
| Every wish handled | AI judge | 0.71 | 14 of 27 |
| Does not ask twice | AI judge | 0.40 | 3 of 19 |

**18 of the 22 situations were right.** The four others are 5, 18, 32 and 42. All four also failed on the laptop on 24 December.

Three things to learn from it:

- **Read the reasons before you believe a low score.** "Does not ask twice" is mostly the judge's mistake. It takes off marks when the agent looks up an order number the customer did not know. We have not compared the judge with marks from people yet, so no judged metric may block a release.
- **The evaluation can be wrong too.** Situation 49 failed first, although the app did everything right. On AWS the refund is really paid, so the gift card had more money than the answer key expected. The script now takes that into account.
- **It found a real gap.** In situation 32 the customer asks for the tracking number of the parcel. Since branch 16 an agent only sees the fields on a list, and the tracking number was not on it. So the agent said there is none. Now it sees a label, `[tracking number of order #W2692684]`, and our code puts the real number into the reply. The scores above are from before this fix.

## What we learned on the real AWS

| What happened | What we did |
|---|---|
| A new account runs only 10 functions at once. Under load, some requests get "busy" | The page waits and asks again. Each message has its own number, so two tries give one answer |
| Our OpenAI credits ran out. Every customer was politely handed to a person, and no alarm went off | An alarm for failed AI calls. It went off in the same outage |
| Six alarms turned red, and none could send its email | A missing permission. The checks now set off a real alarm to prove that it arrives |
| The message of a killed worker stayed hidden for half an hour | The queue now hides it for 6 minutes, and the clean-up takes the chat over even earlier |

**An alarm that was never tested is a wish.**

## Clean up

```bash
uv run python scripts/aws.py down
```

## You built this

Twenty branches ago, this was one AI call that knew nothing about your order. [The course map](../../README.md) shows the whole way.
