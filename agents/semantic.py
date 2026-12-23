"""Semantic clause review with bounded evidence recovery and independent citation checks."""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from agents.compliance import required_terms
from agents.extraction import ExtractionAgent
from agents.verification import verify_terms
from backend.domain.models import AbsenceEvidence, AgentMessage, Evidence, ExtractedTerm, RuleResult
from backend.domain.taxonomy import TERMS_BY_KEY
from backend.prompts import load_prompt


def source_quotes(text):
    """Partition a selected source into exact, displayable spans without truncation."""
    text = text.strip()
    while len(text) > 300:
        stop = min(300, len(text) - 20)
        split = text.rfind(" ", 150, stop + 1)
        stop = split if split > 0 else stop
        yield text[:stop].rstrip()
        text = text[stop:].lstrip()
    yield text


class Judgment(BaseModel):
    answer: Literal["meets", "does_not_meet", "unclear"]
    source_ids: list[str]
    rationale: str = Field(min_length=1, max_length=1000)


def usable(term):
    if not term or term.status != "found" or not term.evidence:
        return False
    clause = TERMS_BY_KEY[term.key].type == "clause"
    return all(ev.verified and (clause or ev.value_in_quote) for ev in term.evidence)


def absence_scan(rule, doc, reply):
    """A missing extraction alone cannot establish a policy failure."""
    if (
        rule.type != "presence"
        or doc.unreadable_pages
        or not doc.chunks
        or not reply.get("confirmed_absent")
        or reply.get("result") != "absent"
        or reply.get("terms")
        or not any(s.strip() for s in reply.get("sections_searched", []))
    ):
        return None
    return scan_document(rule, doc, reply["sections_searched"])


def scan_document(rule, doc, sections):
    """Recompute coverage from the source, including during final assembly."""
    if rule.type != "presence" or not rule.absence_keywords or not doc.chunks or doc.unreadable_pages:
        return None
    if {c.page for c in doc.chunks if c.text.strip()} != set(range(1, doc.pages + 1)):
        return None
    labels = " ".join(sections).casefold()
    if not any(
        c.chunk_id.casefold() in labels
        or (c.section_title and len(c.section_title) >= 5 and c.section_title.casefold() in labels)
        or (c.section and re.search(rf"\bsection\s+{re.escape(c.section)}(?![\d.])", labels))
        for c in doc.chunks
    ):
        return None

    def compact(text):
        return re.sub(r"[\W_]+", "", text.casefold())

    corpus = compact(doc.full_text + "\n" + "\n".join(c.text for c in doc.chunks))
    if any(compact(word) in corpus for word in rule.absence_keywords):
        return None
    return AbsenceEvidence(
        chunks_scanned=len(doc.chunks),
        keywords_scanned=rule.absence_keywords,
        sections_searched=sections,
    )


