"""A7. Validate the review before publishing the JSON record."""

from agents.semantic import scan_document
from backend.domain.normalize import normalize_text_for_match


def assemble(policy, doc, findings, risks, gaps, summary, queue, errors):
    if [f.rule_id for f in findings] != [rule.id for rule in policy.rules]:
        raise ValueError("Missing, misordered or duplicated rule results")
    chunks = {c.chunk_id: c for c in doc.chunks}
    for item in [*findings, *risks, *gaps, *queue]:
        for ref in item.evidence:
            source = chunks.get(ref.chunk_id)
            if (
                not source
                or source.page != ref.page
                or not ref.verified
                or normalize_text_for_match(ref.quote) not in normalize_text_for_match(source.text)
            ):
                raise ValueError("Invalid report citation")
    for finding, rule in zip(findings, policy.rules, strict=True):
        if finding.absence is not None:
            if (
                finding.verdict != "fail"
                or scan_document(rule, doc, finding.absence.sections_searched) != finding.absence
            ):
                raise ValueError("Invalid absence evidence")
        elif finding.verdict != "needs_human_review" and not finding.evidence:
            raise ValueError("Uncited automatic verdict")
    return {
        "status": "partial" if errors else "complete",
        "errors": errors,
        "summary": summary.compliance_tally,
        "executive_summary": summary.model_dump(),
        "risk_register": [
            {**r.model_dump(), "rule_id": r.related_rules[0] if r.related_rules else None} for r in risks
        ],
        "gaps": [g.model_dump() for g in gaps],
        "review_queue": [
            {
                **e.model_dump(),
                "reason": e.summary,
                "rule_id": e.target_ref if e.target_ref.startswith("CR-") else None,
            }
            for e in queue
        ],
    }
