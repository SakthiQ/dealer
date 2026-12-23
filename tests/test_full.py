import json
from pathlib import Path

import pytest

from agents.ingestion import ingest
from agents.risk_summary import Proposal
from agents.semantic import Judgment
from backend.config import DEFAULT_POLICY
from backend.domain.extraction_io import EvidenceOutput, ExtractionOutput, ModelEvidence, ModelTerm
from backend.domain.taxonomy import TERMS_BY_KEY
from backend.orchestration.review import review_document


def test_compact_summary_preserves_sources_and_omits_audit_history():
    from agents.risk_summary import summary_prompt
    from backend.domain.models import Evidence, ExtractedTerm

    quote = "A “quoted” clause contains {{gaps}} and a currency amount of ₹100."
    evidence = Evidence(chunk_id="one", page=1, quote=quote, verified=True)
    terms = [
        ExtractedTerm(
            name=key,
            group=TERMS_BY_KEY[key].group,
            term_id=TERMS_BY_KEY[key].term_id,
            status="found",
            evidence=[evidence, evidence.model_copy(update={"chunk_id": "two"})],
            excluded_evidence=[evidence.model_copy(update={"quote": "Excluded material"})],
        )
        for key in ("cross_default", "change_of_control")
    ]
    prompt = summary_prompt(terms, [], [], [])
    data = json.loads(
        next(line.split(": ", 1)[1] for line in prompt.splitlines() if line.startswith("- deal snapshot"))
    )
    assert data["sources"] == [
        {"id": i, "chunk_id": cid, "quote": quote} for i, cid in enumerate(("one", "two"))
    ]
    assert [term["sources"] for term in data["terms"]] == [[0, 1], [0, 1]]
    assert "Excluded material" not in prompt and "attempts" not in prompt


@pytest.mark.parametrize(
    "mode", ["pass", "disagree", "bad_quote", "outage", "recover", "fail", "risk", "bad_risk", "risk_outage"]
)
def test_full_workflow(tmp_path: Path, mode: str):
    path = tmp_path / "agreement.md"
    quote = "Default on other indebtedness constitutes an Event of Default."
    path.write_text(quote + "\n\n" + "Commercial agreement for an offline synthetic review. " * 16)
    chunk = next(c for c in ingest(path).chunks if quote in c.text)
    term = ModelTerm(
        key="cross_default", status="found", evidence=[ModelEvidence(chunk_id=chunk.chunk_id, quote=quote)]
    )

    class Model:
        def invoke(self, prompt, schema, *, purpose):
            if schema is ExtractionOutput:
                return schema(
                    terms=[
                        term
                        if k == "cross_default" and mode != "recover"
                        else ModelTerm(key=k, status="missing")
                        for k, s in TERMS_BY_KEY.items()
                        if s.group == purpose.split(".")[1]
                    ]
                )
            if schema is EvidenceOutput:
                if "CR-07" in prompt and mode == "recover":
                    return schema(result="found", terms=[term])
                return schema(result="absent", sections_searched=["Agreement"])
            if schema is Proposal:
                if mode == "risk_outage":
                    raise TimeoutError()
                risks = []
                if mode in ("risk", "bad_risk"):
                    risks = [
                        dict(
                            title="Exposure to other debt",
                            category="financial",
                            description="Check debt links.",
                            severity=4,
                            likelihood=5,
                            source_ids=[0 if mode == "risk" else 99],
                        )
                    ]
                return Proposal(risks=risks, recommendation="approve")
            assert schema is Judgment
            assert quote in prompt
            if mode == "outage":
                raise TimeoutError()
            failed = mode == "fail" or (mode == "disagree" and purpose.endswith(".2"))
            return schema(
                answer="does_not_meet" if failed else "meets",
                rationale="Synthetic decision.",
                source_ids=["unknown" if mode == "bad_quote" else chunk.chunk_id],
            )

    output = review_document(
        path, DEFAULT_POLICY, tmp_path, Model(), model="fixture", engine="python", scope="full"
    )
    report = json.loads(output.read_text())
    results = {r["rule_id"]: r for r in report["rule_results"]}
    assert len(results) == 12 and not report["deferred_rule_ids"]
    assert results["CR-07"]["verdict"] == {
        "recover": "pass",
        "pass": "pass",
        "fail": "fail",
        "risk": "pass",
        "bad_risk": "pass",
        "risk_outage": "pass",
    }.get(mode, "needs_human_review")
    assert sum(report["summary"].values()) == 12
    assert (report["status"] == "partial") == (mode in ("outage", "risk_outage", "bad_risk"))
    if mode == "fail":
        assert report["risk_register"][0]["score"] == 12

    assert report["executive_summary"]["recommendation"] == "insufficient_information"
    assert report["review_queue"]
    if mode == "risk":
        assert report["risk_register"][0]["score"] == 20
        assert report["review_queue"][0]["target_ref"] == "R-AI-1"
    if mode in ("bad_risk", "risk_outage"):
        assert not report["risk_register"]
        assert report["review_queue"][0]["target_ref"] == "risk_summary"


