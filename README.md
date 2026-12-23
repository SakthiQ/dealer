# Dealer Agent

[Vercel deployment and routing](docs/VERCEL.md)

[CR-01 Rattle and AnTT verification experiment](verification/rattle/README.md) — proof draft pending Linux validation.

[Start or resume work](docs/CONTINUE.md) | [Operations](docs/OPERATIONS.md) | [Original work register](docs/WORK_REGISTER.md) | [Execution plan](docs/EXECUTION_PLAN.md)

## Windows dashboard

Open [Open-Dealer.cmd](Open-Dealer.cmd) from the prepared project folder. Choose a session password, then sign in as **reviewer**. See [Operations guide](docs/OPERATIONS.md) and [Dashboard preview](docs/issue-register.png). This starts a loopback server and supervised local worker. Fresh installs need the dependencies and frontend build described in the guide.

The default CLI scope evaluates seven deterministic rules. Full scope also invokes five semantic checks. The local dashboard uses the full worker workflow. Scripted tests and live financial evaluations have separate acceptance criteria.

## Run locally

From the `deal-review` directory with Python 3.14 and uv installed:

```powershell
uv sync --locked
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` in `.env`. Set `GEMINI_MODEL` if your key uses a different Gemini model ID. Start with a synthetic agreement because text from the input document is sent to Gemini.

```powershell
uv run deal-review validate
uv run pytest
uv run deal-review review samples/normal_northwind/deal.pdf
```

Each successful review writes a separate report under runs/. The default review evaluates LTV,
leverage, debt-service coverage, tenor, benchmark and margin, quarterly reporting, and governing
law and jurisdiction. The rule checker uses exact rational arithmetic for numeric thresholds.
For date-based tenor, maturity is compared with the calendar deadline. For schedules, each
value and its applicability period need supporting text.

To reproduce the original CR-01 report format, add --scope cr01 to the review command.
The LTV percentage displayed in the report is rounded separately from the rule comparison.

## Optional native engine

With Cargo and the platform's Rust build tools installed, build the PyO3 extension into the project environment:

```powershell
uv sync
uv pip install --python .venv\Scripts\python.exe "maturin>=1.17,<2"
.venv\Scripts\maturin.exe build --release --locked --manifest-path engine/Cargo.toml --interpreter .venv\Scripts\python.exe
$wheel = Get-ChildItem engine\target\wheels\dealer_engine-*.whl | Sort-Object LastWriteTime -Descending | Select-Object -First 1
uv pip install --python .venv\Scripts\python.exe --reinstall $wheel.FullName
uv run --no-sync python -m pytest tests/test_rust_engine.py tests/test_review_cr01.py -ra
uv run --no-sync deal-review review samples/normal_northwind/deal.pdf --scope cr01 --engine rust
```

Python is the default. With `--engine rust`, the backend passes verified monetary amounts in minor units and the exact threshold fraction to the PyO3 extension for CR-01. The other deterministic checks run in Python. The CLI reports a missing Rust extension explicitly. Reinstall the wheel after an exact `uv sync` removes optional packages.

## Current scope

- Seven deterministic policy rules and a local JSON audit record. Use --scope full for semantic evaluation.
- Automatic CR-01 decisions use supported USD and INR expressions. Unqualified dollar signs, conflicting amounts, incompatible currencies, unreadable pages, and missing or unverified evidence can trigger human review.
- Citation verification establishes that an amount appears in its cited passage. The model still interprets which valuation applies. The current workflow cannot independently establish semantic applicability across the entire agreement.
- The test suite exercises the CLI with a deterministic model fixture and actual PDFs. A live Gemini run requires a valid key.


## Full review

Run uv run deal-review review samples/normal_northwind/deal.pdf --scope full.
Full mode includes five Gemini clause judgments with citation checks and a second reading.
Missing clauses get one additional evidence search. Unconfirmed absence goes to the reviewer.
The report includes scored failed rules, a prioritized review queue and verdict counts.
A failed judgment yields a partial report. An extraction failure stops the run.

## Local web demo

