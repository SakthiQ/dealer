# Dealer Agent | Start or resume work

**Resume at CI validation** - Check the SHA-256 checkout fix on GitHub Actions. Preserve the paused Northwind report for the reviewer.

Use this guide for sequencing. Use **Issues** for defect status, **Runs** for execution evidence and **Reviews** for human decisions. The [original register](WORK_REGISTER.md) is historical. [Operations](OPERATIONS.md) covers installation, access and recovery.

## Start every session here

1. Read the latest user direction and the handoff at the bottom. Check existing code changes before editing. Preserve unrelated work.
2. From the Dealer folder, run these read-only checks. Use the current run ID from Runs when following a newer job.

```powershell
Set-Location .\deal-review
$python = '.\.venv\Scripts\python.exe'
$baseline = 'a90e18476e6d4aa9b8cf4697a07aa4c3'
& $python -m backend.cli issues
& $python -m backend.cli inspect $baseline
Get-Content ".\runs\$baseline\comparison.json"
```

3. If the dashboard is offline, launch **Open-Dealer.cmd** once. Check the worker, latest heartbeat, last completed event and any unmatched request before submitting work. A heartbeat older than 60 seconds warrants investigation. A healthy worker may still be waiting for inference.
4. Resume the earliest unfinished step with evidence. If blocked, record the dependency and continue independent work. Never start a second worker review for an active job. Never acknowledge a paused review to recover a crash.

## 1. Register and reproduce the six discrepancies | P0

The original Gemma run matched **6 of 12** expected verdicts. Five passed, CR-08 failed as expected and six went to human review. The sample expects PASS for each referral. This measures agreement on one document.

1. Search by rule and symptom, including BUG-004 and BUG-005. Link proven recurrences to their existing records. Otherwise create one P0 issue per distinct discrepancy. Let the tracker assign IDs. Keep BUG-008 for the interruption.
2. Record the rule, observed and expected verdicts, baseline ID, relevant term and chunk IDs, stage, owner, priority, severity and next action. Keep sensitive excerpts in the protected review. Record a reason for every revision.
3. Trace PDF chunk, retrieved context, raw candidate, normalized value, verified evidence, rule input and verdict in order. Identify the first divergence. If a model response was never saved, mark it unknown and reproduce with a controlled call.
4. Add a failing test using the smallest representative input. Pair it with an example that must fail or remain unresolved. Confirm both against the policy before changing code.

**Exit** — All six discrepancies map to issue IDs and reproducible evidence or an explicit blocker. Do not assign causes from verdicts alone.

### Use this lifecycle for each fix

| Status | Evidence to record |
|---|---|
| DETECTED / RECORDED | Capture the observation and save a tracker record as RECORDED. |
| REPRODUCED | Command, input identity and failing assertion. |
| INVESTIGATING / INVESTIGATED | Trace the divergence, then record the demonstrated cause. |
| SOLUTION_PROPOSED / IN_PROGRESS | State the change, risk and tests, then begin implementation. |
| FIXED | Identify the implementation and changed files. |
| REGRESSION_TESTED | Record targeted and broader test results, including skips. |
| VERIFIED | Link the fresh live comparison and checked citation. |
| CLOSED | Record prevention and remaining limitations after verification. |
| BLOCKED / REOPENED | Record the dependency and next action, or link a recurrence after verification or closure. |

## 2. Repair structured evidence | P0

Work one row at a time. Inspect agents/extraction.py, agents/verification.py, backend/domain/normalize.py and agents/compliance.py. Change only the layer responsible.

| Order | Investigation and implementation | Regression checks |
|---|---|---|
| CR-02 | Trace each leverage schedule row to the applicable period and maximum. Preserve units and source references. | Multiple periods, missing row, conflicting limits and a breach. |
| CR-04 | Distinguish signing, effective and maturity dates. Apply the policy's start date and calendar convention. Compare stated and derived tenor. | Exact boundary, month end, leap year, missing or conflicting dates. |
| CR-11 | Bind classification to the named borrower and explicit supporting language. Check whether the SPV exception applies. | Operating borrower, SPV, different affiliate and ambiguous entity. |

**Exit** — Each repaired case passes its targeted tests. Missing or conflicting evidence cannot silently become an approval.

## 3. Repair clause judgments | P0

Inspect agents/retrieval.py, agents/semantic.py and the relevant prompts. Test retrieval separately from interpretation. Keep the two independent judgments, exact quote checks and required term linkage. Refer disagreements for review.

| Order | What to establish | Counterexample |
|---|---|---|
| CR-06 | Link security and perfection obligations to the correct collateral and clause. | A repeated quote or an unrelated security promise. |
| CR-07 | Identify the cross-default trigger, threshold, exclusions and remedy. | Cross-acceleration alone or an excluded obligation. |
| CR-10 | Identify the control event, consent requirement and contractual consequence. | A definition without an operative remedy. |

Do not feed expected answers to agents, hard-code sample names, weaken citation checks or edit fixtures to improve scores. Run the following before live validation.

