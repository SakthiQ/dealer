"""Command-line entry point: `uv run deal-review --help`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import typer
from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from backend.config import DEFAULT_POLICY, PROJECT_DIR, get_settings
from backend.domain.models import GoldCase, Report
from backend.domain.policy import load_policy, names_in
from backend.domain.taxonomy import GROUP_NAMES, TERMS
from backend.prompts import PROMPT_NAMES, load_prompt

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Multi-agent deal review pipeline.")
console = Console()


@app.command()
def validate(policy: Path = typer.Option(DEFAULT_POLICY, help="Policy YAML to check.")) -> None:
    """Check that the policy, term list and prompts load and agree with each other."""
    pol = load_policy(policy)
    used = {k for r in pol.rules for k in r.requires}
    conditional = {k for r in pol.rules if r.applies_if for k in names_in(r.applies_if)} - used
    table = Table(title=f"{pol.rule_set} v{pol.version}")
    for col in ("Rule", "Type", "Check", "Needs", "Score if fail"):
        table.add_column(col)
    for r in pol.rules:
        table.add_row(r.id, r.type, r.check, ", ".join(r.requires), str(r.fail_score))
    console.print(table)
    console.print(
        f"Terms: {len(TERMS)} in {len(GROUP_NAMES)} groups; {len(used | conditional)} used by rules "
        f"({len(used)} in requires, {len(conditional)} only in applies_if: {', '.join(sorted(conditional))})."
    )
    for name in PROMPT_NAMES:
        version, body = load_prompt(name)
        console.print(f"Prompt {name} {version}: {len(body.split())} words")
    console.print("[green]OK[/green]")


@app.command()
def schema(
    out_dir: Path = typer.Option(PROJECT_DIR / "schemas", help="Where to write the JSON Schemas."),
) -> None:
    """Export the JSON Schemas of report.json and expected.json from the Pydantic models."""
    out_dir.mkdir(parents=True, exist_ok=True)
    models: dict[str, type[BaseModel]] = {"report": Report, "expected": GoldCase}
    for name, model in models.items():
        path = out_dir / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
        console.print(f"wrote {path.relative_to(PROJECT_DIR) if path.is_relative_to(PROJECT_DIR) else path}")


@app.command()
def review(
    document: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    policy: Path = typer.Option(DEFAULT_POLICY, exists=True, dir_okay=False),
    out_dir: Path = typer.Option(PROJECT_DIR / "runs", file_okay=False),
    thread_id: str | None = typer.Option(None),
    pause: bool = typer.Option(False),
    acknowledge: str | None = typer.Option(None),
    previous: Path | None = typer.Option(None, exists=True, dir_okay=False),
    correction: Path | None = typer.Option(None, exists=True, dir_okay=False),
    scope: Literal["deterministic", "cr01", "full"] = typer.Option("deterministic"),
    engine: Literal["python", "rust"] = typer.Option("python", help="CR-01 arithmetic engine."),
) -> None:
    """Review policy rules with the configured model and save cited JSON results."""
    from importlib.util import find_spec

    from agents.corrections import Correction
    from backend.infrastructure.llm import LLMError, make_llm
    from backend.orchestration.review import review_document

    settings = get_settings()
    if engine == "rust" and find_spec("dealer_engine") is None:
        console.print("Rust extension is unavailable. Build it with maturin or select --engine python.")
        raise typer.Exit(1)
    try:
        from uuid import uuid4

        if scope == "full" and not thread_id:
            thread_id = uuid4().hex
            console.print(f"Review ID {thread_id}")
        llm = make_llm(settings)
        path = review_document(
            document,
            policy,
            out_dir,
            llm,
            model=llm.model,
            engine=engine,
            scope=scope,
            thread_id=thread_id,
            pause=pause,
            acknowledge=acknowledge,
            previous=previous,
            correction=Correction.model_validate_json(correction.read_bytes()) if correction else None,
        )
    except (OSError, LLMError) as exc:
        console.print(str(exc), markup=False)
        raise typer.Exit(1) from exc
    except Exception as exc:
        # Provider exception strings can contain request data or account information.
        console.print(f"Review could not complete ({type(exc).__name__}).")
        raise typer.Exit(1) from exc
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("status") == "paused":
        console.print(f"Paused for review. Thread {record['run_id']}")
    if scope == "cr01":
        console.print(f"CR-01 {record['result']['verdict']}")
    else:
        for finding in record["rule_results"]:
            console.print(f"{finding['rule_id']} {finding['verdict']}")
        if record["deferred_rule_ids"]:
            console.print("Semantic rules pending: " + ", ".join(record["deferred_rule_ids"]))
    console.print(str(path), markup=False)


@app.command("inspect")
def inspect_run(identifier: str, out_dir: Path = typer.Option(PROJECT_DIR / "runs")):
    """Show the last durable stage without assuming a worker is still alive."""
    from uuid import UUID

    from backend.telemetry import inspect_events, read_events

    rows = read_events(out_dir / UUID(identifier).hex / "events.jsonl")
    typer.echo(json.dumps(inspect_events(rows), indent=2))


@app.command()
def smoke() -> None:
    """One structured-output call to the configured model (DEAL_PROVIDER; needs its key in .env)."""
    from backend.infrastructure.llm import LLMError, make_llm

    class Margin(BaseModel):
        value_text: str
        percent: float

    settings = get_settings()
    try:
        llm = make_llm(settings)
        if hasattr(llm, "health_check"):
            llm.health_check()
        result = llm.invoke(
            "Text: 'The Applicable Margin is two hundred seventy-five basis points (2.75%).' "
            "Return value_text exactly as written and the margin in percent.",
            Margin,
            purpose="smoke",
        )
    except LLMError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    console.print(result)
    if abs(result.percent - 2.75) > 1e-6:
        console.print("[red]Unexpected answer.[/red]")
        raise typer.Exit(1)
    console.print(f"[green]OK[/green] structured output via {settings.provider}")


@app.command("compare")
def compare_review(report: Path, sample: Path):
    """Compare a report with the expected.json and deal.pdf in a sample directory."""
    from backend.compare import compare_sample

    outcome = compare_sample(
        json.loads(report.read_text(encoding="utf8")),
        json.loads((sample / "expected.json").read_text(encoding="utf8")),
        sample / "deal.pdf",
    )
    typer.echo(json.dumps(outcome, indent=2))
    if outcome["errors"]:
        raise typer.Exit(1)


@app.command("issues")
def issues():
    """Print the local register or use the configured hosted database."""
    import os

    from backend.database import connect, initialize_schema

    if not os.getenv("DATABASE_URL") and not os.getenv("DEAL_LOCAL_DB"):
        folder = PROJECT_DIR / "runs"
        folder.mkdir(exist_ok=True)
        os.environ["DEAL_LOCAL_DB"] = str(folder / "workstation.sqlite")
    initialize_schema()
    with connect() as db:
        for number, body, version in db.execute("SELECT id,body,version FROM issues ORDER BY id DESC"):
            typer.echo(f"BUG-{number:03} v{version} {body['priority']} {body['status']} {body['title']}")
            typer.echo(f"  {body['next_action']}")


if __name__ == "__main__":
    app()
