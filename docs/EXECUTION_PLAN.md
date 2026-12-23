# Dealer Agent execution plan

For the current sequence, follow [Start or resume work](CONTINUE.md). This earlier plan explains the original milestones.

[Shared work register](WORK_REGISTER.md) | [Project setup](../README.md)

Decision proposed on 22 December 2026. This is a delivery plan. Use the register for current status, evidence and the next action.

**First outcome.** Interrupt a test review during G2. After restart, the same review resumes at G2, retains both G1 results, produces one report and shows an understandable history. Prove this with a scripted provider before spending time on another live model run.

## How we work together

- Sakthi can read the register first, change priorities, add observations, reproduce a test, and decide which risks to accept. Only an authorized reviewer can acknowledge a financial review.
- Codex reads the register and checks the latest run before changing anything. Pick one ready task, record the owner, demonstrate the failure, make the smallest change, test, then update the evidence and next action. Never assume a command is still running because a previous chat said it started.
- Either person can report an issue or attach evidence. On handoff record the last successful step, first incomplete step, exact safe next action and any blocker. Do not assign work to an absent user. A task is active only while someone or a confirmed process is working on it.
- Keep the register in the project during the first milestones. Use one row per defect and link occurrences to it. Once the database tracker ships, import and reconcile the eight IDs, then generate the Markdown view from the database. Avoid editing two copies.

## Delivery order

Each row is a separately testable change. Start with T01. T04 and T05 can proceed independently after T01. Task status lives in the register.

| ID | Priority and dependency | Implementation | Evidence required to finish |
|---|---|---|---|
| T01 | P0, ready | Instrument CLI and worker with the same event writer. Wrap graph nodes and each model request, including expanded searches and retries. Add a run inspector. | A scripted timeout identifies the request, elapsed time, attempt and last success without exposing document text. A forcibly stopped process leaves an unmatched start event. |
| T02 | P0, T01 | Persist successful extraction calls inside the extraction node. Use the local checkpoint directory for CLI and the existing persistent volume for Compose. | Interrupt after G1 and during G2. Restart a new process with the same identity. Assert zero repeated G1 calls and equivalent findings to a clean run. |
| T03 | P0, T02 | Add worker heartbeats, independent stale-run detection, guarded recovery and bounded retry. Distinguish a stopped worker from a slow model. | Kill a disposable test worker. A replacement resumes once. A slow healthy call, two competing workers, an exhausted budget and a paused review all behave correctly. |
| T04 | P1, T01 | Extend PostgreSQL and FastAPI with incident links, issue history and read-only run progress. | Migration runs twice without data loss. Repeated events are deduplicated. Stale edits and unauthorized changes fail. |
| T05 | P0, T01 | Add a repeatable report comparison command using both sample expected files. | The command detects a missing rule, duplicate rule, wrong verdict, unsupported citation and a false approval. It distinguishes a paused run from a completed report. |
| T06 | P0, T03 and T05 | Run Northwind through the persistent worker with Gemma and the Rust CR-01 engine. Follow with Harborpoint and failure cases. | Save run IDs, all twelve expected versus actual verdicts per sample, citation checks, durations and discrepancies. Open a linked issue for every unexplained mismatch. |
| T07 | P1, T04 | Add Runs and Issues views in React. Keep the existing document review and correction flow. | A user can locate the last completed call, read the next action, trace a fix to a test, and see a stale run after refreshing. Verify keyboard and mobile use. |
| T08 | P1, T06 and T07 | Validate the full Compose deployment locally, then in a separate staging environment using synthetic data. | Record restart recovery, access checks, backup restore, rollback and an end-to-end browser review. Resolve release blockers before any production decision. |
| T09 | P2, after recovery | Isolate a Rattle and AnTT experiment under verification/. Specify the same integer LTV comparison as the Rust engine. | Record toolchain version, proof output, assumptions and comparisons with Python and Rust. A failed or unavailable proof remains pending. Keep this out of runtime decisions. |

## Engineering decisions

### T01. Make an interrupted run diagnosable

Start in `backend/orchestration/review.py`, `backend/orchestration/graph.py`, `backend/infrastructure/llm.py` and `backend/worker.py`. Add a small `backend/observability/` module. Allocate a stable review ID before ingestion, a fresh attempt ID per restart, and a call ID per request. Keep the review ID distinct from the attempt even when the CLI supplies a thread ID.

Use one structured event format. For local runs write `runs/<review_id>/events.jsonl` and flush each state change. For hosted runs persist events in PostgreSQL. Keep logging available before and after model calls, including exceptions. Do not depend on a final report being written.

| Record | Minimum fields |
|---|---|
| Every event | Event ID, UTC time, review ID, attempt, stage, event type, component, environment and build version |
| Model call | Call ID, model and version when available, prompt version, elapsed milliseconds, input/output tokens, retry count and cache hit |
| Failure | Stable error code, exception class, sanitized diagnostic, failed stage, last checkpoint, recovery eligibility and optional incident ID |
| Recovery | Previous attempt, reason, owner, reused steps, invalidated steps and retry budget remaining |

