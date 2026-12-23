"""Exact USD and INR parsing for CR-01."""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from backend.domain.normalize import normalize_text_for_match, words_to_number

_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3}|[0-9]+)(?:\.[0-9]{1,8})?"
_AMOUNT = (
    rf"(?P<unit>USD|INR|US\$|\$|\u20b9)\s*(?P<amount>{_NUMBER})"
    r"\s*(?P<scale>thousand|million|billion|lakhs?|crores?)?"
)
_MONEY = re.compile(_AMOUNT, re.I)
_WORDS_AND_FIGURES = re.compile(rf"(?P<words>[a-z -]+) (?:US )?dollars? \({_AMOUNT}\)", re.I)
_SCALE = {"": 1, "thousand": 1000, "million": 10**6, "billion": 10**9, "lakh": 10**5, "crore": 10**7}
_CURRENCY = {"USD": "USD", "US$": "USD", "$": "USD", "INR": "INR", "\u20b9": "INR"}
_MAX_MINOR = 10**18


@dataclass(frozen=True)
class Money:
    minor: int
    currency: str


def parse_money(text: str) -> Money | None:
    """Parse supported USD or INR denominations to exact minor units."""
    cleaned = normalize_text_for_match(text)
    match = _MONEY.fullmatch(cleaned) or _WORDS_AND_FIGURES.fullmatch(cleaned)
    if match is None:
        return None
    scale = _SCALE[(match["scale"] or "").lower().rstrip("s")]
    unit = match["unit"].upper()
    if unit == "$" and not match.groupdict().get("words"):
        return None
    currency = _CURRENCY[unit]
    amount = Fraction(match["amount"].replace(",", "")) * scale
    words = match.groupdict().get("words")
    if words and (currency != "USD" or words_to_number(words) != amount):
        return None
    minor = amount * 100
    if minor.denominator != 1 or not 0 <= minor <= _MAX_MINOR:
        return None
    return Money(int(minor), currency)