def test_revision_preserves_original_and_recomputes_verdict(tmp_path):
    from agents.corrections import Correction

    path = tmp_path / "agreement.md"
    quote = "Quarterly statements must be submitted within 60 days."
    path.write_text(quote + "\n\n" + "Synthetic review agreement. " * 30)
    chunk = next(c for c in ingest(path).chunks if quote in c.text)

    class Model:
        def invoke(self, prompt, schema, *, purpose):
            if schema is ExtractionOutput:
                return schema(
                    terms=[
                        ModelTerm(key=k, status="missing")
                        for k, s in TERMS_BY_KEY.items()
                        if s.group == purpose.split(".")[1]
                    ]
                )
            if schema is EvidenceOutput:
                return schema(result="absent", sections_searched=["Agreement"])
            return Proposal(risks=[], recommendation="approve")

    def run(**kwargs):
        return review_document(
            path, DEFAULT_POLICY, tmp_path, Model(), model="fixture", engine="python", scope="full", **kwargs
        )

    original = run()
    before = original.read_bytes()
    correction = Correction(
        key="reporting_days_quarterly",
        value_text="60 days",
        quote=quote,
        chunk_id=chunk.chunk_id,
        reviewer="Test officer",
        justification="Found the reporting deadline.",
    )
    revised = json.loads(run(previous=original, correction=correction).read_text())
    assert original.read_bytes() == before
    assert revised["parent_run_id"] == json.loads(before)["run_id"]
    assert any(r["rule_id"] == "CR-08" for r in revised["risk_register"])
    assert revised["corrections"][0]["reviewer"] == "Test officer"
    with pytest.raises(ValueError, match="must quote"):
        run(previous=original, correction=correction.model_copy(update={"value_text": "30 days"}))


def test_pause_resume(tmp_path):
    path = tmp_path / "sample.md"
    path.write_text("Synthetic loan agreement for checkpoint recovery. " * 24)
    calls = []

    class Model:
        def invoke(self, prompt, schema, *, purpose):
            calls.append(purpose)
            if schema is ExtractionOutput:
                return schema(
                    terms=[
                        ModelTerm(key=k, status="missing")
                        for k, s in TERMS_BY_KEY.items()
                        if s.group == purpose.split(".")[1]
                    ]
                )
            return EvidenceOutput(result="absent", sections_searched=["Agreement"])

    def run(**options):
        output = review_document(
            path, DEFAULT_POLICY, tmp_path, Model(), model="fixture", engine="python", scope="full", **options
        )
        return json.loads(output.read_text())

    paused = run(pause=True)
    assert paused["status"] == "paused" and paused["review_queue"]
    count = len(calls)
    resumed = run(thread_id=paused["run_id"], acknowledge="Test reviewer")
    assert resumed["status"] == "complete" and resumed["acknowledged_by"] == "Test reviewer"
    assert resumed["rule_results"] == paused["rule_results"] and len(calls) == count
    path.write_text(path.read_text() + "Changed agreement")
    with pytest.raises(ValueError, match="mismatch"):
        run(thread_id=paused["run_id"])


def test_review_clause_and_schedule():
    from agents.corrections import Correction, apply_corrections
    from backend.domain.models import Chunk, ExtractedTerm
    from backend.orchestration.extract_verify import ExtractVerifyResult

    first = "The leverage cap is 4.5x through December."
    second = "The leverage cap is 3.5x after December."
    clause = "Other debt defaults trigger immediate repayment."
    text = " ".join([first, second, clause])
    chunks = [Chunk(chunk_id="c", page=1, text=text, span=(0, len(text)))]
    result = ExtractVerifyResult(
        [
            ExtractedTerm(term_id=spec.term_id, group=spec.group, name=key, status="missing")
            for key, spec in TERMS_BY_KEY.items()
            if key in {"cross_default", "max_leverage_ratio"}
        ]
    )
    common = dict(chunk_id="c", reviewer="Credit officer", justification="Manual verification")
    change = Correction(**common, key="cross_default", quote=clause, value_text=clause)
    schedule = Correction(
        **common,
        key="max_leverage_ratio",
        quote=first,
        value_text="4.5x",
        schedule=[
            dict(chunk_id="c", quote=first, value_text="4.5x", applies="through December"),
            dict(chunk_id="c", quote=second, value_text="3.5x", applies="after December"),
        ],
    )
    apply_corrections(result, chunks, [change, schedule])
    assert all(t.status == "found" and all(e.verified for e in t.evidence) for t in result.terms)
    schedule.schedule[1].applies = "invented date"
    with pytest.raises(ValueError, match="period"):
        apply_corrections(result, chunks, [schedule])
