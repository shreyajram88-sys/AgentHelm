# AgentHelm —  Multi-Agent Orchestration

[![CI](https://github.com/shreyajram88-sys/AgentHelm/actions/workflows/ci.yml/badge.svg)](https://github.com/shreyajram88-sys/AgentHelm/actions/workflows/ci.yml)

AgentHelm is a modular multi-agent orchestration foundation. A Supervisor plans work, delegates dependency-ordered subtasks to specialist agents, routes tool access through an authorized registry, sends outputs through a Reviewer, and synthesizes the accepted result. The offline workflow is deterministic and needs no API key.

## Features

- Real LangGraph state machine with explicit nodes and bounded review retries.
- Pydantic schemas for plans, subtasks, outputs, review decisions, and API payloads.
- Research, Analysis, Writing, Reviewer, and Supervisor roles.
- Authorized calculator, text analysis, document reader, and deterministic research mock tools.
- An app with accounts, where everyone sees only their own runs.
- A web page at `/try` for trying to get a mistake past the checks.
- FastAPI endpoints: `GET /health`, `POST /tasks`, `GET /tasks/{task_id}`, `GET /tasks/running`, and `POST /tasks/{task_id}/resume`, `/cancel` and `/decision`.
- Limits on requests, tokens and time for each run, cancelling, and optional human approval before an answer is published.
- Groq primary-provider path through the existing OpenAI-compatible LangChain client, optional OpenAI compatibility, and deterministic mock mode.
- Crossref scholarly metadata retrieval for live research, separate from the LLM provider; no Crossref API key is required.

## Watch it work

[![Watch the walkthrough: a finished live run](docs/media/live-run.png)](https://agenthelm.onrender.com/static/walkthrough.mp4)

**[Watch the walkthrough](https://agenthelm.onrender.com/static/walkthrough.mp4)** (4 min 26 s, with a voice). It shows Mock mode, a real Live run and every page. The waiting in the Live run is sped up 10 times, and marked where it is. The site sleeps when nobody uses it, so the video can take about a minute to open. You can also [download it](https://github.com/shreyajram88-sys/AgentHelm/raw/main/web/walkthrough.mp4) (23 MB).

The Live run asked: "Does spaced repetition with Anki improve medical students' exam performance?" It found 5 papers on Crossref and used 8 model requests and 26,078 tokens in 2 min 49 s. The reviewer sent one draft back because it used a number, 303, that no abstract gives.

![The published answer with links to its five papers](docs/media/live-answer.png)

This is one run on 2026-12-25, not a measure of how often a run succeeds. An earlier run of the same question stopped without an answer because of a bug that is now fixed. The answer rests on abstracts, not full papers, and leaves out one result from the first study: Anki users had a slightly lower grade average.

## Screenshots

These were taken in Mock mode, which uses an invented sample paper.

| | |
|---|---|
| ![Five agents working on a run, with the reviewer's correction](docs/media/mock-run.png) The five agents, and what the reviewer sent back | ![The demo page after catching an invented citation](docs/media/demo.png) The demo catches an invented citation |
| ![An answer held for approval](docs/media/approval.png) An answer waiting for your approval | ![The dashboard](docs/media/dashboard.png) Every run and its result |
| ![The tool registry](docs/media/tools.png) The tools each agent may use | ![The evaluator](docs/media/evaluator.png) Tests of the checks, including the misses |

On a phone:

<img src="docs/media/phone-run.png" alt="A run on a phone" width="260"> <img src="docs/media/phone-offline.png" alt="The offline page on a phone" width="260">

## Technology

Python 3.11+, LangGraph, LangChain Core/OpenAI, Pydantic v2, FastAPI, pytest, python-dotenv, and Ruff. Dependency ranges are in `pyproject.toml`.

## Architecture

See [architecture](docs/architecture.md) and [workflow](docs/workflow.md). The implementation keeps orchestration, agent logic, tools, and HTTP schemas separate. It executes one ready subtask at a time while preserving dependencies in the plan.

## Get your own copy

You need [Python 3.11 or newer](https://www.python.org/downloads/) and, for real answers, a free [Groq API key](https://console.groq.com/keys).

1. [Download AgentHelm](https://github.com/shreyajram88-sys/AgentHelm/archive/refs/heads/main.zip) and unzip it.
2. Open a terminal in that folder and run these, one at a time:

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
python -m app.setup
python -m uvicorn app.main:app
```

On Mac or Linux, the second line is `source .venv/bin/activate`. If PowerShell refuses it, type `cmd` first and run the line again.

`python -m app.setup` asks for your Groq key and saves it in `.env` on your computer. Press Enter without a key to use Mock only, which gives sample answers.

3. Open <http://localhost:8000> and create your account. The first account made on the computer that runs AgentHelm is its owner, with Live mode and no run limit.

## Install for development

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .[dev]
Copy-Item .env.example .env
```

Mock mode is enabled by default, so imports, tests, and the demo need no credentials. For Groq, set `GROQ_API_KEY` and replace `GROQ_MODEL` with the exact model selected by the project owner, then set `AGENTHELM_MOCK_MODE=false`. The application rejects blank or template Groq model/key values. Groq uses `GROQ_BASE_URL=https://api.groq.com/openai/v1` and the existing `langchain-openai` client; no extra provider dependency is needed.

OpenAI compatibility remains available with `LLM_PROVIDER=openai`, `OPENAI_API_KEY`, and optional `OPENAI_MODEL` or `OPENAI_BASE_URL`. Gemini key/model fields are reserved for a future adapter and Gemini is not selectable in this phase. Keep `.env` private; `.gitignore` excludes it.

Live research uses `RESEARCH_PROVIDER=crossref` and optionally `CROSSREF_MAILTO` for Crossref's polite pool. Retrieved metadata and abstracts are preserved with DOI URLs; the Research Agent labels its generated explanation separately. Crossref results are deposited scholarly metadata, not full text or a guarantee of peer review. Retrieval errors fail visibly and never switch to mock results. Retrieved content is treated as untrusted input.

Settings use the `AGENTHELM_` prefix. The earlier `AGENTOS_` names still work; if both are set in the same place, `AGENTHELM_` wins.

## Try it in the browser

```powershell
python -m uvicorn app.main:app
```

Open <http://127.0.0.1:8000/try>. It needs no account. You play the careless writer: type a mistake into the draft, or pick an example, and see whether AgentHelm catches it before publishing. You can also hold the answer for your approval, or close the program halfway and watch the run resume.

The page needs no key. The workflow, checks, resume and approval are the real ones; the paper and AI replies are scripted, so it does not show how well a real model writes. One example gets through on purpose, because the checks do not catch everything. Nothing typed there is kept after the reply, and it cannot reach the live model.

### The app

With the same server running, open <http://127.0.0.1:8000> and create an account to start and follow runs:

- **Orchestrator:** the five agents working in order, the draft, its citations, tokens and time. Runs can be paused, resumed, approved, edited or rejected.
- **Dashboard:** every run with its result, and how many drafts were sent back.
- **Tool Registry:** the tools, which agents may use them, and a form to try each one.
- **Memory & Storage:** saved runs and their size, with a button to delete them.
- **Evaluator:** runs the fault tests and lists what is not handled.
- **Settings:** choices for new runs, and the server's limits. Keys are shown only as set or not set.

In mock mode the agents work on a built-in sample with a wrong number in the first draft, so the answer is not about your question. Accounts and runs are kept in `workspace/`.

**Accounts.** Everyone sees only their own runs. Passwords are stored as scrypt hashes and sign-in cookies as SHA-256 hashes, sessions end after 30 days, and repeated guesses are refused. Emails are not verified at sign-up. Set `AGENTHELM_OPEN_SIGN_UP=false` to stop new accounts.

**Forgotten passwords.** **Forgot password?** on the sign-in page emails a link that works once, for 30 minutes. A new password signs out every device and keeps the runs. The reply never says whether an email has an account, only a hash of the link's token is stored, and each address or visitor can ask 3 times an hour. Without email set up, run `python -m app.accounts reset EMAIL` on the server instead.

**Visitors and the owner.** Live mode spends the owner's model allowance, so only the owner can use it. A visitor gets 2 mock runs (`AGENTHELM_FREE_RUNS`) and is then shown how to get their own copy. You become the owner by signing in on the computer that runs the server. From another device, enter `AGENTHELM_ACCESS_KEY` once under Settings.

### Install it as an app

AgentHelm can be installed from [agenthelm.onrender.com](https://agenthelm.onrender.com), or from your own copy on the computer that runs it. Installed, it has its own icon and window.

- **Chrome or Edge, on a computer or Android:** sign in and choose **Install the app**, or use the browser's menu.
- **iPhone or iPad:** in Safari, tap **Share**, then **Add to Home Screen**.

It still needs a connection, because the agents work on the server. Only the offline page is kept on the device, never accounts or runs.

### In Docker

```powershell
docker compose up --build
```

Then open <http://127.0.0.1:8090>. The image serves only the page: the task API and its docs are switched off, it runs without administrator rights on a read-only disk, and `.env` is never copied in. `python -m examples.check_page http://127.0.0.1:8090` checks a running copy.

Package versions are fixed in `requirements.lock`. To use the task API or live mode, run the server from the project folder instead.

### Put it online

A Mock-only copy is online at [agenthelm.onrender.com](https://agenthelm.onrender.com). [`render.yaml`](render.yaml) runs the app on [Render](https://render.com)'s free plan, so your computer can be off. It is Mock only and never stores a model key.

1. Create a free Postgres database, for example at [Neon](https://neon.com), and copy its address (`postgresql://...`). Treat the address like a password.
2. In Render, choose **New > Blueprint**, pick this repository, and paste the address for `AGENTHELM_DATABASE_URL`.
3. In your own copy, set `AGENTHELM_PUBLIC_URL` to your site's address. For **Forgot password?**, also create a free [Brevo](https://www.brevo.com) account, verify a sender address, and set `AGENTHELM_BREVO_API_KEY` and `AGENTHELM_EMAIL_FROM`. Without your own domain, Brevo replaces a Gmail sender with its own address and the email may land in spam.

Render's free plan sleeps after 15 minutes without visitors, takes about a minute to wake, and loses its files each time. Accounts and runs are kept in the database, so they stay. For another host, install `.[postgres]` and set the same variables.

### Visitor limits

Each visitor can run the page 20 times a minute, and all visitors together 120 times (`AGENTHELM_DEMO_RUNS_PER_MINUTE` and `AGENTHELM_DEMO_RUNS_PER_MINUTE_TOTAL`, 0 for no limit). Beyond that, the server answers 429 and says how long to wait. Requests over 256 KB are refused. Counts are kept in memory by one server process and start again when it restarts.

Visitors are told apart by network address, so people sharing one connection share a limit. Behind a hosting company's proxy, set `FORWARDED_ALLOW_IPS` to the proxy's addresses; otherwise everyone counts as one visitor. Avoid `*` unless the proxy replaces the `X-Forwarded-For` header, because visitors could then invent addresses. If the host writes the address in a header that visitors cannot change, name it in `AGENTHELM_VISITOR_ADDRESS_HEADER` instead. The total limit applies either way.

## Run the demo

```powershell
python -m examples.run_demo
```

To see the safeguards work, run the tamper demo. It also needs no key:

```powershell
python -m examples.tamper_demo
```

It invents a citation, exaggerates a result and stops a run halfway, then shows AgentHelm catching or recovering from each. The model replies and the paper are scripted; the workflow and its checks are the real ones.

## Fault tests

AgentHelm is given problems on purpose, and what it does is scored:

| Group | Handled |
|---|---|
| Bad content | 13 of 13 |
| Broken steps | 6 of 6 |
| Outages | 5 of 5 |
| Limits and control | 6 of 6 |
| Good answers | 7 of 8 |
| Bad wordings | 52 of 58 |
| Good wordings | 51 of 51 |
| **All** | **140 of 147** |

```powershell
python -m evals
```

This runs offline in seconds, and GitHub Actions fails if any result changes. The model's replies are scripted and the scripted reviewer approves everything, so the score covers AgentHelm's own code, not the quality of a real model's answers. What it does not handle is listed with the rest in [docs/evals.md](docs/evals.md).

Before a draft is published, AgentHelm's own code checks that:

- every citation is a paper it retrieved
- every number is in an abstract or the question, written as digits or words. Correct rounding passes, and so does a calculation that shows its working, such as `58.5% (100 - 41.5)`
- shares such as "nine out of ten" or "two thirds", and small counts such as "five teams", match the abstracts
- no finding is reported with the opposite effect, such as errors going up when every abstract says they went down
- no absolute claim or hype, such as "eliminates all errors" or "a breakthrough", goes beyond the abstracts, unless it is marked "Our assessment:"

These rules compare numbers and clear words, not meaning. Invented counts of one or two, and claims without a clear number, measure or strong word, still need the AI reviewer or a person.

## Run the API

```powershell
uvicorn app.main:app --reload
```

Example: `POST http://127.0.0.1:8000/tasks` with JSON `{"task":"Research reliability approaches and prepare a summary"}`. Task execution is synchronous in this phase.

Live runs are saved in `runs/` after every step, including the request text, retrieved papers and drafts, but never API keys. If a run fails or the computer sleeps, `POST /tasks/{task_id}/resume` or `python -m examples.run_groq_demo --live --resume TASK_ID` continues it without repeating approved steps. Set `AGENTHELM_RUN_STORE_DIR=` to turn saving off; saved files can be deleted at any time.

Each live run is also recorded next to its saved copy as `TASK_ID.recording.jsonl`. Replaying it runs the real workflow again on the recorded model and research replies, including any failures and resumes, with no key and no network:

```powershell
python -m examples.replay_run TASK_ID
```

A replay stops with an error, and never falls back to a live request, if a prompt, limit or step no longer matches the recording. Recordings keep replies and search terms but only fingerprints of the prompts.

Two more commands work on recordings, also with no key and no network:

```powershell
# Test the current rules on old replies, even if prompts have changed since
python -m examples.replay_run TASK_ID --recheck

# List the steps, then change one reply and compare the results
python -m examples.fork_run TASK_ID
python -m examples.fork_run TASK_ID --step 7 --find "10.1000/real" --replace "10.9999/fake"
```

Both reuse recorded replies and name the steps whose requests changed, so they show how AgentHelm's own checks react, not what a model would answer now. If a changed draft is sent back, the original draft stands in for the correction, and the output says so.

Adding `--live` to a fork asks the configured model only for the steps that changed. This uses your API allowance; `--max-requests` caps it at 6 unless you choose otherwise, although the last call may pass the cap through its own retries. The result is saved under an ID starting with `fork-`, because it contains your edited reply.

To make sure a repeated request does not start a second run, send an `Idempotency-Key` header with `POST /tasks`. The same key returns the first run, even after a restart. A failed run is returned too; continue it with `/resume`, or use a new key to start again.

### Limits, cancelling and approval

Each live run has three limits, checked before every model request, retries included. A run that reaches one ends as `stopped_budget`; resuming it keeps the approved steps and gives it a fresh allowance. Set a limit to 0 to turn it off.

| Setting | Default |
|---|---|
| `AGENTHELM_MAX_LLM_REQUESTS_PER_RUN` | 40 |
| `AGENTHELM_MAX_RUN_TOKENS` | 60000 |
| `AGENTHELM_MAX_RUN_SECONDS` | 900 |

Before each request, the longest possible reply is set aside, so a run stops rather than send something that might pass its token limit. Unusable and timed-out replies count as estimates. A run also ends if an agent answers a rejection with the same text again, unless the reviewer suggested a new search.

`GET /tasks/running` lists the runs in progress, and `POST /tasks/{task_id}/cancel` stops one at once, without waiting for a reply. A cancelled run never publishes an answer; if publishing has already begun, the cancel is refused with 409. The provider may still finish, and count, a request that was already sent. Running out of time works the same way, except that a finished answer is still published.

To decide yourself whether an answer is published, send `"require_approval": true` with `POST /tasks`, or set `AGENTHELM_REQUIRE_APPROVAL=true` for every run. The run then ends as `awaiting_approval`, with the text in `pending_answer`. Decide with `POST /tasks/{task_id}/decision`, sending one of:

```json
{"action": "approve"}
{"action": "reject", "reason": "Off topic"}
{"action": "edit", "text": "The corrected text, still citing its DOIs"}
```

An edit must pass the same citation and number checks as the original; its wording is up to you. Saved runs can also be decided without a server:

```powershell
python -m examples.decide_run TASK_ID
python -m examples.decide_run TASK_ID --approve
```

### Traces

Each saved run also leaves `TASK_ID.trace.jsonl`, with the time, tokens, retries and result of every step, model call and search. It holds no prompts, search terms, answers or error messages. To see it as a timeline, or to try one without a key:

```powershell
python -m examples.show_trace TASK_ID
python -m examples.show_trace --demo
```

Traces are [OpenTelemetry](https://opentelemetry.io/) spans, so a program that sets up its own OpenTelemetry exporter receives them too. AgentHelm itself sends them nowhere.

### Access key

In live mode the API can spend your model allowance, so the server will not start without an access key. Create one, put it in `.env` as `AGENTHELM_ACCESS_KEY`, and send it as the `X-API-Key` header:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Every task route needs the key; `/health` and the interactive docs at `/docs` do not, and `/docs` has an Authorize button for it. Mock mode needs no key unless you set one. All callers share the one key, and it is sent as plain text, so use HTTPS if the server is reachable from other computers.

At most 6 live runs can be started or resumed per hour (`AGENTHELM_MAX_LIVE_RUNS_PER_HOUR`, 0 for no limit). Beyond that, the API answers 429 with a `Retry-After` header. The count starts again when the server restarts.

## Tests and lint

GitHub Actions runs these checks, the demos and the fault tests on Linux with Python 3.11, 3.12 and 3.13 for every pull request and every push to `main`. It also builds the Docker image and checks the running page. They run offline and need no API key. The tests in `tests/test_database.py` need Postgres and are skipped unless `AGENTHELM_TEST_DATABASE_URL` is set, as it is on GitHub.

```powershell
pytest
ruff check .
```

## Development status

Phase 2 adds a shared provider interface and Groq/OpenAI adapters, structured planning, specialist generation, review, synthesis, bounded transient retries, safe execution metadata, and request mode validation. Mock mode remains deterministic and credential free. See [the Phase 2 implementation report](docs/phase2_implementation.md).

To configure Groq, put the key in a private `.env`, set the exact owner-selected model, and set `AGENTHELM_MOCK_MODE=false`. `python -m examples.run_groq_demo` runs mock mode by default. Add `--live` only after configuring Groq. It never prints credentials. Live integration remains unverified unless specifically reported as tested. Claim live retrieval only after a Crossref smoke test succeeds.

Task detail responses include assumptions and missing information, agent/reviewer outputs, tool results, and safe provider metadata. Usage values are returned only when the provider supplies them. Live research only suggests queries and does not invent findings or citations.

## Roadmap

Phase 3 can add Redis short-term memory, PostgreSQL/pgvector long-term memory and persistent checkpoints. Later phases may add cloud deployment. Those are not part of this implementation.


