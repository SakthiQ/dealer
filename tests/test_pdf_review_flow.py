"""Exercise persisted review and revision paths using a real synthetic PDF."""

import json

import pymupdf
import pytest

from agents.corrections import Correction
from agents.ingestion import ingest
from agents.risk_summary import Proposal
from backend.config import DEFAULT_POLICY
from backend.domain.extraction_io import EvidenceOutput, ExtractionOutput, ModelTerm
from backend.domain.taxonomy import TERMS_BY_KEY
from backend.orchestration.review import review_document


def test_pdf_review_pause_correct_resume(tmp_path):
    pdf = tmp_path / "test-agreement.pdf"
    clause = "Quarterly statements must be submitted within 60 days."
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((48, 60), clause)
        for line in range(12):
            page.insert_text(
                (48, 80 + 18 * line), f"Synthetic credit agreement testing clause number {line + 1}."
            )
        document.save(pdf)
    chunk = next(c for c in ingest(pdf).chunks if clause in c.text)
    calls = []

    class FixtureModel:
        def invoke(self, prompt, schema, *, purpose):
            calls.append(purpose)
            if schema is ExtractionOutput:
                return schema(
                    terms=[
                        ModelTerm(key=key, status="missing")
                        for key, spec in TERMS_BY_KEY.items()
                        if spec.group == purpose.split(".")[1]
                    ]
                )
            if schema is EvidenceOutput:
                return schema(result="absent")
            assert schema is Proposal
            return schema(risks=[], recommendation="approve")

    def review(**kwargs):
        path = review_document(
            pdf,
            DEFAULT_POLICY,
            tmp_path / "runs",
            FixtureModel(),
            model="fixture",
            engine="python",
            scope="full",
            pause=True,
            **kwargs,
        )
        return path, json.loads(path.read_text(encoding="utf-8"))

    prior_path, prior = review()
    assert prior["status"] == "paused"
    assert len(prior["rule_results"]) == 12
    change = Correction(
        key="reporting_days_quarterly",
        chunk_id=chunk.chunk_id,
        quote=clause,
        value_text="60 days",
        reviewer="Fixture reviewer",
        justification="Confirmed the deadline on page one.",
    )
    _, child = review(previous=prior_path, correction=change)
    assert child["status"] == "paused"
    assert child["parent_run_id"] == prior["run_id"]
    count = len(calls)
    _, finished = review(
        thread_id=child["run_id"],
        acknowledge="Fixture reviewer",
        previous=prior_path,
        correction=change,
    )
    assert finished["status"] == "complete"
    assert len(calls) == count
    assert finished["acknowledged_by"] == "Fixture reviewer"
    finding = next(item for item in finished["rule_results"] if item["rule_id"] == "CR-08")
    assert finding["verdict"] == "fail" and finding["evidence"][0]["page"] == 1
    assert json.loads(prior_path.read_text(encoding="utf-8")) == prior

    with pytest.raises(ValueError, match="must quote"):
        review(previous=prior_path, correction=change.model_copy(update={"value_text": "30 days"}))
