"""Run the first evidence-backed review slice and save its audit record."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from agents.compliance import extraction_keys, review_deterministic
from agents.corrections import Correction
from agents.ingestion import ingest
from backend.domain.ltv import LtvDecision, evaluate_ltv, rule_limit
from backend.domain.policy import load_policy
from backend.infrastructure.llm import StructuredLLM
from backend.orchestration.extract_verify import extract_and_verify
from backend.orchestration.graph import EXTRACT, run_graph
from backend.prompts import load_prompt
from backend.telemetry import Trace, TracedModel


def review_document(
    document: Path,
    policy_file: Path,
    out_dir: Path,
    llm: StructuredLLM,
    *,
    model: str,
    engine: str,
    scope: str = "cr01",
    thread_id: str | None = None,
    pause: bool = False,
    acknowledge: str | None = None,
    previous: Path | None = None,
    correction: Correction | None = None,
) -> Path:
    run = UUID(thread_id).hex if thread_id else uuid4().hex
    trace = Trace(
        out_dir, run, model, getattr(llm, "event_sink", None), getattr(llm, "ownership_guard", None)
    )
    with trace.span("review") as metadata:
        if hasattr(llm, "health_check") and not acknowledge:
            with trace.span("provider_check"):
                llm.health_check()
        output = _execute(
            document,
            policy_file,
            out_dir,
            llm,
            model,
            engine,
            scope,
            thread_id,
            pause,
            acknowledge,
            previous,
            correction,
            run,
            trace,
        )
        metadata["state"] = json.loads(output.read_text(encoding="utf8")).get("status", "complete").upper()
        return output


def _execute(
    document,
    policy_file,
    out_dir,
    llm,
    model,
    engine,
    scope,
    thread_id,
    pause,
    acknowledge,
    previous,
    correction,
    run_id,
    trace,
):
    timing_start = len(getattr(llm, "timings", []))
    policy = load_policy(policy_file)
    if scope not in {"cr01", "deterministic", "full"}:
        raise ValueError(f"Unknown review scope: {scope}")
    rule = next((r for r in policy.rules if r.id == "CR-01"), None)
    keys = ("loan_amount", "collateral_value") if scope == "cr01" else extraction_keys(policy)
    if scope == "cr01" and rule is None:
        raise ValueError("The selected policy has no CR-01 rule.")
    if not keys:
        raise ValueError("The selected policy has no deterministic rule inputs.")
    with trace.span("ingest"):
        doc = ingest(document)
    revision = {}
    changes = []
    if previous is not None or correction is not None:
        if previous is None or correction is None or scope != "full":
            raise ValueError("Corrections require a full review, previous report and correction.")
        prior = json.loads(previous.read_text(encoding="utf8"))
        if prior["schema_version"] != "full-v1" or prior["document"]["sha256"] != doc.sha256:
            raise ValueError("Previous full report and document do not match.")
        if (
            prior["policy"]["rules"] != [r.model_dump() for r in policy.rules]
            or prior["policy"]["version"] != policy.version
        ):
            raise ValueError("Policy changed. Start a new review.")
        changes = [Correction.model_validate(item) for item in prior.get("corrections", [])]
        changes.append(correction)
        revision = {"parent_run_id": prior["run_id"], "corrections": [item.model_dump() for item in changes]}
    llm = TracedModel(
        llm, trace, [doc.sha256, policy.model_dump(mode="json"), model, engine, revision], scope == "full"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    decisions = {}
    if scope == "full":
        identity = {
            "document": doc.sha256,
            "policy": policy.model_dump(mode="json"),
            "model": model,
            "engine": engine,
            "revision": revision,
        }
        state = run_graph(
            doc,
            policy,
            llm,
            engine,
            changes,
            out_dir / "checkpoints.sqlite",
            run_id,
            identity,
            pause,
            acknowledge,
        )
        result = EXTRACT.validate_python(state["result"])
        decisions = {
            **state.get(
                "report",
                {
                    "status": "paused",
                    "review_queue": state["queue"],
                    "summary": state["executive"]["compliance_tally"],
                    "executive_summary": state["executive"],
                    "risk_register": state["risks"],
                    "errors": state["errors"],
                },
            ),
            "rule_results": state["findings"],
            "deferred_rule_ids": [],
            "acknowledged_by": state.get("acknowledged_by"),
        }
    else:
        if thread_id or pause or acknowledge:
            raise ValueError("Checkpoint options require full scope")
        result = extract_and_verify(llm, doc.chunks, keys=keys)
    if scope == "cr01" and rule is not None:
        limit = rule_limit(rule)
        if doc.unreadable_pages:
            decision = LtvDecision("needs_human_review", "document contains unreadable pages", str(limit))
        else:
            decision = evaluate_ltv(rule, result.terms, engine=engine)
        decisions = {"result": asdict(decision)}
    elif scope == "deterministic":
        findings = review_deterministic(
            policy, result.terms, unreadable_pages=doc.unreadable_pages, engine=engine
        )
        decisions = {
            "rule_results": [finding.model_dump(mode="json") for finding in findings],
            "deferred_rule_ids": [r.id for r in policy.rules if scope != "full" and r.check == "llm"],
        }

    cited_ids = {
        ev.found_in_chunk or ev.chunk_id
        for term in result.terms
        for ev in term.evidence + term.excluded_evidence
    }
    prompts = ["extraction.full", "extraction.retry"]
    if scope == "full":
        prompts.extend(["extraction.evidence", "compliance.judge", "risk_summary"])
    record = {
        "schema_version": "cr01-v1" if scope == "cr01" else f"{scope}-v1",
        "run_id": run_id,
        "reviewed_at": datetime.now(UTC).isoformat(),
        "document": {
            "file": document.name,
            "sha256": doc.sha256,
            "pages": doc.pages,
            "chunk_count": len(doc.chunks),
            "unreadable_pages": doc.unreadable_pages,
        },
        "policy": {
            "name": policy.rule_set,
            "version": policy.version,
            **(
                {"rule": rule.model_dump()}
                if scope == "cr01" and rule is not None
                else {
                    "rules": [
                        r.model_dump() for r in policy.rules if scope == "full" or r.check == "deterministic"
                    ]
                }
            ),
        },
        "model": model,
        "llm_timings": getattr(llm, "timings", [])[timing_start:],
        "prompts": {name: load_prompt(name)[0] for name in prompts},
        "engine": engine,
        **decisions,
        **revision,
        "terms": [term.model_dump(mode="json") for term in result.terms],
        "cited_chunks": [
            chunk.model_dump(mode="json") for chunk in doc.chunks if chunk.chunk_id in cited_ids
        ],
        "retries_used": result.retries_used,
        "messages": [message.model_dump(mode="json") for message in result.messages],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{run_id}.json"
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        trace.guard()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path
