"""Shared issue register. API and CLI use the same validated transitions."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

STATES = [
    "DETECTED",
    "RECORDED",
    "REPRODUCED",
    "INVESTIGATING",
    "INVESTIGATED",
    "SOLUTION_PROPOSED",
    "IN_PROGRESS",
    "FIXED",
    "REGRESSION_TESTED",
    "VERIFIED",
    "CLOSED",
    "REOPENED",
    "BLOCKED",
]


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=2000)
    title: str = Field(min_length=3, max_length=140)
    stage: str = Field(default="Review", min_length=1, max_length=100)
    priority: Literal["P0", "P1", "P2", "P3"] = "P1"
    severity: Literal["S1", "S2", "S3", "S4"] = "S2"
    owner: str = Field(default="", max_length=80)
    status: str = "RECORDED"
    observation: str = Field(min_length=3)
    reproduction: str = ""
    cause: str = ""
    proposal: str = ""
    fix: str = ""
    tests: str = ""
    verification: str = ""
    prevention: str = ""
    next_action: str = Field(min_length=3)
    reason: str = Field(min_length=3)

    @model_validator(mode="after")
    def gates(self):
        if self.status not in STATES:
            raise ValueError("Unknown status")
        needed = ["fix", "tests", "verification", "prevention"]
        for stage, field in (
            ("REPRODUCED", "reproduction"),
            ("INVESTIGATED", "cause"),
            ("SOLUTION_PROPOSED", "proposal"),
        ):
            if self.status == stage and not getattr(self, field):
                raise ValueError(f"Add {field} before selecting {stage}.")
        for i, state in enumerate(("FIXED", "REGRESSION_TESTED", "VERIFIED", "CLOSED")):
            if self.status == state:
                for field in needed[: i + 1]:
                    if not getattr(self, field):
                        raise ValueError(f"Add {field} evidence before selecting {state}.")
        return self


def transition(old, new):
    if old == "CLOSED" and new not in ("CLOSED", "REOPENED"):
        raise ValueError("Reopen a closed issue before changing its status.")
    if new == "REOPENED" and old not in ("CLOSED", "REOPENED", "VERIFIED"):
        raise ValueError("Reopening requires a previously verified or closed issue.")
    if new == "CLOSED" and old not in ("VERIFIED", "CLOSED"):
        raise ValueError("Verify the fix before closing this issue.")


def initial():
    items = [
        (
            "Ollama connection refused",
            "Model service",
            "REGRESSION_TESTED",
            "Some local calls could not connect.",
            "Health check and short backoff",
            "Check recovery after a service restart.",
        ),
        (
            "G4 exceeded 600 seconds",
            "Extraction",
            "FIXED",
            "GPT-OSS timed out during covenant extraction.",
            "Batching and reduced reasoning",
            "Retest the affected batch on GPT-OSS.",
        ),
        (
            "Input exceeded model context",
            "Extraction",
            "REGRESSION_TESTED",
            "A long prompt lost text.",
            "Budget guard and larger context",
            "Compare server counts on a long input.",
        ),
        (
            "Evidence points to the wrong clause",
            "Verification",
            "VERIFIED",
            "Gemma supplied incorrect source references.",
            "Match unique exact quotes",
            "Test repeated passages on Harborpoint.",
        ),
        (
            "A retry erased earlier values",
            "Extraction",
            "REGRESSION_TESTED",
            "A missing answer replaced a previously found candidate.",
            "Keep candidate history",
            "Verify live retry history.",
        ),
        (
            "Appraisal minimum used as valuation",
            "Verification",
            "VERIFIED",
            "A minimum requirement competed with a dated valuation.",
            "Separate minimums from valuations",
            "Test a minimum-only agreement.",
        ),
        (
            "Rust extension unavailable",
            "Policy engine",
            "VERIFIED",
            "Python could not import dealer_engine.",
            "Built and installed the PyO3 extension",
            "Repeat on a clean deployment.",
        ),
        (
            "Northwind stopped during G2",
            "Extraction",
            "INVESTIGATING",
            "22 Dec 2026, 19:29:25 IST. Both G1 calls finished. G2 started without a terminal event."
            " No timeout or crash was confirmed.",
            "",
            "Verify recovery from an interrupted run, then compare the twelve live verdicts.",
        ),
    ]
    for i, (title, stage, status, obs, fix, action) in enumerate(items, 1):
        tests = (
            "tests/test_ollama.py"
            if i in (1, 3)
            else "tests/test_extraction.py"
            if i in (4, 5, 6)
            else "tests/test_rust_engine.py"
            if i == 7
            else ""
        )
        proof = (
            "Northwind CR-01, 62.50%, report d18b35c59699458fb0c75c0d493b9505"
            if i in (4, 6)
            else "Local native comparison and CLI tests"
            if i == 7
            else ""
        )
        yield (
            i,
            Issue(
                title=title,
                stage=stage,
                status=status,
                observation=obs,
                priority="P0" if i == 8 else "P1",
                fix=fix,
                tests=tests,
                verification=proof,
                next_action=action,
                reason="Imported from the Dealer work register",
            ).model_dump(),
        )
