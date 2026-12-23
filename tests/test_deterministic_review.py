from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agents.compliance import review_deterministic
from agents.ingestion import ingest
from backend.cli import app
from backend.config import DEFAULT_POLICY
from backend.domain.extraction_io import ExtractionOutput, ModelEvidence, ModelTerm
from backend.domain.models import Evidence, ExtractedTerm, ScheduleStep
from backend.domain.policy import load_policy
from backend.domain.taxonomy import TERMS_BY_KEY

POLICY = load_policy(DEFAULT_POLICY)


def term(key: str, value: str, *, quote: str | None = None) -> ExtractedTerm:
    spec = TERMS_BY_KEY[key]
    return ExtractedTerm(
        term_id=spec.term_id,
        group=spec.group,
        name=key,
        status="found",
        value_text=value,
        evidence=[
            Evidence(
                chunk_id="p01-para1",
                page=1,
                quote=quote or f"The stated contractual value is {value}.",
                verified=True,
                value_in_quote=True,
            )
        ],
    )


def verdict(rule_id: str, *terms: ExtractedTerm) -> str:
    return next(r.verdict for r in review_deterministic(POLICY, list(terms)) if r.rule_id == rule_id)


@pytest.mark.parametrize(("value", "expected"), [("4.0x", "pass"), ("4.0000000000000000001x", "fail")])
def test_ratio_rules_apply_exact_threshold(value: str, expected: str) -> None:
    assert verdict("CR-02", term("max_leverage_ratio", value)) == expected


def test_schedule_requires_verified_periods_and_checks_every_step() -> None:
    entry = term("max_leverage_ratio", "4.0x", quote="The cap is 4.0x during the first year.")
    entry.schedule = [
        ScheduleStep(value_text="4.0x", applies="during the first year"),
        ScheduleStep(value_text="4.5x", applies="during the second year"),
    ]
    assert verdict("CR-02", entry) == "needs_human_review"
    entry.evidence.append(
        Evidence(
            chunk_id="p02-para1",
            page=2,
            quote="The cap is 4.5x during the second year.",
            verified=True,
            value_in_quote=True,
            value_text="4.5x",
        )
    )
    assert verdict("CR-02", entry) == "fail"


def test_presence_requires_both_governing_law_and_forum() -> None:
    governing = term("governing_law", "New York")
    assert verdict("CR-09", governing) == "needs_human_review"
    assert verdict("CR-09", governing, term("jurisdiction", "New York County courts")) == "pass"


def test_tenor_date_derivation_rejects_overage_by_one_day() -> None:
    start = term("effective_date", "February 29, 2024")
    assert verdict("CR-04", start, term("maturity_date", "February 28, 2031")) == "pass"
    assert verdict("CR-04", start, term("maturity_date", "March 1, 2031")) == "fail"


def test_stated_tenor_cannot_override_conflicting_dates() -> None:
    assert (
        verdict(
            "CR-04",
            term("tenor_months", "7 years"),
            term("effective_date", "February 29, 2024"),
            term("maturity_date", "March 1, 2031"),
        )
        == "needs_human_review"
    )


def test_threshold_requires_complete_value_in_quote() -> None:
    short = term("max_leverage_ratio", "4x", quote="The covenant ceiling is 14x.")
    assert verdict("CR-02", short) == "needs_human_review"
    assert verdict("CR-03", term("min_dscr", "-1.25x")) == "needs_human_review"


def test_defined_benchmark_and_margin_are_both_required() -> None:
    margin = term("margin", "275 basis points")
    assert verdict("CR-05", margin, term("benchmark", "To be agreed")) == "needs_human_review"
    assert verdict("CR-05", margin, term("benchmark", "Term SOFR")) == "pass"


def test_cli_returns_all_seven_deterministic_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = {
        "loan_amount": ("INR 80 lakh", "Loan principal"),
        "collateral_value": ("INR 1 crore", "Collateral appraised value"),
        "max_leverage_ratio": ("4x", "Maximum leverage"),
        "min_dscr": ("1.20x", "Minimum DSCR"),
        "tenor_months": ("7 years", "Tenor"),
        "benchmark": ("Term SOFR", "Interest benchmark"),
        "margin": ("275 basis points", "Applicable margin"),
        "reporting_days_quarterly": ("46 days", "Quarterly reporting due in"),
        "governing_law": ("New York", "Governing law"),
        "jurisdiction": ("New York County courts", "Exclusive jurisdiction"),
    }
    path = tmp_path / "policy-fixture.md"
    lines = {key: f"{label}: {value}." for key, (value, label) in values.items()}
    path.write_text(
        "\n\n".join([*lines.values(), "Synthetic case for integration testing. " * 8]), encoding="utf-8"
    )
    chunks = ingest(path).chunks

    class MockGemini:
        model = "fixture-gemini"

        def __init__(self, _settings: object, _meter=None) -> None:
            pass

        def invoke(self, _prompt: str, schema: type[ExtractionOutput], *, purpose: str) -> ExtractionOutput:
            group = purpose.split(".")[1]
            terms = []
            for key, spec in TERMS_BY_KEY.items():
                if spec.group != group:
                    continue
                if key not in values:
                    terms.append(ModelTerm(key=key, status="missing"))
                    continue
                quote = lines[key]
                chunk_id = next(c.chunk_id for c in chunks if quote in c.text)
                terms.append(
                    ModelTerm(
                        key=key,
                        status="found",
                        value_text=values[key][0],
                        evidence=[ModelEvidence(chunk_id=chunk_id, quote=quote)],
                    )
                )
            return schema(terms=terms)

    monkeypatch.setenv("GEMINI_API_KEY", "offline-test")
    monkeypatch.setenv("DEAL_PROVIDER", "gemini")
    monkeypatch.setattr("backend.infrastructure.llm.GeminiLLM", MockGemini)
    out_dir = tmp_path / "runs"
    response = CliRunner().invoke(app, ["review", str(path), "--out-dir", str(out_dir)])
    assert response.exit_code == 0, (response.output, response.exception)
    (report_path,) = out_dir.glob("*.json")
    record = json.loads(report_path.read_text(encoding="utf-8"))
    assert record["schema_version"] == "deterministic-v1"
    assert record["deferred_rule_ids"] == ["CR-06", "CR-07", "CR-10", "CR-11", "CR-12"]
    assert {r["rule_id"]: r["verdict"] for r in record["rule_results"]} == {
        "CR-01": "fail",
        "CR-02": "pass",
        "CR-03": "fail",
        "CR-04": "pass",
        "CR-05": "pass",
        "CR-08": "fail",
        "CR-09": "pass",
    }
    assert all(r["evidence"] for r in record["rule_results"])