def semantic_rule(rule, doc, extraction, llm):
    terms = {t.key: t for t in extraction.terms}
    refs = []

    def outcome(verdict, reason, gate=None):
        return RuleResult(
            rule_id=rule.id,
            rule_type=rule.type,
            method=rule.check,
            required_terms=required_terms(rule),
            verdict=verdict,
            rationale=reason,
            evidence=refs,
            gates_failed=[gate] if gate else [],
        )

    review = "needs_human_review"
    if doc.unreadable_pages:
        return outcome(review, "Document contains unreadable pages.", "coverage")
    if rule.applies_if:
        borrower = terms.get("borrower_type")
        if rule.applies_if != "borrower_type == 'spv'" or not usable(borrower):
            return outcome(review, "Confirm whether the SPV condition applies.", "applicability")
        if borrower.normalized_value == "operating_company":
            refs.extend(borrower.evidence)
            return outcome("pass", "Not applicable to the verified operating company.")
        if borrower.normalized_value != "spv":
            return outcome(review, "Borrower classification is unclear.", "applicability")

    keys = required_terms(rule)
    missing = [k for k in keys if k not in terms or terms[k].status == "missing"]
    if missing:
        request = AgentMessage(
            msg_id=f"request-{rule.id}",
            kind="EvidenceRequest",
            sender="compliance",
            recipient="extraction",
            subject_ref=rule.id,
            payload={"rule_id": rule.id, "need": missing},
        )
        extraction.messages.append(request)
        reply = ExtractionAgent(llm, doc.chunks).answer_evidence(request, rule.title, rule.criteria)
        extraction.messages.append(reply)
        if all(
            k in terms
            and terms[k].status == "missing"
            and not terms[k].evidence
            and terms[k].term_id not in extraction.unverified
            for k in keys
        ):
            absence = absence_scan(rule, doc, reply.payload)
            if absence:
                if rule.applies_if:
                    refs.extend(terms["borrower_type"].evidence)
                result = outcome(
                    "fail",
                    "Full-document evidence search found no required provision. "
                    "No configured absence keywords matched.",
                )
                result.absence = absence
                return result
        if rule.check == "deterministic":
            return outcome(review, "Absence could not be confirmed.", "absence_unconfirmed")
        candidates = [ExtractedTerm.model_validate(t) for t in reply.payload["terms"]]
        checked, rejected = verify_terms(candidates, doc.chunks, 1, len(extraction.messages) + 1)
        if rejected:
            extraction.messages.extend(rejected)
            return outcome(review, "Additional evidence failed verification.", "citation_mismatch")
        for candidate in checked:
            terms[candidate.key] = candidate
        extraction.terms = list(terms.values())

    if any(not usable(terms.get(k)) or terms[k].term_id in extraction.unverified for k in rule.requires):
        return outcome(review, "Required evidence is missing, conflicting or unverified.", "evidence")
    chunks = {c.chunk_id: c for c in doc.chunks}
    groups = [{ev.chunk_id for ev in terms[k].evidence} for k in rule.requires]
    primary = set.union(*groups)
    selected = primary.copy()
    parents = {}
    # A lettered item can inherit its legal effect from the section introduction.
    for cid in tuple(selected):
        source = chunks[cid]
        if source.clause and source.section:
            introductions = [
                c
                for c in doc.chunks
                if c.section == source.section
                and not c.clause
                and c.span[0] < source.span[0]
                and c.text.rstrip().endswith(":")
            ]
            if len(introductions) == 1:
                parents[cid] = introductions[0].chunk_id
                selected.add(parents[cid])
    # A capitalized term can narrow a trigger to a different loan or a threshold.
    for c in doc.chunks:
        definition = re.match(r'^["“]([^"”]{3,80})["”]\s+means\b', c.text.strip(), re.I)
        if definition and " " in definition[1] and any(definition[1] in chunks[cid].text for cid in primary):
            selected.add(c.chunk_id)
    ids = sorted(selected)
    _, template = load_prompt("compliance.judge")
    template = template.replace("{{rule_id}}", rule.id).replace("{{title}}", rule.title)
    template = template.replace("{{criteria}}", rule.criteria or "")
    readings = []
    for index, order in enumerate((ids, ids[::-1]), 1):
        data = [
            {
                "id": cid,
                "text": chunks[cid].text,
                "introduced_by": parents.get(cid),
                "governing_text": chunks[parents[cid]].text if cid in parents else None,
                "required_for": [k for k, group in zip(rule.requires, groups, strict=True) if cid in group],
            }
            for cid in order
        ]
        prompt = template.replace(
            "{{for each evidence item: [[chunk_id]] quote, plus the full text of that chunk}}",
            json.dumps(data, ensure_ascii=False),
        )
        read = llm.invoke(prompt, Judgment, purpose=f"judge.{rule.id}.{index}")
        if read.answer == "unclear":
            return outcome(review, "The clause interpretation is unclear.", "unclear")
        cited = set(read.source_ids)
        if not cited <= selected:
            return outcome(review, "Unknown judgment source ID.", "citation_mismatch")
        # The introductory words control the effect of the selected list item.
        cited.update(parents[cid] for cid in read.source_ids if cid in parents)
        for cid in sorted(cited):
            chunk = chunks[cid]
            for quote in source_quotes(chunk.text):
                matching = [key for key, c in chunks.items() if quote in c.text]
                if len(quote) < 15 or matching != [cid]:
                    return outcome(review, "Ambiguous or incomplete source span.", "citation_mismatch")
                ev = Evidence(
                    chunk_id=cid,
                    citation_status="verified",
                    candidate_chunks=matching,
                    page=chunk.page,
                    section=chunk.section,
                    clause=chunk.clause,
                    quote=quote,
                    verified=True,
                )
                if ev not in refs:
                    refs.append(ev)
        if not all(group & cited for group in groups):
            return outcome(review, "The judgment does not cite all required terms.", "citation_coverage")
        readings.append(read)
    if readings[0].answer != readings[1].answer:
        return outcome(review, "The two readings disagree.", "second_read_disagreed")
    return outcome("pass" if readings[0].answer == "meets" else "fail", readings[0].rationale)


def complete_review(policy, doc, extraction, llm, findings):
    by_id = {f.rule_id: f for f in findings}
    errors = []
    for rule in policy.rules:
        check_absence = (
            rule.id == "CR-09"
            and by_id[rule.id].verdict == "needs_human_review"
            and all(
                any(t.key == k and t.status == "missing" for t in extraction.terms)
                for k in required_terms(rule)
            )
        )
        if rule.check == "llm" or check_absence:
            try:
                by_id[rule.id] = semantic_rule(rule, doc, extraction, llm)
            except Exception as exc:
                errors.append({"rule_id": rule.id, "error_type": type(exc).__name__})
                by_id[rule.id] = RuleResult(
                    rule_id=rule.id,
                    rule_type=rule.type,
                    method=rule.check,
                    verdict="needs_human_review",
                    required_terms=required_terms(rule),
                    rationale="Semantic evaluation failed. Review the source manually.",
                    gates_failed=["agent_failure"],
                    reason_codes=["AGENT_FAILURE"],
                )
    findings[:] = [by_id[r.id] for r in policy.rules]
    return errors
