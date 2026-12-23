from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest
from typer.testing import CliRunner

from agents.ingestion import ingest
from backend.cli import app
from backend.domain.extraction_io import ExtractionOutput, ModelEvidence, ModelTerm
from backend.domain.money import Money, parse_money


@pytest.mark.parametrize(
    ("loan", "collateral", "expected"),
    [
        ("INR 75 lakh", "INR 1 crore", "pass"),
        ("INR 80 lakh", "INR 1 crore", "fail"),
        ("INR 75,00,000.01", "INR 1 crore", "fail"),
        ("INR 75 lakh", None, "needs_human_review"),
        ("INR 75 lakh", "INR 0", "needs_human_review"),
        ("USD 75", "INR 100", "needs_human_review"),
        ("INR 75 lakh", "INR 1 crore", "needs_human_review:bad_quote"),
        ("INR 75 lakh", "INR 1 crore", "needs_human_review:conflicting"),
        ("INR 75 lakh", "INR 1 crore", "needs_human_review:blank_page"),
    ],
)
@pytest.mark.parametrize("engine", ["python", "rust"])
def test_cli_writes_traceable_review(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    loan: str,
    collateral: str | None,
    expected: str,
    engine: str,
) -> None:
    if engine == "rust":
        pytest.importorskip("dealer_engine")
    verdict, _, variant = expected.partition(":")
    path = tmp_path / "fixture.pdf"
    loan_quote = f"The principal amount of this Facility is {loan}."
    collateral_quote = f"The appraised value of the Collateral is {collateral}."
    other_quote = "The second appraisal values the same Collateral at INR 90 lakh."
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        lines = ["Section 1.1 Loan", loan_quote, "Section 1.2 Security"]
        if collateral:
            lines.append(collateral_quote)
        if variant == "conflicting":
            lines.append(other_quote)
        lines.extend(["The parties executed this synthetic sample to test the review workflow."] * 11)
        page.insert_text((50, 70), "\n".join(lines), fontsize=10)
        if variant == "blank_page":
            pdf.new_page()
        pdf.save(path)

    chunks = ingest(path).chunks

    def evidence(actual: str, response: str | None = None, value: str | None = None) -> ModelEvidence:
        chunk = next(c for c in chunks if actual in c.text)
        return ModelEvidence(chunk_id=chunk.chunk_id, quote=response or actual, value_text=value)

    loan_term = ModelTerm(key="loan_amount", status="found", value_text=loan, evidence=[evidence(loan_quote)])
    collateral_term = ModelTerm(key="collateral_value", status="missing")
    if collateral:
        response = "The valuation is fabricated." if variant == "bad_quote" else collateral_quote
        refs = [evidence(collateral_quote, response)]
        if variant == "conflicting":
            refs.append(evidence(other_quote, value="INR 90 lakh"))
        collateral_term = ModelTerm(
            key="collateral_value", status="found", value_text=collateral, evidence=refs
        )

    class FixtureGemini:
        model = "fixture-gemini"

        def __init__(self, _settings: object, _meter=None) -> None:
            pass

        def invoke(self, _prompt: str, schema: type[ExtractionOutput], *, purpose: str) -> ExtractionOutput:
            terms = [loan_term] if purpose == "extract.G1" else [collateral_term]
            return schema(terms=terms)

    monkeypatch.setenv("GEMINI_API_KEY", "offline-fixture")
    monkeypatch.setenv("DEAL_PROVIDER", "gemini")
    monkeypatch.setattr("backend.infrastructure.llm.GeminiLLM", FixtureGemini)
    out_dir = tmp_path / "runs"
    run = CliRunner().invoke(
        app, ["review", str(path), "--out-dir", str(out_dir), "--scope", "cr01", "--engine", engine]
    )
    assert run.exit_code == 0, (run.output, run.exception)
    (report_path,) = out_dir.glob("*.json")
    report = json.loads(report_path.read_text(encoding="utf8"))
    assert report["engine"] == engine
    assert report["result"]["verdict"] == verdict
    assert report["document"]["pages"] == (2 if variant == "blank_page" else 1)
    assert report["policy"]["version"] == "1.0"
    assert len(report["document"]["sha256"]) == 64
    assert report["cited_chunks"]
    if verdict in {"pass", "fail"}:
        assert report["result"]["loan_minor"] == parse_money(loan).minor
        assert all(ev["verified"] for term in report["terms"] for ev in term["evidence"])
    if loan == "INR 75,00,000.01":
        assert report["result"]["actual_percent"] == "75.00"
    if variant == "bad_quote":
        assert report["retries_used"] == 2


def test_money_exact_units_and_unsupported_inputs() -> None:
    assert parse_money("INR 75,00,000.01") == Money(750000001, "INR")
    assert parse_money("Eight Million Dollars ($8,000,000)") == Money(800000000, "USD")
    assert parse_money("Eight Million Dollars ($7,000,000)") is None
    assert parse_money("CAD 100") is None
    assert parse_money("USD 0.001") is None
