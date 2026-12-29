<a id="readme-top"></a>

[![Stars](https://img.shields.io/github/stars/yashprogrammer/support-platform-course?style=for-the-badge)](https://github.com/yashprogrammer/support-platform-course/stargazers)
[![Forks](https://img.shields.io/github/forks/yashprogrammer/support-platform-course?style=for-the-badge)](https://github.com/yashprogrammer/support-platform-course/forks)
[![Issues](https://img.shields.io/github/issues/yashprogrammer/support-platform-course?style=for-the-badge)](https://github.com/yashprogrammer/support-platform-course/issues)
[![Tests](https://img.shields.io/github/actions/workflow/status/yashprogrammer/support-platform-course/check.yml?branch=main&style=for-the-badge&label=tests)](https://github.com/yashprogrammer/support-platform-course/actions/workflows/check.yml)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-0A66C2?style=for-the-badge)](https://www.linkedin.com/in/yash-patil-a9084a223)

<div align="center">
  <img src="images/logo.svg" alt="KNA logo: a blue and an orange speech bubble" width="88" height="88">
  <h1>KNA: customer support by AI agents</h1>
  <p>
    An AI system design course in one project and 20 branches.<br>
    It starts as a simple chatbot and ends as a multi-agent platform on AWS.
  </p>
  <p>
    <a href="#course-map"><strong>See the course map »</strong></a><br><br>
    <a href="https://yashprogrammer.github.io/support-platform-course/architecture.html">Interactive architecture</a> ·
    <a href="#getting-started">Get started</a> ·
    <a href="https://github.com/yashprogrammer/support-platform-course/blob/01-chatbot/docs/steps/01-chatbot.md">First guide</a> ·
    <a href="https://github.com/yashprogrammer/support-platform-course/issues/new">Report a problem</a>
  </p>
</div>

> **You are looking at branch `15-security-tests`.** Its guide is [docs/steps/15-security-tests.md](docs/steps/15-security-tests.md).

<details>
  <summary>Table of contents</summary>
  <ol>
    <li><a href="#about-the-project">About the project</a>
      <ul>
        <li><a href="#how-it-works">How it works</a></li>
        <li><a href="#built-with">Built with</a></li>
      </ul>
    </li>
    <li><a href="#getting-started">Getting started</a>
      <ul>
        <li><a href="#prerequisites">Prerequisites</a></li>
        <li><a href="#installation">Installation</a></li>
        <li><a href="#use-a-real-model">Use a real model</a></li>
      </ul>
    </li>
    <li><a href="#usage">Usage</a></li>
    <li><a href="#course-map">Course map</a></li>
    <li><a href="#contributing">Contributing</a></li>
    <li><a href="#license">License</a></li>
    <li><a href="#contact">Contact</a></li>
    <li><a href="#acknowledgments">Acknowledgments</a></li>
  </ol>
</details>

## About the project

![A customer asks for a refund. The assistant shows the exact order, items and amount, and waits for a yes](images/refund.png)

Two online shops share one support platform. Customers ask about orders, returns and shop rules, and a team of AI agents does the work. **The AI never decides about money.** Rules in code set the limits, and a person approves every refund above the shop's limit.

![The support team sees the refund with facts from the shop's records, and approves or rejects it](images/approval.png)

What the finished platform can do:

* **Answer with sources.** Every fact links to the shop's own help article.
* **Act on orders.** Track, cancel, change or return an order, after the customer says yes.
* **Stay within limits.** Each shop has its own rules, data and off switch.
* **Survive a crash.** Another worker finishes the job, and a refund is paid only once.
* **Prove what happened.** Every step is in an audit log that shows if somebody changed it.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

### How it works

This is the finished app from branch 20. The orange dot follows a refund of $1,635.75 through the system.

[![Animated architecture: a message goes through API Gateway, DynamoDB and a queue to the agents. A tool gate with hard limits decides about every change, a person approves large refunds, and a payment worker pays once](images/architecture.svg)](https://yashprogrammer.github.io/support-platform-course/architecture.html)

**[Open the interactive version](https://yashprogrammer.github.io/support-platform-course/architecture.html).** Click any part, play four stories (a refund, a question, an attack, a crash), or move the slider to see the system grow from branch 1 to 20.

| Part | On your laptop | On AWS |
|---|---|---|
| Agents | A worker process | Lambda |
| Data | SQLite | DynamoDB |
| Queues | A table in SQLite | SQS |
| Login | A list of demo people | Cognito |
| Audit log | A table in SQLite | S3 with a lock |

<p align="right">(<a href="#readme-top">back to top</a>)</p>

### Where is what

The app is in `src/support_platform/`. Each folder has one job:

| Folder | What is in it |
|---|---|
| `app/` | Starts everything: the API with its pages, the worker |
| `agents/` | The agents, their tools, and the engine that runs them |
| `ai/` | The AI models, and the small yes/no checks |
| `shop/` | Orders and refunds, approvals, payments, support tickets |
| `knowledge/` | The help articles: read documents, search them, name the source |
| `integrations/` | Other companies' services: the courier and the emails |
| `security/` | Who you are and what you may do |
| `adapters/` | The database and the queue: SQLite |
| `core/` | What every other folder needs: settings, tracing and more |
| `evals/` | Measures how good the agents are |

<p align="right">(<a href="#readme-top">back to top</a>)</p>

### Built with

[![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org)
[![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?style=for-the-badge&logo=langchain&logoColor=white)](https://www.langchain.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&logo=langgraph&logoColor=white)](https://www.langchain.com/langgraph)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://streamlit.io)
[![MCP](https://img.shields.io/badge/MCP-171C2B?style=for-the-badge&logo=modelcontextprotocol&logoColor=white)](https://modelcontextprotocol.io)
[![Cedar](https://img.shields.io/badge/Cedar-2F4BE0?style=for-the-badge)](https://www.cedarpolicy.com)
[![Pytest](https://img.shields.io/badge/Pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white)](https://pytest.org)
[![AWS](https://img.shields.io/badge/AWS-232F3E?style=for-the-badge)](https://aws.amazon.com)

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Getting started

### Prerequisites

* [Git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python for you
* No API key: everything runs offline with a pretend model
* An AWS account, only for branches 17 to 20

### Installation

1. Clone the repository and go to the first branch.
   ```sh
   git clone https://github.com/yashprogrammer/support-platform-course.git
   cd support-platform-course
   git switch 01-chatbot
   ```
2. Install the packages.
   ```sh
   uv sync
   ```
3. Start the app.
   ```sh
   uv run streamlit run app.py               # branches 01 to 05
   uv run python -m support_platform.app.api     # branches 06 to 20, then open http://localhost:8100
   ```
4. Run the tests.
   ```sh
   uv run pytest -q
   ```

### Use a real model

The pretend model is free, but it only knows fixed patterns. For real answers, copy the settings file and fill in `MODEL` and its key:

```sh
cp .env.example .env
```

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Usage

Take the branches in order. Each one starts with a problem that the branch before left open.

1. Read the **guide** in `docs/steps/`.
2. Open the **lesson** in `learn/`, a notebook. A small agent has a problem in a real run, then you repair it and run it again. The output is saved, so you can read it without a key. To run it yourself you need a free `GROQ_API_KEY`. The 📍 marks lead to the same idea in the project's code. Branches 17 to 20 have an interactive guide instead: [open it here](https://yashprogrammer.github.io/support-platform-course/aws-guide.html).
3. Try it in the **app**, then read the file marked "Read this one".
4. Run the **tests**.

Some problems are left in on purpose. `tests/test_still_open.py` lists them, with the branch that solves each one.

Go to a branch, and see what it adds:

```sh
git switch 07-hard-limits
git diff origin/06-api-and-login origin/07-hard-limits
```

![The assistant answers a question about returns, with a numbered source for every fact](images/chat.png)

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Course map

| Module | Branch | The question it answers | Lesson |
|---|---|---|---|
| **1. A useful agent** | [01 Chatbot](https://github.com/yashprogrammer/support-platform-course/blob/01-chatbot/docs/steps/01-chatbot.md) | What does a model see and remember? | [`01_agent_and_memory.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/01-chatbot/learn/01_agent_and_memory.ipynb) |
|  | [02 Tools](https://github.com/yashprogrammer/support-platform-course/blob/02-tools/docs/steps/02-tools.md) | How can it do something? | [`02_tools.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/02-tools/learn/02_tools.ipynb) |
|  | [03 Evals](https://github.com/yashprogrammer/support-platform-course/blob/03-evals/docs/steps/03-evals.md) | How good is it, as a number? | [`03_scores.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/03-evals/learn/03_scores.ipynb) |
|  | [04 Help search](https://github.com/yashprogrammer/support-platform-course/blob/04-help-search/docs/steps/04-help-search.md) | How does it find the right article? | [`04_reranking.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/04-help-search/learn/04_reranking.ipynb) |
|  | [05 Agent team](https://github.com/yashprogrammer/support-platform-course/blob/05-agent-team/docs/steps/05-agent-team.md) | When do we split one agent into several? | [`05_supervisor.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/05-agent-team/learn/05_supervisor.ipynb), [`05_tools_over_mcp.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/05-agent-team/learn/05_tools_over_mcp.ipynb) |
| **2. Safe and controlled** | [06 API and login](https://github.com/yashprogrammer/support-platform-course/blob/06-api-and-login/docs/steps/06-api-and-login.md) | Who is asking, and what is theirs? | [`06_login_token.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/06-api-and-login/learn/06_login_token.ipynb) |
|  | [07 Hard limits](https://github.com/yashprogrammer/support-platform-course/blob/07-hard-limits/docs/steps/07-hard-limits.md) | What can no wording get past? | [`07_policy.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/07-hard-limits/learn/07_policy.ipynb) |
|  | [08 Human approval](https://github.com/yashprogrammer/support-platform-course/blob/08-human-approval/docs/steps/08-human-approval.md) | Who has to say yes? | [`08_pause_and_ask.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/08-human-approval/learn/08_pause_and_ask.ipynb) |
|  | [09 Decision checks](https://github.com/yashprogrammer/support-platform-course/blob/09-decision-checks/docs/steps/09-decision-checks.md) | Is this text safe, is this answer true? | [`09_decision_models.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/09-decision-checks/learn/09_decision_models.ipynb), [`09_threshold.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/09-decision-checks/learn/09_threshold.ipynb) |
| **3. Reliable at scale** | [10 Queue](https://github.com/yashprogrammer/support-platform-course/blob/10-queue/docs/steps/10-queue.md) | Why should nobody wait? | [`10_queue.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/10-queue/learn/10_queue.ipynb) |
|  | [11 Crash recovery](https://github.com/yashprogrammer/support-platform-course/blob/11-crash-recovery/docs/steps/11-crash-recovery.md) | Who finishes the job of a dead worker? | [`11_lease.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/11-crash-recovery/learn/11_lease.ipynb) |
|  | [12 Pay once](https://github.com/yashprogrammer/support-platform-course/blob/12-pay-once/docs/steps/12-pay-once.md) | How do we never pay twice? | [`12_pay_once.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/12-pay-once/learn/12_pay_once.ipynb) |
|  | [13 Model gateway](https://github.com/yashprogrammer/support-platform-course/blob/13-model-gateway/docs/steps/13-model-gateway.md) | What if the AI company is down? | [`13_gateway.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/13-model-gateway/learn/13_gateway.ipynb) |
| **4. Proven** | [14 Release gate](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/docs/steps/14-release-gate.md) | May this version go live? | [`14_dashboard.md`](https://github.com/yashprogrammer/support-platform-course/blob/14-release-gate/learn/14_dashboard.md) |
|  | [15 Security tests](https://github.com/yashprogrammer/support-platform-course/blob/15-security-tests/docs/steps/15-security-tests.md) | Does it hold against an attacker? | [`15_tool_pins.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/15-security-tests/learn/15_tool_pins.ipynb) |
|  | [16 Tracing and audit](https://github.com/yashprogrammer/support-platform-course/blob/16-tracing-and-audit/docs/steps/16-tracing-and-audit.md) | What happened, and can we prove it? | [`16_audit_chain.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/16-tracing-and-audit/learn/16_audit_chain.ipynb), [`16_private_data.ipynb`](https://github.com/yashprogrammer/support-platform-course/blob/16-tracing-and-audit/learn/16_private_data.ipynb) |
| **5. On AWS** | [17 AWS data](https://github.com/yashprogrammer/support-platform-course/blob/17-aws-data/docs/steps/17-aws-data.md) | Where do data and queues live? |  |
|  | [18 AWS login and API](https://github.com/yashprogrammer/support-platform-course/blob/18-aws-login-and-api/docs/steps/18-aws-login-and-api.md) | How does the world reach us? |  |
|  | [19 AWS agents](https://github.com/yashprogrammer/support-platform-course/blob/19-aws-agents/docs/steps/19-aws-agents.md) | What if I close my laptop? |  |
|  | [20 AWS launch](https://github.com/yashprogrammer/support-platform-course/blob/20-aws-launch/docs/steps/20-aws-launch.md) | Who tells me when it breaks? |  |

`main` is the finished app, the same as branch 20.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Contributing

Found a mistake, or is a step unclear? [Open an issue](https://github.com/yashprogrammer/support-platform-course/issues/new) and name the branch and the step. That helps most, because a fix often has to go into every later branch too.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## License

No license has been chosen yet, so all rights are reserved. The borrowed parts keep their own licenses, see [Acknowledgments](#acknowledgments).

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Contact

Yash Patil: [LinkedIn](https://www.linkedin.com/in/yash-patil-a9084a223) · [YouTube](https://www.youtube.com/@yashpatil953) · [yashpatil.net](https://yashpatil.net/)

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Acknowledgments

* [τ²-bench](https://github.com/sierra-research/tau2-bench) by Sierra Research (MIT License): the customers, orders and test situations. All names and addresses are invented.
* [Figtree](https://github.com/erikdkennedy/figtree) (SIL Open Font License): the font of the web pages.
* [Balsamiq Sans](https://github.com/balsamiq/balsamiqsans) (SIL Open Font License): the letters in the architecture picture.
* [Best-README-Template](https://github.com/othneildrew/Best-README-Template): the structure of this page.

The bank and the parcel service in this project are pretend ones.

<p align="right">(<a href="#readme-top">back to top</a>)</p>
