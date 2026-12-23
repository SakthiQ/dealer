# Using Dealer on this Windows computer

## Open the workspace

1. Double-click [Open-Dealer.cmd](../Open-Dealer.cmd) in the deal-review folder. Keep its console open while a review is running.
2. Choose a session password at the prompt. Windows hides the characters while you type. If REVIEW_PASSWORD is already set in the process environment, use that password.
3. Sign in at [localhost](http://127.0.0.1:8010/) as **reviewer**. The browser opens automatically. If a browser remembers older credentials, use a private window.
4. Press Ctrl+C in the console to stop. Reopening keeps the database and starts a replacement worker. Reopen only a trusted local copy.

The issue register works without Ollama, Docker or an external database. To run a PDF review, make sure the model service is available at the endpoint printed by the launcher. The local launcher defaults to Ollama. It does not install or start models.

## Resume the saved CPU benchmark on Windows

1. Close the dashboard launcher before starting the benchmark. It has a separate worker. Leave any active review alone until it finishes.
2. Double-click **Resume-Benchmark.cmd** in the project folder from Windows Explorer. It starts the supervisor under your signed-in Windows account. You can close the launcher window and chat. Keep Windows awake and signed in. No scheduled task, startup entry or administrator access is required.
3. Double-click **Benchmark-Status.cmd** for a snapshot. It does not start another worker. Check the update time. If the snapshot is stale, check the worker heartbeat and logs. The live supervisor updates the file every 15 seconds during a review.
4. After a reboot or sign-out, open **Resume-Benchmark.cmd** again. The existing cpu-dec23 manifest, workstation database, sample PDFs and matching model versions are required. Recovery repeats an interrupted request and reuses eligible saved outputs.

This launcher supervises the four saved benchmark jobs only. It connects to localhost port 11435 and starts Ollama if needed. The default model directory is D:\AI-Models\ollama\models, overridable with OLLAMA_MODELS. It stops only an Ollama process it started. It never acknowledges a review. Check runs/benchmark-cpu-dec23.status.json, runs/supervisor-*.err and runs/benchmark-cpu-dec23.ollama.log if it stops. Automatic recovery is bounded. Timeouts, model changes and exhausted attempts need investigation.

## Find what needs attention

| View | Action |
|---|---|
| Issues | Search BUG-008 or filter by status. Open an issue for evidence, next action and earlier revisions. Use Edit issue to change the record. Include a reason. Each save creates a revision. |
| Runs | Select a worker review to inspect stages, timings, token counts, heartbeat and last success. Open the selected review to see the source evidence. Times display in the browser timezone. |
| Incidents | Link a failure to an existing issue, or create a new issue from the occurrence. Historical G2 details live in BUG-008. Only new worker occurrences populate this view. |
| Reviews | Upload a PDF, open a report, inspect citations, record a note, submit corrections or acknowledge a paused review. |

**Two different actions.** Retry failed run queues another eligible attempt. Acknowledge and resume records an explicit human decision. Automatic recovery never acknowledges a financial review.

The register starts with eight historical issues. Its IDs and status changes are stored in the database. The Markdown register is the original planning snapshot. The browser and CLI read the same workstation database by default.

**Reading the indicators.** FIXED records implementation. REGRESSION_TESTED requires test evidence. VERIFIED requires intended-environment evidence. CLOSED requires a prevention decision and a previously verified record. An issue can remain under investigation after a recovery improvement. A policy FAIL is a review result, not a software crash.

## If a run looks stuck

- While running, the worker updates its heartbeat every 15 seconds. The dashboard polls every five seconds. STALE means more than 60 seconds since the heartbeat, or no heartbeat. Check the worker before retrying. A long model call can have a healthy heartbeat.
- When the worker exits, the launcher restarts it. Only the lock holder can reclaim an interrupted job. Completed extraction outputs are reusable for the same review and matching inputs. An incomplete call can repeat. Three worker attempts exhaust the recovery budget. A stalled process that still owns the lock is never forcibly killed by the dashboard.
- For a failed service connection, restore Ollama before retrying. For an input error or exhausted budget, inspect the incident and correct the cause. Keep the original record.
- For a save conflict, copy your unsaved text, reopen the issue and compare the latest revision. A viewer can read issue history and run events, but cannot access PDFs, financial reports or write actions.

## PowerShell reference

From deal-review, use the existing virtual environment. Substitute the printed review ID and report filename.

```powershell
.venv\Scripts\python.exe -m backend.cli issues
.venv\Scripts\python.exe -m backend.cli inspect <review-id>
.venv\Scripts\python.exe -m backend.cli compare runs\<report>.json samples\normal_northwind
.venv\Scripts\python.exe -m pytest -ra --tb=short
```

For CLI-only recovery rerun the same full command with --thread-id and the original UUID, document, provider, model, engine, policy and output directory. Do not run concurrent CLI commands on the same ID. Do not use --acknowledge to recover a crash. Direct CLI runs have file diagnostics and do not create dashboard jobs.

Compare checks the document hash, terminal status, expected rule IDs, verdicts, and exact quote matches within cited chunks. A discrepancy returns exit code 1. Human review is still needed to check clause applicability. An exit code of zero does not establish financial correctness.

## Data and setup

Workstation data is stored in runs/workstation.sqlite. Reports and private checkpoints may contain agreement text. Protect the entire runs folder. Keep it out of source control. The launcher password protects access through the web app only. Use synthetic PDFs for evaluation. Event logs omit prompts, quotes and raw exception messages. Keep issue descriptions free of credentials and borrower data.

Hosted mode uses PostgreSQL and the Compose checkpoint volume. It has a separate database. Set VIEW_PASSWORD in the process environment or Compose to enable the optional viewer login. These are shared roles. Revision history records the role and change reason, not individual identity. Production hosting requires independent identity, retention and backup controls.

On a fresh machine, follow the root README for Python and Rust. Then install the dashboard dependencies in the same environment, build React and launch.

```powershell
uv pip install --python .venv\Scripts\python.exe -r deploy/operations-requirements.txt
Set-Location frontend
npm ci
npm run build
Set-Location ..
.\Open-Dealer.cmd
```

Use Node 22.17 or a compatible release. The prebuilt frontend in this workspace is ready. A fresh clone needs the build step. An exact uv sync may remove the local extension and web dependencies. Reinstall them after syncing.
