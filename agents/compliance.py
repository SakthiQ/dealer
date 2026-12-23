"""A4 deterministic compliance using independently verified evidence."""

from __future__ import annotations

import operator
import re
from calendar import monthrange
from datetime import date
from fractions import Fraction

from backend.domain.ltv import evaluate_ltv
from backend.domain.models import Evidence, ExtractedTerm, Policy, PolicyRule, RuleResult, Verdict
from backend.domain.normalize import exact_numeric_readings, normalize, normalize_text_for_match
from backend.domain.taxonomy import TERMS_BY_KEY

_EXPRESSION = re.compile(r"([a-z_]\w*)\s*(<=|>=|==|<|>)\s*(-?\d+(?:\.\d+)?)")
_COMPARE = {"<=": operator.le, ">=": operator.ge, "==": operator.eq, "<": operator.lt, ">": operator.gt}
_PLACEHOLDER = re.compile(r"\b(?:tbd|to be determined|to be agreed|unspecified|not yet specified)\b", re.I)
_TENOR_DATES = ("effective_date", "maturity_date")


def required_terms(rule: PolicyRule) -> list[str]:
    # The policy title explicitly calls for both; v1.0 only lists the governing law key.
    if rule.id == "CR-09":
        return list(dict.fromkeys([*rule.requires, "governing_law", "jurisdiction"]))
    return list(rule.requires)


def extraction_keys(policy: Policy) -> tuple[str, ...]:
    keys = {key for rule in policy.rules if rule.check == "deterministic" for key in required_terms(rule)}
    if "tenor_months" in keys:
        keys.update(_TENOR_DATES)
    return tuple(sorted(keys))


def _in_quote(raw: str, evidence: Evidence) -> bool:
    if not raw.strip() or not evidence.verified or not evidence.value_in_quote:
        return False
    return bool(
        re.search(
            rf"(?<![\w.,+-]){re.escape(normalize_text_for_match(raw))}(?![\w]|[.,]\d)",
            normalize_text_for_match(evidence.quote),
            re.I,
        )
    )


def _verified(term: ExtractedTerm | None) -> bool:
    if term is None or term.status != "found" or term.derived or not term.evidence:
        return False
    return all(_in_quote(ev.value_text or term.value_text or "", ev) for ev in term.evidence)


def _number(key: str, raw: str) -> Fraction | None:
    readings = exact_numeric_readings(TERMS_BY_KEY[key], raw)
    return readings[0] if readings and all(value == readings[0] for value in readings) else None


def _values(term: ExtractedTerm) -> list[tuple[Fraction, str]]:
    """Return a complete cited schedule, or a single consistent numeric value."""
    if not _verified(term):
        return []
    evidence_values = {_number(term.key, ev.value_text or term.value_text or "") for ev in term.evidence}
    if TERMS_BY_KEY[term.key].type == "ratio":
        for ev in term.evidence:
            readings = exact_numeric_readings(TERMS_BY_KEY[term.key], ev.quote)
            if not readings:
                return []
            evidence_values.update(readings)
    if not term.schedule:
        value = _number(term.key, term.value_text or "")
        return [(value, "all periods")] if value is not None and evidence_values == {value} else []
    steps: list[tuple[Fraction, str]] = []
    seen_periods: dict[str, Fraction] = {}
    for step in term.schedule:
        value = _number(term.key, step.value_text)
        period = normalize_text_for_match(step.applies).casefold()
        if (
            value is None
            or not period
            or not any(
                period in part.casefold()
                and _in_quote(step.value_text, ev.model_copy(update={"quote": part}))
                for ev in term.evidence
                for part in re.split(r";|(?<=\.)\s+", normalize_text_for_match(ev.quote))
            )
        ):
            return []
        if period in seen_periods and seen_periods[period] != value:
            return []
        seen_periods[period] = value
        steps.append((value, step.applies))
    # Some extractions place the general covenant in the scalar and only its
    # exception in the schedule. Require both operative clauses in one quote.
    base = _number(term.key, term.value_text or "")
    if (
        term.key == "max_leverage_ratio"
        and len(term.evidence) == len(steps) == 1
        and base is not None
        and base != steps[0][0]
    ):
        text = normalize_text_for_match(term.evidence[0].quote)
        exception = term.schedule[0]
        pattern = (
            r"(?:\([a-z]\) )?(?:Maximum Leverage Ratio\. )?"
            r"(?:The )?Leverage Ratio shall not exceed "
            + re.escape(term.value_text or "")
            + r"; provided that "
            + re.escape(normalize_text_for_match(exception.applies))
            + r", (?:the )?Leverage Ratio shall not exceed "
            + re.escape(exception.value_text)
            + r"\.?"
        )
        if (
            re.fullmatch(pattern, text, re.I)
            and len(exact_numeric_readings(TERMS_BY_KEY[term.key], text)) == 2
        ):
            steps.insert(0, (base, "general limit outside the stated exception"))
    return steps if {value for value, _ in steps} == evidence_values else []


