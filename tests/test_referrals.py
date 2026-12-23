import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.ingestion import ingest
from agents.semantic import absence_scan, semantic_rule
from agents.verification import verify_terms
from backend.domain.models import ScheduleStep
from tests.test_deterministic_review import POLICY, term, verdict

DOC = ingest(Path(__file__).resolve().parents[1] / "samples/normal_northwind/deal.pdf")


@pytest.mark.parametrize("rule_id", ["CR-07", "CR-09", "CR-11"])
def test_absence_requires_confirmation_coverage_and_no_matches(rule_id):
    doc = ingest(Path(__file__).resolve().parents[1] / "samples/edge_harborpoint/deal.pdf")
    rule = next(r for r in POLICY.rules if r.id == rule_id)
    reply = dict(result="absent", confirmed_absent=True, sections_searched=["Section 9.1"])
    proof = absence_scan(rule, doc, reply)
    assert proof and proof.chunks_scanned == len(doc.chunks)
    assert proof.keywords_scanned == rule.absence_keywords
    assert not absence_scan(rule, doc, dict(reply, confirmed_absent=False))
    assert not absence_scan(rule, doc, dict(reply, sections_searched=["Not a real section"]))
    assert not absence_scan(rule, doc, dict(reply, terms=["conflicting term"]))
    edited = SimpleNamespace(
        chunks=doc.chunks, full_text=doc.full_text, pages=doc.pages, unreadable_pages=(1,)
    )
    assert not absence_scan(rule, edited, reply)
    edited.unreadable_pages = ()
    edited.pages += 1
    assert not absence_scan(rule, edited, reply)
    edited.pages -= 1
    edited.full_text += " " + rule.absence_keywords[0].upper().replace("-", "—")
    assert not absence_scan(rule, edited, reply)


def checked(key, raw, value, quote):
    t = term(key, raw, quote=quote)
    t.normalized_value = value
    return verify_terms([t], DOC.chunks, 1, 1)


def test_shared_schedule():
    quote = "First year cap 3.5x; second year cap 3.0x."
    t = term("max_leverage_ratio", "3.5x", quote=quote)
    t.schedule = [
        ScheduleStep(value_text="3.5x", applies="First year"),
        ScheduleStep(value_text="3.0x", applies="second year"),
    ]
    assert verdict("CR-02", t) == "pass"
    t.schedule.reverse()
    t.schedule[0].applies, t.schedule[1].applies = "First year", "second year"
    assert verdict("CR-02", t) == "needs_human_review"
    t.schedule = None
    assert verdict("CR-02", t) == "needs_human_review"


@pytest.mark.parametrize(
    ("base", "exception", "expected"),
    [("3.8x", "3.2x", "pass"), ("4.1x", "3.2x", "fail"), ("3.8x", "4.2x", "fail")],
)
def test_scalar_base_and_scheduled_exception(base, exception, expected):
    quote = (
        f"The Leverage Ratio shall not exceed {base}; provided that after June 2030, "
        f"the Leverage Ratio shall not exceed {exception}."
    )
    entry = term("max_leverage_ratio", base, quote=quote)
    entry.schedule = [ScheduleStep(value_text=exception, applies="after June 2030")]
    assert verdict("CR-02", entry) == expected
    entry.evidence[0].quote = "Draft example: " + quote
    assert verdict("CR-02", entry) == "needs_human_review"
    entry.evidence[0].quote = quote.replace("after June", "before June")
    assert verdict("CR-02", entry) == "needs_human_review"


def test_tenor_truncated_quote():
    quote = next(c.text for c in DOC.chunks if c.section == "4.1" and "five (5) years" in c.text)
    short = quote.split("Maturity. ")[1].split(" (5) years")[0]
    terms, errors = checked("tenor_months", "60 months", 60, short)
    assert not errors and verdict("CR-04", *terms) == "pass"
    assert checked("tenor_months", "48 months", 48, short)[1]


def test_borrower_enum():
    quote = next(c.text for c in DOC.chunks if "is an operating company" in c.text)
    terms, errors = checked(
        "borrower_type", "operating_company", "operating_company", quote.split(" The Lender")[0]
    )
    assert not errors and terms[0].evidence[0].value_text == "operating company"
    assert checked("borrower_type", "spv", "spv", quote.split(" The Lender")[0])[1]


@pytest.mark.parametrize("rule_id", ["CR-07", "CR-10", "CR-06"])
def test_judge_context_and_exact_source(rule_id):
    rule = next(r for r in POLICY.rules if r.id == rule_id)
    sections = {
        "cross_default": ("9.1", "f"),
        "change_of_control": ("9.1", "h"),
        "collateral_description": ("8.1", None),
        "collateral_perfection": ("8.2", None),
    }
    sources = [next(c for c in DOC.chunks if (c.section, c.clause) == sections[k]) for k in rule.requires]
    terms = []
    for k, c in zip(rule.requires, sources, strict=True):
        t = term(k, "present", quote=c.text[:100])
        t.evidence[0].chunk_id = c.chunk_id
        terms.append(t)
    extraction = SimpleNamespace(terms=terms, unverified=[])
    calls = []

    def invoke(prompt, schema, *, purpose):
        calls.append(purpose)
        if rule_id != "CR-06":
            items = json.loads(prompt.split("Evidence from the agreement:\n")[1].split("\n\nAnswer with:")[0])
            by_id = {item["id"]: item for item in items}
            item = by_id[sources[0].chunk_id]
            assert "Each of the following" in item["governing_text"]
            assert item["governing_text"] == by_id[item["introduced_by"]]["text"]
        if rule_id == "CR-07":
            assert "other than the Loan" in prompt
        return schema(
            answer="meets",
            rationale="Synthetic test",
            source_ids=[c.chunk_id for c in sources],
        )

    result = semantic_rule(rule, DOC, extraction, SimpleNamespace(invoke=invoke))
    assert result.verdict == "pass" and len(calls) == 2
    assert {c.chunk_id for c in sources} <= {e.chunk_id for e in result.evidence}
    assert all(
        e.verified and any(e.chunk_id == c.chunk_id and e.quote in c.text for c in DOC.chunks)
        for e in result.evidence
    )
    if rule_id != "CR-06":
        assert any("Each of the following" in e.quote for e in result.evidence)
    duplicate = sources[0].model_copy(update={"chunk_id": "other"})
    ambiguous = SimpleNamespace(chunks=[*DOC.chunks, duplicate], unreadable_pages=[])
    assert (
        semantic_rule(rule, ambiguous, extraction, SimpleNamespace(invoke=invoke)).verdict
        == "needs_human_review"
    )


def test_date_reference_requires_primary_and_preserves_alternative():
    primary = next(c for c in DOC.chunks if '"Effective Date" means' in c.text)
    secondary = next(c for c in DOC.chunks if "Commitment terminates at" in c.text)
    t = term("effective_date", "April 1, 2026", quote=primary.text)
    t.normalized_value = "2026-04-01"
    t.evidence.append(t.evidence[0].model_copy(update={"quote": secondary.text}))
    terms, errors = verify_terms([t], DOC.chunks, 1, 1)
    assert not errors and len(terms[0].excluded_evidence) == 1
    edited = secondary.model_copy(update={"text": "Payment on the Effective Date, April 2, 2026."})
    t.evidence[1].quote = edited.text
    assert verify_terms([t], [primary, edited], 1, 1)[1]
    t.evidence.pop(0)
    assert verify_terms([t], [edited], 1, 1)[1]