```powershell
& $python -m pytest tests/test_extraction.py tests/test_deterministic_review.py tests/test_full.py -q
& $python -m pytest -ra --tb=short
.\.venv\Scripts\ruff.exe check agents backend tests
```

**Exit** — Save test outcomes against each issue. Investigate failures and unexpected skips before claiming regression coverage.

## 4. Rerun Northwind | P0

1. Check the configured Ollama endpoint and installed model digest. The prior endpoint was http://127.0.0.1:11435. Confirm Gemma, Rust CR-01 and the worker are available.
2. Submit samples/normal_northwind/deal.pdf through the dashboard with full scope and a fresh ID. Record code revision or local changes, PDF hash, policy, engine, model digest, settings and start time. Keep the original run untouched.
3. Monitor G1 through G6, retries, verification, compliance, risk and report generation. Record timeouts and recovery attempts. If interrupted, check lock ownership and resume only with matching inputs. Investigate an exhausted three-attempt budget.
4. Compare the saved report before human corrections. Substitute the actual report filename stem.

```powershell
$run = Read-Host 'New report filename without .json'
& $python -m backend.cli compare ".\runs\$run.json" samples\normal_northwind
```

**Target** — Twelve unique decisions, eleven passes and only CR-08 failing. Verify the citations and the 60-day versus 45-day finding. Report RUN_PAUSED separately from mismatches. A paused report is provisional.

## 5. Run Harborpoint | P0

Repeat step 4 with samples/edge_harborpoint/deal.pdf, a new ID and the same configuration. Run the comparison even if Northwind still has discrepancies.

```powershell
$run = Read-Host 'Harborpoint report filename without .json'
& $python -m backend.cli compare ".\runs\$run.json" samples\edge_harborpoint
```

| Expected verdict | Harborpoint rules |
|---|---|
| PASS | CR-02, CR-03, CR-06, CR-08, CR-10, CR-12 |
| FAIL | CR-04, CR-07, CR-09, CR-11 |
| NEEDS_HUMAN_REVIEW | CR-01, CR-05 |

**Release check** — Aim for 12/12 on each sample. Block release for any false approval, missing or duplicate decision, unsupported conclusion or unexplained discrepancy. Link every mismatch. Report each sample separately and retain both original and corrected verdicts.

## 6. Benchmark and optimize | P0

Run Gemma and Qwen on both full PDFs with the same policy, hardware, context budget and cache conditions. Confirm installed tags first. Use fresh IDs and separate cold starts from warm runs. Reuse comparable measurements from steps 4 and 5. Repeat before claiming a speedup.

Record one row per run with model, sample, ID, matches out of 12, false approvals, referrals, citation errors, calls, retries, token counts, total elapsed time, slowest stage and failures. Mark unavailable metrics unknown. Exclude human waiting time from inference comparisons.

Rank bottlenecks by measured time. Test one change at a time, starting with duplicate calls, irrelevant context and supported reasoning settings. Repeat both comparisons. Keep a faster configuration only if evidence quality and verdicts hold.

## 7. Validate human review | P0

Use a disposable test review. Check viewer denial, reviewer access, clause and schedule corrections, rejection of invalid evidence, stale edits, audit history and restart while paused. Confirm affected rules recompute and unaffected evidence survives. Test explicit acknowledgement and duplicate submission in the isolated test. Confirm a single final report. Leave actual decisions to the authorized reviewer.

## 8–12. Finish engineering and delivery

| Step | Work in order | Exit evidence |
|---|---|---|
| 8. Reliability and access, P1 | Capture CPU, RAM and available GPU data. Classify service, timeout, validation and worker failures. Show last success and next action in Runs. Test keyboard and mobile navigation, access controls, redaction and document isolation. Simulate service loss, worker death, competing workers and retry exhaustion. | Redacted incident traces, recovery tests, denied unauthorized requests and a browser walkthrough. Evaluate more Rust rules only with parity tests and a measurable benefit. |
| 9. PostgreSQL and Docker, P1 | Validate compose.yaml, build in a disposable environment, apply migrations twice, run a full job, restart during extraction and pause, test concurrent claims, then restore a backup into a separate database. | One owner, preserved checkpoints, consistent reports and verified restored data. Run the same checks in CI. |
| 10. Rattle experiment, P2 | Check Linux or WSL2 availability, pin Rattle and AnTT, specify LTV independently with valid domains and arithmetic bounds. Prove the threshold property and compare with Rust at boundaries and randomized inputs. | Reproducible proof log, differential results and scope statement. Proof covers only the specified implementation. Track unavailable tooling separately. |
| 11. Deployment, P1 | Confirm target, cost and authorization before provisioning or publishing. Configure secrets, identity, HTTPS, database, retention, backups, alerts and rollback. Test staging before production. | CI results, staging smoke test, restore and rollback evidence, then an authorized deployment check. |
| 12. Submission, P1 | Map each original assignment requirement to code, tests and demo evidence. Update setup, architecture, API, agent flow, results and limitations. Remove secrets and private artifacts from the submission. Record the demo and reproduce setup from a clean checkout. | Requirement matrix, clean build, working demo and explicit gaps. Assess submission and production readiness separately. |

