# Dealer shared work register

[Execution plan and acceptance tests](EXECUTION_PLAN.md) | Updated 22 December 2026 | Local Windows workspace

**Next action** — T06. Start Northwind with the local launcher and a reachable Gemma service, then evaluate Harborpoint. Use the [operations guide](OPERATIONS.md). No live review is running as part of this build.

**Verified locally** — 137 tests passed. The full worker test stopped during G2, reclaimed the same review, reused G1 and wrote one 12-rule report paused for human review using a scripted provider. The launcher returned eight issues. A disposable PostgreSQL instance accepted the schema twice and claimed a job. Chrome verified issue edits, creation, filtering and the four views at mobile width. The prior live Northwind CR-01 result was 62.50%. Full live accuracy is still unknown.

**Current issue status** — Use Issues in the application or run ` .venv\Scripts\python.exe -m backend.cli issues`. The eight rows below are the historical import snapshot. Operator changes are stored in the database.

## Work queue

| ID | Work | Status | Evidence or next check |
|---|---|---|---|
| T01 | Structured run events and inspection | IMPLEMENTED | Timeout and forced-exit tests. Check a live provider failure next. |
| T02 | Extraction checkpoints | REGRESSION_TESTED | G1 reused across process restart |
| T03 | Worker recovery | REGRESSION_TESTED | Single report after forced worker stop. Hosted restart checks pending. |
| T04 | Incident storage and API | IMPLEMENTED | Local role and revision tests. Hosted end-to-end test pending. |
| T05 | Rule comparison | IMPLEMENTED | Deliberately incorrect report detected. Check live output. |
| T06 | Live validation | READY | Northwind and Harborpoint comparisons |
| T07 | Text-only dashboard | VERIFIED_LOCALLY | Chrome walkthrough, Windows and mobile width |
| T08 | Staging and release checks | WAITING_FOR_T06 | Restore and rollback evidence |
| T09 | Rattle experiment | DEFERRED | Separate proof and differential test results |

## Issue register

The IDs below follow the eight-issue list in the supplied notes. Older ERR numbers belong to a different list. Scope each result to the stated test. No issue is closed by this initial inventory.

| ID | Issue | Overall status | Evidence and next action |
|---|---|---|---|
| BUG-008 | G2 stopped without a terminal event | INVESTIGATING | See INC-008. Reproduce safely under T01–T03. |
| BUG-001 | Ollama connection failures | REGRESSION_TESTED | Refusal retry and timeout tests in tests/test_ollama.py. Verify recovery against a live service restart. |
| BUG-002 | GPT-OSS exceeded 600 seconds during G4 | FIXED | Batching and low reasoning implemented. Original cause unconfirmed. Retest affected batches before claiming success. |
| BUG-003 | Input truncation | REGRESSION_TESTED | Context estimate guard tested. Compare actual server counts on a long document. Estimates can miss truncation. |
| BUG-004 | Incorrect citation IDs | VERIFIED | Northwind CR-01 only. Exact matching and saved citations verified. Expand to ambiguous edge cases. |
| BUG-005 | Missing retry erased a candidate | REGRESSION_TESTED | tests/test_extraction.py covers retained candidates. Verify live retry history before closure. |
| BUG-006 | Minimum appraisal treated as valuation | VERIFIED | Northwind CR-01 only. Page 13 supplied the valuation. Test a minimum-only document. |
| BUG-007 | Native module unavailable | VERIFIED | tests/test_rust_engine.py and CLI parity checks passed locally. Confirm clean setup in staging. |

Local evidence for BUG-004 and BUG-006 is `runs/d18b35c59699458fb0c75c0d493b9505.json`. Raw reports and caches stay local. Save a sanitized summary with the issue when handing off.

## INC-008 | BUG-008 | Northwind interruption

