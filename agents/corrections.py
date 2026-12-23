"""Reapply signed-off source selections to a fresh extraction of the same agreement."""

from pydantic import BaseModel, ConfigDict, Field

from agents.extraction import build_terms
from agents.verification import verify_terms
from backend.domain.extraction_io import ModelEvidence, ModelStep, ModelTerm
from backend.domain.taxonomy import TERMS_BY_KEY


class StepEvidence(BaseModel):
    chunk_id: str
    quote: str = Field(min_length=15, max_length=300)
    value_text: str = Field(min_length=1)
    applies: str = Field(min_length=1)


class Correction(BaseModel):
    schedule: list[StepEvidence] = Field(default_factory=list, max_length=40)
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str
    chunk_id: str
    quote: str = Field(min_length=15, max_length=300)
    value_text: str = Field(min_length=1, max_length=300)
    reviewer: str = Field(min_length=1, max_length=120)
    justification: str = Field(min_length=1, max_length=1000)


def apply_corrections(extraction, chunks, changes):
    by_id = {c.chunk_id: c for c in chunks}
    terms = {t.key: t for t in extraction.terms}
    for change in changes:
        spec = TERMS_BY_KEY.get(change.key)
        source = by_id.get(change.chunk_id)
        if not spec or change.key not in terms:
            raise ValueError("Select an existing scalar term without a schedule.")
        if not source or change.quote not in source.text or change.value_text not in change.quote:
            raise ValueError("The correction must quote the cited source and contain the replacement value.")
        answer = ModelTerm(
            key=change.key,
            status="found",
            value_text=change.value_text,
            evidence=[ModelEvidence(chunk_id=change.chunk_id, quote=change.quote)],
        )
        if terms[change.key].schedule and not change.schedule:
            raise ValueError("Provide all schedule steps.")
        if change.schedule:
            if not spec.schedule_allowed or change.schedule[0].value_text != change.value_text:
                raise ValueError("The first schedule step must match the primary value.")
            answer.evidence = []
            answer.schedule = []
            for step in change.schedule:
                chunk = by_id.get(step.chunk_id)
                if (
                    not chunk
                    or step.quote not in chunk.text
                    or step.value_text not in step.quote
                    or not step.applies.strip()
                    or step.applies not in step.quote
                ):
                    raise ValueError("Each period and value must appear in its source quote.")
                answer.evidence.append(
                    ModelEvidence(chunk_id=step.chunk_id, quote=step.quote, value_text=step.value_text)
                )
                answer.schedule.append(ModelStep(value_text=step.value_text, applies=step.applies))
        candidates = build_terms([answer], [spec], by_id)
        checked, failures = verify_terms(candidates, chunks, 1, 1)
        if failures or not checked[0].evidence[0].value_in_quote:
            raise ValueError("The corrected term failed independent verification.")
        terms[change.key] = checked[0]
        extraction.unverified = [key for key in extraction.unverified if key != spec.term_id]
    extraction.terms = list(terms.values())