Emit STARTED, SUCCEEDED, FAILED, CHECKPOINT_SAVED, REUSED, PAUSED and RESUMED events. A missing end event means the outcome is unknown until independently checked. Record diagnostic write failures to a separate fallback such as stderr. If a checkpoint cannot be committed, do not mark that step durable.

Log only allowlisted metadata. Never copy prompts, quotes, API keys, raw model output, full exception strings or customer filenames into shared logs. Keep protected extraction data separate. Restrict diagnostics, test redaction with synthetic secrets, rotate logs, and agree retention and deletion periods before using real documents.

### T02 and T03. Recover without repeating completed work

The existing graph saves state after the entire extraction node. Keep that boundary and add smaller checkpoints for each successful, schema-validated extraction call, including G4 batches. Write atomically. Save validated output separately from verification status. A cache hit still goes through evidence verification.

Bind reuse to review ID, document hash, model identity, generation settings, prompt and schema versions, input hash, policy version and correction revision. Reject corrupt or mismatched entries. Preserve the original incident cache for investigation. The two historic G1 files alone do not establish a compatible production checkpoint.

Keep the existing single-worker PostgreSQL advisory lock for the first release. Extend `deploy/init.sql` and `backend/worker.py` with attempt ownership, last heartbeat, last progress time and an attempt token. Use a separate connection for heartbeats during blocking inference. Start with 15-second heartbeats and a 60-second stale warning. Tune from measured runs.

- Healthy heartbeat with no recent progress means check the call deadline. Show the current stage and elapsed time. Do not start a second worker for a slow request.
- Stale heartbeat means inspect the lock and worker health. Only the new lock holder may reclaim the job. Guard checkpoint publication and final writes with current ownership. A stale writer must not overwrite results.
- Keep the current three-attempt ceiling for unexpected worker loss. Retry transient connection refusals with backoff. Stop on invalid input, incompatible checkpoints or exhausted retries. Do not blindly repeat long inference timeouts.
- Preserve PAUSED for human review. The current resume endpoint acknowledges a review. Use a separate recovery action for interrupted jobs. Never record a reviewer decision on automatic restart.
- Test database outages, an unavailable model, malformed output, a full checkpoint disk and death after a successful call but before its commit. Only uncommitted work may repeat. Use a disposable worker and synthetic documents.

### T04 and T07. One interface for people and automation

Extend `reviews` and add `review_events`, `incidents`, `issues` and `issue_history`. An incident is one occurrence. An issue tracks the defect across occurrences. Group probable repeats by component, stage, error class and stable code. Require confirmation for uncertain matches. Store actor, timestamp, old/new status, reason and evidence for every transition.

Build on `backend/api.py`, `frontend/src/api.ts` and `frontend/src/App.tsx`.

| Proposed interface | What it should answer |
|---|---|
| GET /reviews/{id}/events?after=... | What finished, what is running, when did the worker last respond? |
| GET /issues and GET /issues/{id} | What broke, how often, who owns it, what evidence exists? |
| POST /issues and PATCH /issues/{id} | Record observations and validated transitions with revision checks. |
| POST /reviews/{id}/retry | Recover an eligible failed run once, with an idempotency key and recorded actor. |

Use text labels, plain tables, search, filters and expandable details. Show last refresh time, timezone, run ID, model, stage, elapsed time, retry count, last success, status and next action. Show UNKNOWN for missing data. Use an explicit stale-data message if polling fails. Start with five-second polling during active reviews. Provide read-only access by default. Require authenticated roles for edits, retries and acknowledgements.

### T05, T06 and T08. Establish readiness

Compare `rule_results` by rule ID with `samples/<case>/expected.json` under `rules`. Score term and citation quality separately using `backend/evaluation.py`. Report missing, extra and duplicate IDs. Confirm each result is supported by the correct clause or documented absence check. A correct verdict from the wrong clause is a defect.

Run normal and edge fixtures, exact threshold and one-minor-unit-over cases, missing values, zero collateral, mixed currencies, conflicting schedules, unreadable pages, injected document instructions, model outages and interrupted jobs. Keep live, scripted and replayed results separate. Report measured times and token counts by stage. Compare models only under identical inputs and settings.

Proposed release gate: all expected rule IDs exactly once, expected verdicts on both curated samples, no unsupported approvals, no unresolved P0 defects, passing recovery and access tests, and a documented rollback. Record any unresolved P1 risk and its owner. A successful review may include a policy FAIL or a justified human referral. Track software health separately from financial findings.

### What to defer

Keep Python, React, PostgreSQL, SQLite checkpoints, Ollama and Rust. Start with standard Python logging and the existing worker. Defer Redis, external AI tracing, Sentry, Grafana and two-way GitHub synchronization until a measured need justifies the operational cost. Keep cloud publication, real deal data and Rattle outside the first delivery.

## Validation commands

Run from the project directory in PowerShell. These checks exist today. They do not launch a live model.

```powershell
.venv\Scripts\python.exe -c "import dealer_engine; print(dealer_engine.ltv_within_limit(75, 100, 3, 4))"
.venv\Scripts\python.exe -m pytest -ra --tb=short
.venv\Scripts\ruff.exe check agents backend tests
```

Record the actual results and date in the register. A missing native module must be visible even when optional tests skip.
