"""Single worker ownership. A stale clock alone never authorizes a second owner."""

import json
import sqlite3
from contextlib import contextmanager
from threading import Event, Thread
from uuid import uuid4

from backend.database import connect, local


@contextmanager
def worker_lock(db):
    if path := local():
        lock = sqlite3.connect(path + ".worker", timeout=0)
        try:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError:
                yield False
                return
            yield True
        finally:
            lock.close()
    else:
        yield db.execute("SELECT pg_try_advisory_lock(913431)").fetchone()[0]


def incident(db, identifier, token, code):
    from backend.telemetry import inspect_events

    rows = db.execute(
        "SELECT body FROM review_events WHERE review_id=%s ORDER BY seq", (identifier,)
    ).fetchall()
    stage = inspect_events([r[0] for r in rows]).get("stage", "worker")
    db.execute(
        """INSERT INTO incidents(review_id,token,code,stage) VALUES (%s,%s,%s,%s)
        ON CONFLICT(token) DO NOTHING""",
        (identifier, token, code, stage),
    )


def claim(db, expected_id=None):
    with db.transaction():
        row = db.execute("""SELECT id,status,owner_token,attempts FROM reviews
            WHERE status IN ('queued','running') ORDER BY CASE WHEN status='running' THEN 0 ELSE 1 END,
            created LIMIT 1""").fetchone()
        if not row:
            return None
        identifier, status, old, count = row
        if expected_id is not None and str(identifier) != str(expected_id):
            return None
        if status == "running":
            incident(db, identifier, old or uuid4(), "WORKER_INTERRUPTED")
        if count >= 3:
            db.execute("UPDATE reviews SET status='failed',error='RESTART_LIMIT' WHERE id=%s", (identifier,))
            return None
        return db.execute(
            """UPDATE reviews SET status='running',attempts=attempts+1,owner_token=%s,
             heartbeat=now(),error=NULL WHERE id=%s
             RETURNING id,document,attempts,parent_id,correction,acknowledged,owner_token""",
            (uuid4(), identifier),
        ).fetchone()


class Lease:
    def __init__(self, db, identifier, token):
        self.db = db
        self.key = (identifier, token)
        self.stop = Event()
        self.thread = Thread(target=self.beat, daemon=True)

    def guard(self):
        if not self.db.execute(
            """SELECT 1 FROM reviews WHERE id=%s AND owner_token=%s
                                   AND status='running'""",
            self.key,
        ).fetchone():
            raise RuntimeError("Worker lost ownership")

    def publish(self, row):
        self.guard()
        self.db.execute(
            """INSERT INTO review_events(review_id,event_id,body)
            VALUES(%s,%s,%s::jsonb) ON CONFLICT(event_id) DO NOTHING""",
            (self.key[0], row["event_id"], json.dumps(row)),
        )

    def beat(self):
        while not self.stop.wait(15):
            try:
                with connect() as db:
                    if not db.execute(
                        """UPDATE reviews SET heartbeat=now() WHERE id=%s
                        AND owner_token=%s AND status='running' RETURNING id""",
                        self.key,
                    ).fetchone():
                        return
            except Exception as exc:
                print("Heartbeat failed", type(exc).__name__, flush=True)
