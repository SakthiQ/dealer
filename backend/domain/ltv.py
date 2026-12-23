"""Exact operands and policy evaluation for the initial CR-01 workflow."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from backend.domain.models import ExtractedTerm, PolicyRule
from backend.domain.money import Money, parse_money
from backend.domain.normalize import normalize_text_for_match

_KEYS = ("loan_amount", "collateral_value")
_LIMIT = re.compile(r"loan_amount\s*/\s*collateral_value\s*<=\s*(\d+(?:\.\d{1,6})?)")


@dataclass(frozen=True)
class LtvDecision:
    verdict: Literal["pass", "fail", "needs_human_review"]
    reason: str
    limit_ratio: str
    loan_minor: int | None = None
    collateral_minor: int | None = None
    currency: str | None = None
    actual_percent: str | None = None


def rule_limit(rule: PolicyRule) -> Decimal:
    match = _LIMIT.fullmatch(rule.expression or "")
    if (
        rule.id != "CR-01"
        or rule.type != "threshold"
        or rule.check != "deterministic"
        or set(rule.requires) != set(_KEYS)
        or rule.applies_if
        or not match
    ):
        raise ValueError("CR-01 must be an unconditional loan_amount / collateral_value threshold.")
    limit = Decimal(match[1])
    if not 0 <= limit <= 1:
        raise ValueError("The CR-01 limit must be a ratio between zero and one.")
    return limit


def evaluate_ltv(rule: PolicyRule, terms: list[ExtractedTerm], *, engine: str = "python") -> LtvDecision:
    limit = rule_limit(rule)
    limit_text = str(limit)
    by_key = {term.key: term for term in terms}
    amounts: list[Money] = []
    for key in _KEYS:
        term = by_key.get(key)
        if term is None or term.status != "found":
            status = term.status if term else "missing"
            return LtvDecision("needs_human_review", f"{key}: {status}", limit_text)
        amount = parse_money(term.value_text or "")
        if not term.evidence or amount is None or term.derived or term.schedule:
            return LtvDecision("needs_human_review", f"{key}: unsupported or uncited value", limit_text)
        for ev in term.evidence:
            raw = ev.value_text or term.value_text or ""
            # Match the entire monetary expression in evidence, including currency and scale.
            quote = normalize_text_for_match(ev.quote)
            matches_value = re.search(
                rf"(?<![\w.,+-]){re.escape(normalize_text_for_match(raw))}(?![\w%]|[.,]\d|\s+(?:thousand|million|billion|lakhs?|crores?)\b)",
                quote,
                re.I,
            )
            if not (ev.verified and ev.value_in_quote and matches_value and parse_money(raw) == amount):
                return LtvDecision(
                    "needs_human_review", f"{key}: inconsistent or unverified evidence", limit_text
                )
        amounts.append(amount)

    loan, collateral = amounts
    if loan.currency != collateral.currency or collateral.minor <= 0:
        return LtvDecision("needs_human_review", "currency mismatch or nonpositive collateral", limit_text)
    numerator, denominator = limit.as_integer_ratio()
    if engine == "rust":
        from dealer_engine import ltv_within_limit

        passed = ltv_within_limit(loan.minor, collateral.minor, numerator, denominator)
    elif engine == "python":
        passed = loan.minor * denominator <= collateral.minor * numerator
    else:
        raise ValueError(f"Unknown policy engine: {engine}")
    return LtvDecision(
        "pass" if passed else "fail",
        "at_or_below_limit" if passed else "above_limit",
        limit_text,
        loan.minor,
        collateral.minor,
        loan.currency,
        f"{100 * Decimal(loan.minor) / Decimal(collateral.minor):.2f}",
    )