## Handoff after every session

Update the tracker first. Replace the short note below with the date, last verified step, issue and run IDs, supporting test or event, first incomplete action and any blocker. Distinguish a live process from a last observation.

**23 December 2026** — BUG-009 through BUG-014 cover CR-02, CR-04, CR-06, CR-07, CR-10 and CR-11 respectively. All six are REGRESSION_TESTED. The full suite passed 144 tests. The expanded isolated worker correction and PDF resume tests also passed. Replaying the old extraction verified all seven deterministic decisions and borrower classification. Signing date and fees still need investigation. The original raw CR-06 judgment was unavailable, so the citation recovery test is synthetic.

**Northwind rerun** — `5642c6ff-618b-4f6f-ae68-fe26e214b4b5` paused after 3,305 seconds. Verdict agreement improved to 9/12. BUG-009, BUG-010 and BUG-014 verified against exact PDF citations. BUG-011 through BUG-013 remain under investigation. BUG-015 records the 600-second summary timeout and fallback. Do not acknowledge on behalf of a reviewer.

**Harborpoint** — ID `3e826955-3871-495b-a1a6-d873349e20b6` resumed on attempt 2 with both G1 calls reused. Paused after 2,227 seconds on the second attempt. The full run matched 7/12 with no false approvals. Three separate live absence searches then matched the expected failures for CR-07, CR-09 and CR-11. Each passed the final scan checks against 133 chunks. The combined comparison in targeted-comparison.json is 10/12, without recomputing downstream risks or revising the original report. BUG-016 remains REGRESSION_TESTED pending a fresh full review.

**Summary performance** — BUG-015 verified for timeout only. The v3 summary took 77.93 seconds on Harborpoint and 71.53 seconds on a separate Northwind replay. BUG-017 tracks one and three rejected generated citations respectively. The complete suite passed 152 tests and Ruff was clean.

**CPU benchmark** — Session `cpu-dec23` has a four-job manifest in runs/benchmark-cpu-dec23.json. Check worker status and heartbeat in Runs first. If no worker holds the lock and the local model service is available on port 11435, resume from the project folder with `.venv\Scripts\python.exe -m scripts.benchmark_reviews cpu-dec23`. This reuses the existing IDs. Keep the dashboard worker stopped during a model comparison. The controller selects its model per job. Never acknowledge real reviews to restart inference.

Gemma Northwind 7a780ebcd4e64b368fa949234f37c229 matched 10/12 with CR-02 and CR-10 referred. The scalar-plus-exception representation for CR-02 passed a separate replay after the benchmark process started. Gemma Harborpoint d301066d3ee94cc1aa898d4771c9502c matched 12/12. Both reports paused, with no agent errors. The source-ID changes verified BUG-011, BUG-012, BUG-016 and BUG-017 for Gemma. The suite passed 155 tests. PostgreSQL 19 passed a disposable lock, migration and worker correction test. CI and Docker validation are pending.

**Benchmark complete, 23 December 2026** — All four cpu-dec23 reports are paused for human review. No active worker is needed. See [Operations](OPERATIONS.md) for the independent launcher. The supervisor completed Harborpoint on attempt 2, released the lock and skipped the saved reports on a second invocation. The suite passed 163 tests. An actual Windows Explorer launch across a desktop disconnection remains untested.

| CPU model | Northwind | Harborpoint | Total agreement | Successful model call time |
|---|---|---|---|---|
| Gemma 4 E4B | 10/12 | 12/12 | 22/24 | 40.6 minutes |
| Qwen 3.5 9B | 8/12 | 10/12 | 18/24 | 111.2 minutes |

Times sum successful calls including repeated calls. They exclude downtime and interrupted calls. These are single runs with different recovery histories and a CR-02 revision during the benchmark. Neither model produced a false pass on these two documents. Use Gemma as the provisional CPU default.

Qwen Northwind 39d4163de018427e914e3559dd567c11 differed on CR-02, CR-04, CR-05 and CR-12. Qwen Harborpoint a17b528cedbb4225b9a31b7cae2f395c referred CR-09 and CR-12 unexpectedly. Next, address Northwind CR-10 and validate the revised CR-02 on a new full Gemma review. Preserve the paused reports.

**Step 10** — [CR-01 proof draft](../verification/rattle/README.md) added. Rust matched 10,010 exact rational comparisons. The 32 generated Rattle tests and AnTT proof are unexecuted. WSL returned E_ACCESSDENIED.


## Northwind verification on 23 December 2026

Fresh Gemma 4 E4B run `a8e314bff07140baa0465a4780e8d041` matched 12/12 expected decisions on one attempt with no agent errors. CR-02 evaluated both 3.50 and 3.25. CR-10 cited the section 9.1 introductory words and item (h). CR-08 failed as expected. BUG-009 and BUG-013 are verified. The report remains paused for human review. The 20 successful model calls took 992.25 seconds in total. This is one sample run.

The original GitHub workflow failed during checkout. The replacement uses checkout v7.0.1 in both workflows. Confirm hosted validation before deployment. Rattle proof execution still requires a Linux runner.