Install Docker Compose and populate .env from .env.example. Use a random alphanumeric
DB_PASSWORD, a separate REVIEW_PASSWORD and a Gemini API key. Run docker compose up --build.
Open http://127.0.0.1:8000 and log in as reviewer with REVIEW_PASSWORD.
The API accepts a synthetic PDF up to 10 MiB and stores the PDF, result and one permanent
reviewer note in PostgreSQL. The worker reopens SQLite checkpoints on a named volume. In-flight calls may repeat. The web worker requires the Rust extension built by Docker.
The container stack has not been run in the development sandbox. Keep the demo on localhost.

## Agent review and revisions

Full reviews build an evidence-backed risk register, executive summary, and prioritized
review queue. Risk scores and the narrative tally are computed locally. Any failure,
unresolved judgment, scoring error, or additional risk blocks an automatic approval
recommendation under this prototype's conservative settings. Human reviewers must
check whether cited passages substantiate model-proposed risks.

To correct one scalar term, supply the original document and full report. In a JSON
file put key, value_text, chunk_id, quote, reviewer, and justification. Copy the
quote exactly from the cleaned chunk. For example:

    uv run deal-review review agreement.pdf --scope full --previous runs/previous.json --correction correction.json

A revision re-extracts the agreement, reapplies recorded corrections in order, and
reruns all decisions. This incurs fresh Gemini requests and other model judgments
can change. A new report links to the previous run. The reviewer field is self-reported.
The dashboard supports cited clauses and scheduled values. Web notes remain separate.

## Pause and resume a full review

Run uv run deal-review review agreement.pdf --scope full --pause. A nonempty review
queue pauses before final assembly. Use the same file, policy, model and output folder:
uv run deal-review review agreement.pdf --scope full --thread-id THREAD --acknowledge ReviewerName

Acknowledgment records a reviewer name and preserves the findings. It does not grant credit
approval. The dashboard creates a separate child review for corrections. For a schedule,
include a quote, value and period for every step. Keep the checkpoint database private
alongside the reports because it contains agreement evidence. The CLI re-parses the input
to validate its hash. Changes to the document, policy, model or corrections require a new run.

## Application boundaries

| Layer | Location | Responsibility |
| --- | --- | --- |
| Frontend | frontend/src/ | Displays the queue, source evidence, reports, and correction form. Uses the same-origin /reviews API. |
| Backend API | backend/api.py | Serves the dashboard, authenticates reviewers, stores incoming jobs, and exposes review status and actions. |
| Backend worker | backend/worker.py | Claims jobs, runs the review workflow, and saves the report and status. |
| Agents and workflow | agents/ and backend/orchestration/ | Extract, verify, assess policy, score risk, escalate, pause or resume, and assemble findings. |
| Integrations | backend/infrastructure/ and engine | Model provider, document parsers, and native loan-to-value calculation. |
| Deployment | compose.yaml and deploy/ | Builds the app image and starts separate API, worker, and database services. |

The browser calls the API. The API writes jobs and reads results from PostgreSQL.
The worker claims jobs from the same database and invokes LangGraph. The worker
alone receives the Gemini key and mounts the persistent SQLite checkpoint volume.
A correction creates a child job. An acknowledgment requeues the original job
so the worker can resume the existing checkpoint.

Local Compose entry point: docker compose up --build

### React dashboard development

From frontend, install dependencies with npm install and run npm run build.
FastAPI serves frontend/dist on port 8000 after you start the backend. Docker Compose
builds the frontend automatically. For hot reload, run npm run dev with FastAPI on
port 8000. Vite proxies the /reviews endpoints to FastAPI. The dashboard uses the
existing reviewer HTTP Basic login.

## Local Ollama provider

Set DEAL_PROVIDER=ollama, OLLAMA_MODEL=gemma4:e4b, and
OLLAMA_BASE_URL=http://127.0.0.1:11435 in .env. Keep Ollama running on that port.
Run uv run deal-review smoke, then run a full review with --scope full.
The Docker worker uses OLLAMA_DOCKER_URL (default http://host.docker.internal:11435).
The host Ollama service must accept requests from Docker for the container path.
Set DEAL_PROVIDER=gemini to switch back to the hosted provider.

To compare extraction with Qwen, set OLLAMA_MODEL=qwen3.5:9b. Dealer disables Qwen thinking for structured extraction requests.