def _date_limit(terms: dict[str, ExtractedTerm], months: int) -> tuple[bool, str, list[Evidence]] | None:
    if not 0 <= months <= 1200:
        return None
    dates: list[date] = []
    evidence: list[Evidence] = []
    for key in _TENOR_DATES:
        term = terms.get(key)
        if term is None or term.schedule or not _verified(term):
            return None
        spec = TERMS_BY_KEY[key]
        reading = normalize(spec, term.value_text)
        if not reading.consistent or any(
            normalize(spec, ev.value_text or term.value_text).readings != reading.readings
            for ev in term.evidence
        ):
            return None
        dates.append(date.fromisoformat(reading.value))
        evidence.extend(term.evidence)
    start, end = dates
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    if end < start or year > 9999:
        return None
    month += 1
    limit = date(year, month, min(start.day, monthrange(year, month)[1]))
    return end <= limit, f"Maturity {end} compared with the latest permitted date {limit}.", evidence


def review_deterministic(
    policy: Policy,
    extracted: list[ExtractedTerm],
    *,
    unreadable_pages: tuple[int, ...] = (),
    engine: str = "python",
) -> list[RuleResult]:
    by_key = {term.key: term for term in extracted}
    return [
        _review_rule(rule, by_key, extracted, unreadable_pages, engine)
        for rule in policy.rules
        if rule.check == "deterministic"
    ]


def _review_rule(
    rule: PolicyRule,
    terms: dict[str, ExtractedTerm],
    extracted: list[ExtractedTerm],
    unreadable_pages: tuple[int, ...],
    engine: str,
) -> RuleResult:
    keys = required_terms(rule)
    evidence = [ev for key in keys if key in terms for ev in terms[key].evidence if ev.verified]

    def result(verdict: Verdict, rationale: str, refs: list[Evidence] | None = None) -> RuleResult:
        return RuleResult(
            rule_id=rule.id,
            rule_type=rule.type,
            verdict=verdict,
            method="deterministic",
            rationale=rationale,
            required_terms=keys,
            evidence=evidence if refs is None else refs,
        )

    review = "needs_human_review"
    if unreadable_pages:
        return result(review, f"Incomplete document text on pages {', '.join(map(str, unreadable_pages))}.")
    if rule.applies_if:
        return result(review, "Conditional deterministic rule is outside the supported policy grammar.")
    if rule.id == "CR-01":
        decision = evaluate_ltv(rule, extracted, engine=engine)
        if decision.verdict == review:
            return result(review, decision.reason)
        return result(
            decision.verdict,
            f"LTV {decision.actual_percent}% (rounded for display), limit ratio {decision.limit_ratio}. "
            f"Exact operands are {decision.loan_minor} / {decision.collateral_minor} in "
            f"{decision.currency} minor units.",
        )

    if rule.type == "presence" and rule.id == "CR-09":
        if all(_verified(terms.get(key)) for key in keys):
            return result("pass", "The agreement specifies governing law and jurisdiction.")
        return result(review, "Both governing law and jurisdiction need verified source text.")

    match = _EXPRESSION.fullmatch(rule.expression or "")
    if not match or rule.type != "threshold" or match[1] not in keys:
        return result(review, "This deterministic rule expression is outside the supported policy grammar.")
    key, op, limit_text = match.groups()
    limit = Fraction(limit_text)
    for dependency in keys:
        if dependency != key and (
            not _verified(terms.get(dependency))
            or _PLACEHOLDER.search(terms[dependency].value_text or "")
            or any(_PLACEHOLDER.search(ev.value_text or "") for ev in terms[dependency].evidence)
        ):
            return result(review, f"{dependency} needs a verified and defined value.")

    term = terms.get(key)
    computed = (
        _date_limit(terms, int(limit))
        if key == "tenor_months" and op == "<=" and limit.denominator == 1
        else None
    )
    if computed and (term is None or term.status == "missing"):
        passed, rationale, refs = computed
        return result("pass" if passed else "fail", rationale, refs)
    values = _values(term) if term else []
    if not values or any(value < 0 for value, _ in values):
        return result(
            review, f"{key} needs consistent verified values and evidence for each schedule period."
        )
    failures = [(value, period) for value, period in values if not _COMPARE[op](value, limit)]
    if computed and (not failures) != computed[0]:
        return result(
            review, "The stated tenor and verified dates imply different verdicts.", evidence + computed[2]
        )
    comparisons = ", ".join(f"{value} ({period})" for value, period in (failures or values))
    return result("fail" if failures else "pass", f"{key} {op} {limit_text}. Evaluated {comparisons}.")
