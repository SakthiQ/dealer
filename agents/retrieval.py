"""Rank original chunks using BM25, preserving IDs and monetary alternatives."""

import math
import re
from collections import Counter

from backend.domain.models import Chunk
from backend.domain.taxonomy import TermSpec

_HINTS = {
    "loan_amount": "principal amount commitment facility loan borrower",
    "collateral_value": "collateral value appraised appraisal valuation equipment",
}
_MONEY = re.compile(r"[$\u20b9]|\b(?:USD|INR|dollars?|rupees?|million|lakh|crore)\b", re.I)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]{3,}", text.lower())


class ChunkIndex:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.counts = [Counter(_tokens(c.text)) for c in chunks]
        self.df = Counter(token for counts in self.counts for token in counts)
        self.mean = sum(c.total() for c in self.counts) / max(len(chunks), 1) or 1

    def select(self, specs: list[TermSpec], k: int) -> list[Chunk]:
        if len(self.chunks) <= k:
            return self.chunks
        indices = set()
        for spec in specs:
            query = sorted(set(_tokens(spec.key + " " + _HINTS.get(spec.key, spec.definition))))
            weights = {t: math.log((len(self.chunks) + 1) / (self.df[t] + 0.5)) for t in query}
            scores = []
            for i, counts in enumerate(self.counts):
                length = 1.5 * (0.25 + 0.75 * counts.total() / self.mean)
                score = sum(weights[t] * counts[t] * 2.5 / (counts[t] + length) for t in query)
                if score:
                    scores.append((score, i))
                if spec.type == "money" and _MONEY.search(self.chunks[i].text):
                    indices.add(i)
            indices.update(i for _, i in sorted(scores, reverse=True)[:k])
        return [self.chunks[i] for i in sorted(indices)] or self.chunks
