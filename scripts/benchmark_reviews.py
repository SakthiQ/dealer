"""Run from the project root using python -m scripts.benchmark_reviews SESSION."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from uuid import UUID, uuid4

from agents.ingestion import ingest
from backend.compare import compare
from backend.database import connect, initialize_schema
from backend.recovery import worker_lock
from backend.telemetry import atomic
from backend.worker import process_one


def run(session, resume):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", session):
        raise ValueError("Use a simple benchmark name")
    root = Path("runs").resolve()
    root.mkdir(exist_ok=True)
    url = "http://127.0.0.1:11435"
    os.environ.update(
        DEAL_LOCAL_DB=str(root / "workstation.sqlite"),
        DEAL_PROVIDER="ollama",
        DEAL_CHECKPOINT_DIR=str(root),
        OLLAMA_BASE_URL=url,
        OLLAMA_DISABLE_THINKING="true",
    )
    with build_opener(ProxyHandler({})).open(url + "/api/tags", timeout=10) as response:
        digests = {m["name"]: m["digest"] for m in json.load(response)["models"]}
    initialize_schema()
    manifest = root / f"benchmark-{session}.json"
    if not manifest.exists():
        jobs = []
        for model in ("gemma4:e4b", "qwen3.5:9b"):
            for sample in ("normal_northwind", "edge_harborpoint"):
                data = Path("samples", sample, "deal.pdf").read_bytes()
                job = str(UUID(resume)) if resume and not jobs else str(uuid4())
                jobs.append(
                    dict(
                        id=job,
                        sample=sample,
                        model=model,
                        digest=digests[model],
                        think=False,
                        sha256=hashlib.sha256(data).hexdigest(),
                    )
                )
        if resume:
            first = root / UUID(resume).hex / "benchmark.json"
            if json.loads(first.read_text()) != jobs[0]:
                raise ValueError("Incompatible first run")
        with manifest.open("x") as out:
            json.dump(jobs, out, indent=2)
    for item in json.loads(manifest.read_text()):
        job = item["id"]
        directory = root / UUID(job).hex
        directory.mkdir(exist_ok=True)
        model = item["model"]
        os.environ["OLLAMA_MODEL"] = model
        src = Path("samples", item["sample"])
        pdf = src / "deal.pdf"
        data = pdf.read_bytes()
        if item["digest"] != digests[model] or item["sha256"] != hashlib.sha256(data).hexdigest():
            raise RuntimeError("Model or PDF changed")
        with connect() as db, worker_lock(db) as held:
            if not held:
                raise RuntimeError("A worker is already running")
            with db.transaction():
                db.execute(
                    "INSERT INTO reviews(id,document) VALUES(%s,%s) ON CONFLICT(id) DO NOTHING", (job, data)
                )
                status, stored = db.execute(
                    "SELECT status,document FROM reviews WHERE id=%s", (job,)
                ).fetchone()
                if stored != data:
                    raise RuntimeError("Unexpected document")
                if status in ("queued", "running") and db.execute(
                    "SELECT id FROM reviews WHERE status IN ('queued','running')"
                ).fetchall() != [(job,)]:
                    raise RuntimeError("Another job needs attention")
        print(job, model, item["sample"], status, flush=True)
        if status in ("queued", "running"):
            (directory / "benchmark.json").write_text(json.dumps(item, indent=2))
            if not process_one(expected_id=job):
                raise RuntimeError("Could not acquire worker")
        with connect() as db:
            status, error, report, attempts = db.execute(
                "SELECT status,error,report,attempts FROM reviews WHERE id=%s", (job,)
            ).fetchone()
        if not report:
            print(status, error, flush=True)
            continue
        if report["model"] != model or report["engine"] != "rust":
            raise RuntimeError("Unexpected review configuration")
        result = compare(report, json.loads((src / "expected.json").read_text(encoding="utf8")), ingest(pdf))
        events = [
            json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf8").splitlines()
        ]
        calls = [e for e in events if e.get("input_tokens") is not None and e["state"] == "SUCCEEDED"]
        result.update(
            item,
            attempts=attempts,
            agent_errors=report["errors"],
            calls=len(calls),
            successful_call_seconds=round(sum(e["seconds"] for e in calls), 2),
            input_tokens=sum(e["input_tokens"] for e in calls),
        )
        atomic(directory / "comparison.json", json.dumps(result, indent=2))
        print(result["errors"], report["errors"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("session")
    parser.add_argument("--resume-first")
    args = parser.parse_args()
    run(args.session, args.resume_first)
