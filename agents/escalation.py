"""A6. Prioritize policy exceptions and unresolved evidence."""

from backend.domain.models import REASON_TIER, Escalation


def escalate(findings, risks, gaps, errors):
    queue = []

    def add(code, target, description, evidence):
        queue.append(
            Escalation(
                escalation_id=f"E-{len(queue) + 1}",
                tier=REASON_TIER[code],
                reason_code=code,
                target_ref=target,
                summary=description,
                evidence=evidence,
            )
        )

    for finding in findings:
        if finding.verdict == "pass":
            continue
        code = "UNVERIFIED_EVIDENCE"
        if "AGENT_FAILURE" in finding.reason_codes:
            code = "AGENT_FAILURE"
        elif finding.verdict == "fail":
            code = (
                "HIGH_RISK"
                if any(finding.rule_id in r.related_rules and r.score >= 10 for r in risks)
                else "POLICY_FAILURE"
            )
        elif "citation_mismatch" in finding.gates_failed:
            code = "CITATION_MISMATCH"
        elif "second_read_disagreed" in finding.gates_failed:
            code = "CONFLICT"
        elif "unclear" in finding.gates_failed:
            code = "LOW_CONFIDENCE"
        add(code, finding.rule_id, finding.rationale, finding.evidence)
    for risk in risks:
        if risk.source == "model_identified":
            add(
                "HIGH_RISK" if risk.score >= 10 else "LOW_CONFIDENCE", risk.risk_id, risk.title, risk.evidence
            )
    for gap in gaps:
        if gap.kind == "conflicting":
            add("CONFLICT", gap.term_id, gap.description, gap.evidence)
    if any(e.get("node") == "risk_summary" for e in errors):
        add("AGENT_FAILURE", "risk_summary", "Check the incomplete risk analysis.", [])
    return sorted(queue, key=lambda e: e.tier)
