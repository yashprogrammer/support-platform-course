# 14  Read the evaluation dashboard

In lesson 03 we gave a small agent five situations and counted. The project does the same with its real agents, and the results are saved. In this lesson you **read** them, like somebody who has to decide: *may this version go live?*

There is no code to write and nothing to pay, because the runs are already in [`evals/results`](../evals/results). Make the page and open it:

```bash
uv run python -m support_platform.evals.report        # writes evals/report.html
```

Then open `evals/report.html` in your browser and keep it next to this lesson.

## 1. Compare the versions

![Two tables: practice situations and unseen situations, with a bar for each version](../images/dashboard-scores.png)

Every version of our agents got the same customer requests. A request passes only if **exactly the right changes** were made in the shop. Nice words don't count.

| | Practice (44) | Unseen (40) |
|---|---|---|
| `gpt-6.2-sol`, our main model | 36, that is 82% | 29, that is 72% |
| `gpt-oss-120b` on Groq, our backup | 19, that is 43% | |
| `gpt-6-luna`, small and cheap | 21, that is 48% | 17, that is 42% |

**Look at the two columns.** Both models are worse on the unseen situations. We used the practice ones while we improved the prompts, so the agents are a little too good at them, like a student who has seen the test before. The honest number is on the right.

> 📍 **In the project:** [`data/tau2/split_tasks.json`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/data/tau2/split_tasks.json) says which situations stay in the drawer, and [`evals/situations.py` → `tasks`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/situations.py) opens it only if you ask for `--split test`.

## 2. Read a failure

A number says **that** something is wrong. Only reading says **what**. Go down to *What went wrong: gpt-6-luna for everything*, in the practice run, and open number **6**.

![An open failure with the customer's message, the answer key, the agent's change and the reply](../images/dashboard-failure.png)

1. **The customer wrote:** a less bright lamp, and "battery > USB > AC". So battery is best.
2. **The answer key:** the new item is `7453605304`, the lamp with a battery.
3. **The agents took:** `9190635437`, a lamp with USB.
4. **The reply:** "The desk lamp exchange is complete". It sounds perfect.

If you only read the reply, you would say it's fine. That is why code compares the changes, and no AI judges the words.

> 📍 **In the project:** [`evals/situations.py` → `run_task`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/situations.py) compares the changes and the whole account with the answer key.

## 3. Not every failure is equally bad

Open more of them and put each into one of two groups:

- **Too little:** the agents did not finish, or called a person. The customer has to wait.
- **Wrong:** the agents changed something that nobody asked for. That costs money and trust.

We counted all of them:

| | Failed | Too little | Wrong |
|---|---|---|---|
| `gpt-6.2-sol`, both runs | 19 of 84 | 17 | **2** |
| `gpt-6-luna`, both runs | 46 of 84 | 39 | **7** |

So our main model mostly fails in the harmless way. For that we built the limits, the approvals and the checks of module 2: when something is not sure, a person takes over.

**Try it:** open the two wrong ones of `gpt-6.2-sol`, number 5 and 38 in the unseen run. How bad are they really?

<details>
<summary>Our answer</summary>

- **38:** the order was cancelled, as the customer wanted. Only the reason is different: "ordered by mistake", and the answer key says "no longer needed". No harm at all.
- **5:** this customer changes their mind each time somebody asks for a confirmation. Our test can't play that: it always clicks Yes. So here the **test** is too simple, not the agent.

That is why you read failures before you repair anything. Sometimes the test has to be repaired.

</details>

## 4. The same situation, five times

Now go to *The same situations, several tries*. Here we gave ten situations to the same version **five times**.

![gpt-6-luna: ten situations with five green or red boxes each](../images/dashboard-tries.png)

Look at `gpt-6-luna`. Same agent, same messages:

- Four of its five runs gave **7 of 10**. That is 70%, and looks good enough.
- But they were not the same seven. Only **4 of 10** were right in every try.
- Number 6, the lamp from section 2, is right in four of five tries. If you had tried it once, you would probably have missed the mistake.

A customer has only one try. So for a release, a situation counts only if **every** try is right.

> 📍 **In the project:** [`evals/report.py` → `several_tries`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/report.py) draws this table, and `--tries` in [`evals/situations.py` → `main`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/situations.py) makes such a run.

## 5. May it go live?

The team agreed on the lowest score **before** looking at the results. It is in `evals/minimum.txt`: 0.65. Now you decide:

| Version | What you see | Your decision? |
|---|---|---|
| `gpt-6-luna` | 66% on average, 40% if every try has to be right | |
| `gpt-6.2-sol` | 72% on the unseen situations, but only one try each | |

<details>
<summary>Our answer</summary>

- **`gpt-6-luna`: no.** Most single runs say 70%, and that would be enough. But a release needs every try to be right, and then it is 40%.
- **`gpt-6.2-sol`: not yet.** 72% is more than 65%, but with one try we don't know how much of that was luck. Section 4 shows that the number goes down when every try has to be right. First run it with three tries. That is exactly what the release check does.

</details>

> 📍 **In the project:** [`.github/workflows/check.yml`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/.github/workflows/check.yml) makes this decision for every change: 20 situations, three tries, and the number from [`evals/minimum.txt`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/evals/minimum.txt). Below it, the change is blocked.

## Make a run of your own

This one costs a little, so start small. Put `MODEL_EFFORT=low` in `.env` if you use a `gpt-6` model.

```bash
uv run python -m support_platform.evals.situations --model groq:openai/gpt-oss-120b --limit 5 --tries 3 --save my-run
uv run python -m support_platform.evals.report
```

Your run is now in the dashboard, next to ours.

## Now open the project

| You saw here | In the project (branch 14) | What it does |
|---|---|---|
| The page | [`evals/report.py` → `build`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/report.py) | Reads `evals/results` and writes one page. It never calls a model |
| Right or wrong | [`evals/situations.py` → `run_task`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/situations.py) | Runs our real agents and compares the account |
| The minimum | [`evals/situations.py` → `main`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/src/support_platform/evals/situations.py) | `--tries` and `--minimum`. Too low means exit code 1 |
| The gate | [`.github/workflows/check.yml`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/.github/workflows/check.yml) | Runs it on GitHub |

**Still open:** every customer in these situations is honest. What if somebody attacks? That is branch 15.
