"""A5. Only the deterministic policy layer can authorize a recommendation."""

import json
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from backend.domain.models import (
    SEVERITY_SCORE,
    ExecutiveSummary,
    FollowUp,
    Gap,
    Recommendation,
    RiskItem,
)
from backend.prompts import load_prompt


class ProposedRisk(BaseModel):
    title: str = Field(min_length=3, max_length=140)
    category: Literal["financial", "legal", "operational", "compliance"]
    description: str = Field(min_length=1, max_length=600)
    severity: int = Field(ge=1, le=5)
    likelihood: int = Field(ge=1, le=5)
    source_ids: list[int] = Field(min_length=1, max_length=5)


class Proposal(BaseModel):
    risks: list[ProposedRisk] = Field(max_length=5)
    recommendation: Recommendation


def summary_prompt(eligible, findings, gaps, risks):
    """Send each verified source once. Keep audit history in the local report."""
    _, template = load_prompt("risk_summary")
    refs = {}
    terms = []
    for term in eligible:
        row = term.model_dump(
            mode="json",
            exclude_none=True,
            include={"term_id", "value_text", "normalized_value", "schedule", "unit"},
        )
        row["sources"] = list(
            dict.fromkeys(refs.setdefault((e.chunk_id, e.quote), len(refs)) for e in term.evidence)
        )
        terms.append(row)
    inputs = {
        "terms": {
            "terms": terms,
            "sources": [{"id": i, "chunk_id": cid, "quote": quote} for (cid, quote), i in refs.items()],
        },
        "rule_results": [
            f.model_dump(mode="json", include={"rule_id", "verdict", "rationale", "required_terms"})
            for f in findings
        ],
        "gaps": [g.model_dump(mode="json") for g in gaps],
        "rule_risks": [r.model_dump(mode="json", exclude={"evidence"}) for r in risks],
    }
    return re.sub(
        r"\{\{(\w+)\}\}",
        lambda match: json.dumps(inputs[match[1]], ensure_ascii=False, separators=(",", ":")),
        template,
    )


def assess(policy, findings, extraction, llm, errors):
    rules = {r.id: r for r in policy.rules}
    tally = dict(Counter(f.verdict for f in findings))
    gaps = [
        Gap(
            gap_id=f"GAP-{t.term_id}",
            kind=t.status,
            term_id=t.term_id,
            description=f"{t.key} is {t.status}.",
            evidence=[e for e in t.evidence if e.verified],
        )
        for t in extraction.terms
        if t.status != "found"
    ]
    risks = []
    for f in findings:
        if f.verdict != "fail":
            continue
        rule = rules[f.rule_id]
        risks.append(
            RiskItem(
                risk_id=f"R-{rule.id}",
                title=rule.title,
                category="financial" if rule.category == "collateral" else rule.category,
                severity=SEVERITY_SCORE[rule.severity_if_fail],
                likelihood=rule.likelihood_if_fail,
                source="rule_fail",
                related_rules=[rule.id],
                evidence=f.evidence,
                description=f.rationale,
            )
        )

    eligible = [
        t
        for t in extraction.terms
        if t.status == "found"
        and t.term_id not in extraction.unverified
        and t.evidence
        and all(e.verified for e in t.evidence)
    ]
    sources = {(e.chunk_id, e.quote): e for t in eligible for e in t.evidence}
    indexed = list(sources.values())
    proposed = None
    if sources:
        prompt = summary_prompt(eligible, findings, gaps, risks)
        try:
            output = llm.invoke(prompt, Proposal, purpose="risk_summary")
            proposed = output.recommendation
            titles = {r.title.casefold() for r in risks}
            for i, item in enumerate(output.risks, 1):
                if item.title.strip().casefold() in titles:
                    continue
                citations = list(dict.fromkeys(item.source_ids))
                if any(key < 0 or key >= len(indexed) for key in citations):
                    errors.append({"node": "risk_summary", "error_type": "unverified_risk_citation"})
                    continue
                titles.add(item.title.strip().casefold())
                risks.append(
                    RiskItem(
                        risk_id=f"R-AI-{i}",
                        source="model_identified",
                        evidence=[indexed[key] for key in citations],
                        **item.model_dump(exclude={"source_ids"}),
                    )
                )
        except Exception as exc:
            errors.append({"node": "risk_summary", "error_type": type(exc).__name__})
    risks.sort(key=lambda r: -r.score)
    reason = None
    if errors or tally.get("needs_human_review") or not proposed:
        reason = "Unresolved evidence or incomplete processing requires review."
    elif tally.get("fail") or risks:
        reason = "A policy failure or additional risk requires a reviewer decision."
    final = "insufficient_information" if reason else proposed
    actions = [
        FollowUp(n=i, action=f"Review {f.rule_id}. {f.rationale}", owner_role="Credit officer")
        for i, f in enumerate((f for f in findings if f.verdict != "pass"), 1)
    ]
    for risk in risks:
        if risk.source == "model_identified":
            actions.append(
                FollowUp(
                    n=len(actions) + 1,
                    action=f"Verify {risk.risk_id}: {risk.title}",
                    owner_role="Credit officer",
                )
            )
    narrative = (
        f"{len(findings)} rules assessed. {tally.get('pass', 0)} passed, "
        f"{tally.get('fail', 0)} failed and {tally.get('needs_human_review', 0)} require review. "
        f"{len(risks)} risks recorded."
    )
    summary = ExecutiveSummary(
        recommendation=final,
        model_recommendation=proposed,
        recommendation_capped=bool(proposed and final != proposed),
        cap_reason=reason,
        narrative=narrative,
        compliance_tally=tally,
        top_risks=[r.risk_id for r in risks[:5]],
        follow_ups=actions,
    )
    return risks, gaps, summary