| Field | Record |
|---|---|
| Overall status | INVESTIGATING |
| Severity and priority | S2_HIGH, P0 proposed |
| Owner | UNASSIGNED |
| Impact | Full 12-rule review unavailable |
| Environment | Local Windows, temporary Ollama server, gemma4:e4b, Rust selected for CR-01 |
| Evidence | runs/northwind-live.log and two local files under .cache/northwind-live |
| Reproduction | Controlled worker exit reproduced a similar interruption. Original cause remains unknown. |
| Root cause | UNKNOWN. Session loss is a hypothesis. No recorded timeout, exit code or stack trace. |
| Proposed solution | Implemented local recovery with event records, checkpoints, worker ownership and heartbeat checks. |
| Fix / regression / verification | IMPLEMENTED / PASSED / LIVE PENDING |
| Prevention / documentation | PLANNED / DRAFTED |
| Closure evidence | Demonstrate forced-stop recovery and one complete live review. Record remaining uncertainty about the original incident. |

### Timeline on 22 December 2026, India time

| Time | Observation |
|---|---|
| 19:25:11 | Connected to Gemma and started G1. |
| 19:27:18 | G1 completed in 127.427 seconds. Expanded search began. |
| 19:29:25 | Expanded search completed in 126.772 seconds. G2 started. |
| 21:14:26 | No final report or G2 completion was found. The exact stop time is unknown. |

## Operating rules

**Keep three separate statuses.** A task can be READY, IN_PROGRESS, WAITING, BLOCKED, DEFERRED or DONE. A run can be QUEUED, RUNNING, STALE, INTERRUPTED, PAUSED, FAILED or COMPLETE. An issue follows the lifecycle below. Never infer a financial verdict from any of these statuses.

| Issue stage | Minimum evidence to enter |
|---|---|
| DETECTED / RECORDED | Observation, then an ID, timestamp, impact and source |
| REPRODUCED | Repeatable steps and observed failure. If unavailable, record the attempt and continue investigation. |
| INVESTIGATING / INVESTIGATED | Hypotheses under test, then confirmed cause with evidence |
| SOLUTION_PROPOSED / IN_PROGRESS | Proposed change and acceptance test, then named owner and started work |
| FIXED | Implemented change with files or commit reference. Retest still required. |
| REGRESSION_TESTED | Original failure test and relevant suite pass on the changed build |
| VERIFIED | Intended environment demonstrates the expected result. Include scope and evidence. |
| CLOSED | Verification, prevention decision, documentation and closure decision recorded |
| REOPENED / BLOCKED | Confirmed recurrence, or a named dependency preventing work. Retain previous stage and next action. |

Failed tests or verification return the issue to INVESTIGATING with the failed result retained. Record mitigations separately when the cause is unknown. A recovery mechanism can be verified while the historic cause remains unknown. Never automatically close a defect on a successful retry.

Use S1_CRITICAL for serious harm or data loss, S2_HIGH for core functionality unavailable, S3_MEDIUM for partial impairment and S4_LOW for minor defects. P0 means immediate, P1 current cycle, P2 next cycle and P3 backlog. Priority may change without changing severity.

## Copy for a new issue

Use one overall stage. Fill only the fields supported by evidence. Use UNKNOWN for missing facts and NOT_APPLICABLE with a reason for skipped checks.

```text
Bug ID / title / incident IDs / occurrence count
Overall stage / severity / priority / owner / next action
Observed time and timezone / environment / version / model / agent
Run ID / attempt / expected result / actual result / impact
Reproduction [PENDING] steps and result
Root cause [UNKNOWN] evidence and alternative explanations
Solution [PENDING] proposal and acceptance test
Fix [PENDING] files, commit if available and rollback
Regression [PENDING] test names, date, results and skips
Verification [PENDING] environment, scope, before and after evidence
Prevention [PENDING] follow-up or reason for deferral
Documentation [PENDING] references, lessons, closed by and date
History [time, actor, previous stage, new stage, reason, evidence]
```

## Session handoff

Append a short entry when work stops. Keep conclusions separate from observations.

| Date | Actor | Completed and evidence | Next action or blocker |
|---|---|---|---|
| 2026-12-22 | Codex | Created plan and register. Ran 130 tests and lint. Confirmed two cached calls and no completed full report. | T01 ready. Original G2 cause unknown. |
| 2026-12-22 | Codex | Built the local operations workspace. See tests/test_operations.py and docs/OPERATIONS.md. | T06 remains a live validation task. |
