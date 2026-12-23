"""A3 Evidence Verification: deterministic, no model (PDR section 8, point 4).

For every piece of evidence it proves two things: the quote is word for word in the cited chunk,
and the value as written is in the quote and converts to the value A2 reported.
It resolves unique exact citations across the document. A failure becomes a typed
 `RetryRequest` back to A2, with the closest real text when
there is one (fuzzy matching is used for that suggestion only, never to pass a quote).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from backend.domain.models import (
    MIN_QUOTE_CHARS,
    AgentMessage,
    Chunk,
    Evidence,
    ExtractedTerm,
)
from backend.domain.money import parse_money
from backend.domain.normalize import exact_numeric_readings, normalize, normalize_text_for_match
from backend.domain.taxonomy import TERMS_BY_KEY

_HEADING = re.compile(r"(\$[\d,]+(?:\.\d+)?) (?:senior |secured |term )*loan", re.I)
CLOSEST_MIN_SCORE = 60.0  # below this the "closest text" is noise and is not offered


@dataclass
class EvidenceCheck:
    reason: str | None  # None = passed
    closest_text: str | None = None


def _closest(quote: str, chunk_texts: list[str]) -> str | None:
    best, best_score = None, 0.0
    for text in chunk_texts:
        al = fuzz.partial_ratio_alignment(quote, text)
        if al and al.score > best_score:
            best, best_score = text[al.dest_start : al.dest_end], al.score
    return best if best and best_score >= CLOSEST_MIN_SCORE else None


def check_evidence(
    term: ExtractedTerm, ev: Evidence, chunks: dict[str, Chunk], norm_text: dict[str, str]
) -> tuple[Evidence, EvidenceCheck]:
    """Return the evidence with its flags set, and what (if anything) is wrong with it."""
    quote = normalize_text_for_match(ev.quote)
    ev = ev.model_copy(update={"verified": False, "value_in_quote": False})
    spec = TERMS_BY_KEY[term.key]
    cited = norm_text.get(ev.chunk_id)

    hits = [cid for cid, text in norm_text.items() if quote and quote in text]
    ev.candidate_chunks = hits
    ev.citation_status = "not_found"
    if spec.type == "clause" and len(quote) < MIN_QUOTE_CHARS:
        ev.citation_status = "unsupported"
        return ev, EvidenceCheck("quote_too_short")
    if len(hits) > 1:
        ev.citation_status = "ambiguous"
        return ev, EvidenceCheck("ambiguous_quote")
    if hits and term.status == "found" and not ev.value_text and not term.derived:
        if term.key == "borrower_type" and term.value_text == term.normalized_value == "operating_company":
            # Only bind the enum to an affirmative statement about the borrower.
            subject = re.search(
                r"\bthe borrower is [^.;!?]{1,180}?\b(?:and|which|that) is an (operating company)\b",
                quote,
                re.I,
            )
            if subject and not re.search(
                r"\b(?:not|spv|special[- ]purpose|affiliate|subsidiary|parent|lender)\b", quote, re.I
            ):
                ev.value_text = subject[1]
        if term.key == "tenor_months" and term.value_text:
            # An extraction quote can end mid-sentence at the model's length limit.
            source_text = norm_text[hits[0]]
            duration = re.search(
                r"\bthe term of the loan is (?:therefore )?([a-z-]+ \(\d+\) (?:years?|months?))\.",
                source_text,
                re.I,
            )
            if (
                duration
                and duration.start() >= source_text.index(quote)
                and source_text.index(quote) + len(quote) > duration.start(1)
            ):
                readings = exact_numeric_readings(spec, duration[1])
                claimed_values = exact_numeric_readings(spec, term.value_text)
                if readings and claimed_values and set(readings + claimed_values) == {term.normalized_value}:
                    ev.quote = quote = duration[0]
                    ev.value_text = duration[1]
                    hits = [cid for cid, text in norm_text.items() if quote in text]
                    ev.candidate_chunks = hits
                    if len(hits) != 1:
                        ev.citation_status = "ambiguous"
                        return ev, EvidenceCheck("ambiguous_quote")
    if cited is None or not quote or quote not in cited:
        if not hits:
            return ev, EvidenceCheck("quote_not_in_chunk", _closest(quote, list(norm_text.values())))
        source = chunks[hits[0]]
        ev.found_in_chunk = source.chunk_id
        raw = ev.value_text or term.value_text
        if (
            raw
            and not term.derived
            and spec.type != "clause"
            and normalize_text_for_match(raw).lower() not in quote.lower()
        ):
            ev.citation_status = "unsupported"
            return ev, EvidenceCheck("quote_in_other_chunk", norm_text[source.chunk_id])
        ev.claimed_chunk_id = ev.chunk_id
        ev.chunk_id = source.chunk_id
        ev.page = source.page
        ev.section = f"{source.section} {source.section_title or ''}".strip() if source.section else None
        ev.clause = source.clause
    ev.citation_status = "corrected" if ev.claimed_chunk_id is not None else "verified"
    if term.key == "loan_amount" and ev.page == 1 and _HEADING.fullmatch(norm_text[ev.chunk_id]):
        ev.citation_status = "unsupported"
        return ev, EvidenceCheck("cover_heading")
    if term.key == "collateral_value" and re.search(
        r"\b(?:not less than|at least|minimum|no less than)\b", norm_text[ev.chunk_id], re.I
    ):
        ev.citation_status = "unsupported"
        return ev, EvidenceCheck("minimum_appraisal")
    needs_value = not term.derived and spec.type != "clause"
    value_text = ev.value_text or term.value_text
    if needs_value and term.status in ("found", "conflicting"):
        if not value_text or normalize_text_for_match(value_text).lower() not in quote.lower():
            return ev, EvidenceCheck("value_not_in_quote")
        ev.value_in_quote = True
        n = normalize(spec, value_text)
        claimed = term.normalized_value if term.status == "found" and not term.schedule else n.value
        if not n.consistent or n.value != claimed:
            ev.value_in_quote = False
            return ev, EvidenceCheck("value_mismatch")
    else:
        if len(quote) < MIN_QUOTE_CHARS:
            return ev, EvidenceCheck("quote_too_short")
        ev.value_in_quote = bool(value_text and value_text.lower() in quote.lower())
    ev.verified = True
    return ev, EvidenceCheck(None)


def _supplemental(term: ExtractedTerm, ev: Evidence, reason: str, chunks: dict[str, Chunk]) -> bool:
    """Set aside only identifiable supplemental references alongside a verified primary quote."""
    if term.status != "found" or len(ev.candidate_chunks) != 1 or not term.value_text:
        return False
    if term.key in {"effective_date", "maturity_date"}:
        if reason not in {"value_not_in_quote", "quote_in_other_chunk"} or ev.value_text:
            return False
        text = normalize_text_for_match(chunks[ev.candidate_chunks[0]].text)
        if term.key == "maturity_date":
            return bool(re.fullmatch(r'"?Maturity Date"? has the meaning given in Section [\d.]+\.', text))
        # Only references to an already defined date. Never discard an alternative definition.
        if re.search(r"\b(?:means|instead|deemed|changed|amended|extended|postponed)\b", text, re.I):
            return False
        if not re.search(r"\b(?:on|after|of) the Effective Date\b", text):
            return False
        remaining = re.sub(
            r"(?:Commitment terminates at \d+:\d+ [ap]\.m\. on|anniversary of the Effective Date, being)"
            r" [A-Za-z]+ \d{1,2}, \d{4}\b",
            "",
            text,
        )
        return not re.search(r"\b\d{4}\b|\d+[/\-]\d+|Effective Date (?:is|shall|will)\b", remaining, re.I)
    amount = parse_money(term.value_text)
    if not amount:
        return False
    source = chunks[ev.candidate_chunks[0]]
    if term.key == "collateral_value" and reason == "minimum_appraisal":
        if ev.value_text and parse_money(ev.value_text) != amount:
            return False
        return bool(
            re.search(
                r"\b(?:not less than|at least|no less than)\s+"
                + re.escape(term.value_text)
                + r"(?![\w,]|\.\d)",
                normalize_text_for_match(ev.quote),
                re.I,
            )
        )
    if term.key == "loan_amount" and reason in {
        "quote_in_other_chunk",
        "value_not_in_quote",
        "cover_heading",
    }:
        heading = normalize_text_for_match(source.text)
        match = _HEADING.fullmatch(heading)
        return bool(
            source.page == 1
            and match
            and (not ev.value_text or ev.value_text == match[1] or parse_money(ev.value_text) == amount)
            and match[1] in term.value_text
            and heading == normalize_text_for_match(ev.quote)
            and parse_money("USD " + match[1][1:]) == amount
        )
    return False


def verify_terms(
    terms: list[ExtractedTerm], chunks: list[Chunk], check_pass: int, next_msg: int
) -> tuple[list[ExtractedTerm], list[AgentMessage]]:
    """Check every term. Returns the terms with evidence flags set, and one RetryRequest per failing term."""
    by_id = {c.chunk_id: c for c in chunks}
    norm_text = {c.chunk_id: normalize_text_for_match(c.text) for c in chunks}
    out: list[ExtractedTerm] = []
    messages: list[AgentMessage] = []
    for term in terms:
        checked: list[Evidence] = []
        first_bad: tuple[Evidence | None, EvidenceCheck] | None = None
        failures = []
        for ev in term.evidence:
            new_ev, res = check_evidence(term, ev, by_id, norm_text)
            if res.reason:
                new_ev.verified = False
                if new_ev.citation_status in {"corrected", "verified"}:
                    new_ev.citation_status = "unsupported"
            checked.append(new_ev)
            if res.reason:
                failures.append((new_ev, res))
        excluded = list(term.excluded_evidence)
        if any(e.verified and e.value_in_quote for e in checked):
            for ev, res in failures:
                if res.reason and _supplemental(term, ev, res.reason, by_id):
                    checked.remove(ev)
                    excluded.append(ev)
                elif first_bad is None:
                    first_bad = (ev, res)
        elif failures:
            first_bad = failures[0]
        if not checked and term.status == "found":
            first_bad = (None, EvidenceCheck("missing_evidence"))
        out.append(term.model_copy(update={"evidence": checked, "excluded_evidence": excluded}))
        # a term A2 says is missing has nothing to prove; a failing "TBD" quote is only flagged
        if first_bad and term.status != "missing":
            ev, res = first_bad
            messages.append(
                AgentMessage(
                    msg_id=f"M-{next_msg + len(messages):02d}",
                    kind="RetryRequest",
                    sender="verification",
                    recipient="extraction",
                    subject_ref=term.term_id,
                    payload={
                        "check_pass": check_pass,
                        "reason": res.reason,
                        "previous_value_text": (ev.value_text if ev else None) or term.value_text,
                        "previous_quote": ev.quote if ev else None,
                        "closest_text": res.closest_text,
                    },
                )
            )
    return out, messages


def term_is_verified(term: ExtractedTerm) -> bool:
    """True when every piece of evidence passed (a term with no evidence has nothing to prove)."""
    if term.status == "found" and not term.evidence:
        return False
    return all(e.verified and (e.value_in_quote or term.derived or not e.value_text) for e in term.evidence)
