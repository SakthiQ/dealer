"""Consume durable review jobs and run the agent workflow."""

import json
import os
import tempfile
import time
from pathlib import Path

from agents.corrections import Correction
from backend.config import DEFAULT_POLICY, PROJECT_DIR, get_settings
from backend.database import connect, initialize_schema
from backend.infrastructure.llm import make_llm
from backend.orchestration.review import review_document
from backend.recovery import Lease, claim, incident, worker_lock
from backend.telemetry import error_code


def process_one(expected_id=None):
    with connect() as db, worker_lock(db) as acquired:
        if not acquired:
            return False
        job = claim(db, expected_id)
        if not job:
            return False
        identifier, data, attempts, parent_id, correction, acknowledged, token = job
        lease = Lease(db, identifier, token)
        lease.thread.start()
        try:
            llm = make_llm(get_settings())
            llm.event_sink = lease.publish
            llm.ownership_guard = lease.guard
            with tempfile.TemporaryDirectory() as storage:
                path = Path(storage) / f"{identifier}.pdf"
                path.write_bytes(data)
                previous = None
                if parent_id:
                    previous = path.parent / "previous.json"
                    prior = db.execute("SELECT report FROM reviews WHERE id=%s", (parent_id,)).fetchone()[0]
                    previous.write_text(json.dumps(prior), encoding="utf8")
                output = review_document(
                    path,
                    DEFAULT_POLICY,
                    Path(os.environ.get("DEAL_CHECKPOINT_DIR", str(PROJECT_DIR / "runs"))),
                    llm,
                    model=llm.model,
                    engine="rust",
                    scope="full",
                    thread_id=str(identifier),
                    pause=True,
                    acknowledge="reviewer" if acknowledged else None,
                    previous=previous,
                    correction=Correction.model_validate(correction) if correction else None,
                )
                report = json.loads(output.read_text(encoding="utf8"))
        except Exception as exc:
            with db.transaction():
                lease.guard()
                code = error_code(exc)
                incident(db, identifier, token, code)
                db.execute(
                    "UPDATE reviews SET status='failed',error=%s WHERE id=%s AND owner_token=%s",
                    (code, identifier, token),
                )
        else:
            db.execute(
                """UPDATE reviews SET status=%s,report=%s::jsonb WHERE id=%s AND owner_token=%s""",
                (report["status"], json.dumps(report), identifier, token),
            )
        finally:
            lease.stop.set()
            lease.thread.join(timeout=2)
    return True


def main():
    # The session advisory lock must stay on one PostgreSQL connection.
    if os.getenv("DATABASE_URL_UNPOOLED"):
        os.environ["DATABASE_URL"] = os.environ["DATABASE_URL_UNPOOLED"]
    initialize_schema()
    while True:
        if not process_one():
            time.sleep(2)


if __name__ == "__main__":
    main()
