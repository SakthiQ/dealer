"""Postgres for Compose and an opt-in SQLite database for one local workstation."""

import json
import os
import sqlite3
from contextlib import contextmanager
from uuid import UUID

from backend.config import PROJECT_DIR
from backend.issues import initial


def local():
    return os.environ.get("DEAL_LOCAL_DB")


class Local:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=8, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.row_factory = self.decode

    @staticmethod
    def decode(cur, row):
        return tuple(
            json.loads(v) if v is not None and col[0] in ("body", "report", "correction") else v
            for col, v in zip(cur.description, row, strict=True)
        )

    def execute(self, sql, params=()):
        return self.db.execute(
            sql.replace("%s", "?").replace("::jsonb", "").replace("now()", "CURRENT_TIMESTAMP"),
            tuple(str(v) if isinstance(v, UUID) else v for v in params),
        )

    @contextmanager
    def transaction(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield


@contextmanager
def connect():
    if path := local():
        db = Local(path)
        try:
            yield db
        finally:
            db.db.close()
    else:
        import psycopg

        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            yield conn


def initialize_schema():
    with connect() as db:
        if local():
            db.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS reviews (
             id text PRIMARY KEY, created text DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
             status text DEFAULT 'queued',document blob, report text,error text,attempts integer DEFAULT 0,
             note text,reviewed_at text,parent_id text,correction text,acknowledged integer DEFAULT 0,
             owner_token text,heartbeat text,retry_key text);
            CREATE TABLE IF NOT EXISTS review_events(seq integer PRIMARY KEY,review_id text,
                event_id text UNIQUE,body text);
            CREATE INDEX IF NOT EXISTS event_order ON review_events(review_id,seq);
            CREATE TABLE IF NOT EXISTS issues(id integer PRIMARY KEY AUTOINCREMENT,body text,
                version integer DEFAULT 1,updated text DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS issue_history(issue_id integer,version integer,actor text,
                changed text DEFAULT CURRENT_TIMESTAMP,body text,PRIMARY KEY(issue_id,version));
            CREATE TABLE IF NOT EXISTS incidents(id integer PRIMARY KEY,review_id text,token text UNIQUE,
                issue_id integer REFERENCES issues(id),stage text,code text,
                recorded text DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS login_failures(client text NOT NULL,failed_at real NOT NULL);
            CREATE INDEX IF NOT EXISTS login_failure_client ON login_failures(client,failed_at);
            """)
        with db.transaction():
            if not local():
                db.execute("SELECT pg_advisory_xact_lock(913432)")
                db.execute((PROJECT_DIR / "deploy/init.sql").read_text(encoding="utf8"))
            for number, item in initial():
                data = json.dumps(item)
                inserted = db.execute(
                    """INSERT INTO issues(id,body) VALUES(%s,%s::jsonb)
                    ON CONFLICT(id) DO NOTHING RETURNING id""",
                    (number, data),
                ).fetchone()
                if inserted:
                    db.execute(
                        """INSERT INTO issue_history(issue_id,version,actor,body)
                      VALUES(%s,1,'register',%s::jsonb)""",
                        (number, data),
                    )
