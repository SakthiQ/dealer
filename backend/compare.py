"""Compare a full review with the labelled sample and check cited text against its PDF."""

from collections import Counter

from agents.ingestion import ingest
from backend.domain.normalize import normalize_text_for_match


def compare(report, expected, document):
    rules = expected["rules"]
    findings = report.get("rule_results", [])
    counts = Counter(row["rule_id"] for row in findings)
    chunks = {c.chunk_id: normalize_text_for_match(c.text) for c in document.chunks}
    errors = []
    if report.get("document", {}).get("sha256") != document.sha256:
        errors.append("DOCUMENT_MISMATCH")
    if report.get("status") != "complete":
        errors.append("RUN_" + report.get("status", "incomplete").upper())
    for key in sorted(set(counts) - set(rules)):
        errors.append("EXTRA " + key)
    for key in sorted(set(rules) - set(counts)):
        errors.append("MISSING " + key)
    for key, count in counts.items():
        if count > 1:
            errors.append("DUPLICATE " + key)
    rows = []
    for finding in findings:
        key = finding["rule_id"]
        actual = finding["verdict"]
        target = rules.get(key, {}).get("verdict")
        rows.append(dict(rule=key, expected=target, actual=actual))
        if actual != target:
            errors.append(("FALSE_PASS " if actual == "pass" else "MISMATCH ") + key)
        citations = finding.get("evidence", [])
        for ref in citations:
            quote = normalize_text_for_match(ref["quote"])
            if not quote or not ref.get("verified") or quote not in chunks.get(ref["chunk_id"], ""):
                errors.append("UNSUPPORTED_CITATION " + key)
        absence = finding.get("absence") or {}
        if (
            actual in ("pass", "fail")
            and not citations
            and not (absence.get("chunks_scanned") == len(chunks) > 0 and absence.get("sections_searched"))
        ):
            errors.append("CHECK_EVIDENCE " + key)
    return {"rules": rows, "errors": errors}


def compare_sample(report, expected, path):
    return compare(report, expected, ingest(path))
