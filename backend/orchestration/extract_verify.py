"""The first bounded loop (architecture 5.8): A2 extracts, A3 verifies, A3 sends bad terms back.

At most MAX_EXTRACTION_RETRIES retries, each for only the terms that failed. What still fails after
that is kept, flagged unverified, and left for A4 and A6 to escalate. Day 3 puts the same steps
into LangGraph nodes; the logic here is the logic they call.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agents.extraction import ExtractionAgent, derive_tenor
from agents.verification import term_is_verified, verify_terms
from backend.domain.models import AgentMessage, Chunk, ExtractedTerm
from backend.domain.state import MAX_EXTRACTION_RETRIES
from backend.domain.taxonomy import GROUP_NAMES
from backend.infrastructure.llm import StructuredLLM


@dataclass
class ExtractVerifyResult:
    terms: list[ExtractedTerm]
    messages: list[AgentMessage] = field(default_factory=list)
    retries_used: int = 0
    unverified: list[str] = field(default_factory=list)  # term IDs still failing after the last pass


def extract_and_verify(
    llm: StructuredLLM, chunks: list[Chunk], *, keys: tuple[str, ...] | None = None
) -> ExtractVerifyResult:
    agent = ExtractionAgent(llm, chunks)
    terms = (
        agent.extract_all()
        if keys is None
        else [term for group in GROUP_NAMES for term in agent.extract_group(group, keys)]
    )
    return verify_with_retries(agent, chunks, terms)


def verify_with_retries(
    agent: ExtractionAgent, chunks: list[Chunk], terms: list[ExtractedTerm]
) -> ExtractVerifyResult:
    messages: list[AgentMessage] = []
    check_pass = 1
    terms, new = verify_terms(terms, chunks, check_pass, len(messages) + 1)
    messages += new
    retries = 0
    while new and retries < MAX_EXTRACTION_RETRIES:
        retries += 1
        redone = {t.term_id: t for t in agent.retry(new)}
        merged = []
        for old in terms:
            candidate = redone.get(old.term_id)
            if candidate is None:
                merged.append(old)
                continue
            history = list(old.attempts)
            if not history or history[-1]["status"] != "missing" or old.status == "missing":
                history.append(old.model_dump(exclude={"attempts"}))
            if candidate.status == "missing" and old.value_text:
                history.append(candidate.model_dump(exclude={"attempts"}))
                candidate = old
            merged.append(candidate.model_copy(update={"attempts": history}))
        terms = derive_tenor(merged)
        check_pass += 1
        terms, new = verify_terms(terms, chunks, check_pass, len(messages) + 1)
        messages += new
    failing = {m.subject_ref for m in new}
    unverified = [
        t.term_id
        for t in terms
        if t.term_id in failing or (t.status != "missing" and not term_is_verified(t))
    ]
    return ExtractVerifyResult(terms, messages, retries, sorted(set(unverified)))
