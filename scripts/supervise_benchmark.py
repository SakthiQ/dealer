"""Supervise a saved workstation benchmark from a user-owned Windows session."""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from urllib.request import ProxyHandler, build_opener
from uuid import UUID

from backend.config import PROJECT_DIR
from backend.database import connect
from backend.recovery import worker_lock
from backend.telemetry import atomic

URL = "http://127.0.0.1:11435"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TRANSIENT = {"CONNECTION_REFUSED", "ConnectionResetError", "BrokenPipeError", "RemoteDisconnected"}


def progress(jobs):
    rows = []
    with connect() as db:
        for job in jobs:
            key = job["id"]
            row = db.execute(
                "SELECT status,attempts,error,heartbeat FROM reviews WHERE id=%s", (key,)
            ).fetchone()
            event = db.execute(
                "SELECT body FROM review_events WHERE review_id=%s ORDER BY seq DESC LIMIT 1", (key,)
            ).fetchone()
            status, attempts, error, heartbeat = row or ("pending", 0, None, None)
            rows.append(
                dict(
                    id=key,
                    model=job["model"],
                    sample=job["sample"],
                    status=status,
                    attempts=attempts,
                    error=error,
                    heartbeat_utc=heartbeat,
                    stage=event[0]["stage"] if event else None,
                    event=event[0]["state"] if event else None,
                )
            )
    return rows


def requeue_disconnects(jobs):
    with connect() as db, worker_lock(db) as held:
        if not held:
            return False
        with db.transaction():
            for job in jobs:
                db.execute(
                    """UPDATE reviews SET status='queued',error=NULL WHERE id=%s AND status='failed'
                       AND acknowledged=false AND attempts<3 AND error IN (%s,%s,%s,%s)""",
                    (job["id"], *sorted(TRANSIENT)),
                )
    return True


def tags():
    with build_opener(ProxyHandler({})).open(URL + "/api/tags", timeout=5) as response:
        return {m["name"]: m["digest"] for m in json.load(response)["models"]}


def ensure_server(log, owned):
    try:
        return tags()
    except ConnectionRefusedError:
        pass
    except OSError as exc:
        if not isinstance(getattr(exc, "reason", None), ConnectionRefusedError):
            raise
    if not owned or owned[-1].poll() is not None:
        env = dict(
            os.environ,
            OLLAMA_HOST="127.0.0.1:11435",
            OLLAMA_NO_CLOUD="1",
            OLLAMA_NOPRUNE="1",
            OLLAMA_NUM_PARALLEL="1",
            OLLAMA_MAX_LOADED_MODELS="1",
        )
        env.setdefault("OLLAMA_MODELS", r"D:\AI-Models\ollama\models")
        owned.append(
            subprocess.Popen(
                ["ollama", "serve"], env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS
            )
        )
    for _ in range(30):
        time.sleep(1)
        try:
            return tags()
        except OSError:
            if owned[-1].poll() is not None:
                break
    raise RuntimeError("Ollama failed its startup check. See the local server log.")


def stop_owned(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=15)


def supervise(session):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        raise ValueError("Invalid benchmark session name")
    os.chdir(PROJECT_DIR)
    root = PROJECT_DIR / "runs"
    prefix = root / f"benchmark-{session}"
    jobs = json.loads(prefix.with_suffix(".json").read_text(encoding="utf8"))
    db_path = root / "workstation.sqlite"
    if not db_path.is_file() or not jobs:
        raise RuntimeError("No saved workstation session")
    os.environ["DEAL_LOCAL_DB"] = str(db_path)
    owned = []
    child = None

    def publish(state):
        rows = progress(jobs)
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        atomic(
            prefix.with_suffix(".status.json"), json.dumps(dict(time=stamp, state=state, jobs=rows), indent=2)
        )
        print(
            stamp,
            state,
            *[(r["model"], r["sample"], r["stage"], r["event"]) for r in rows if r["status"] == "running"],
            flush=True,
        )
        return rows

    with closing(sqlite3.connect(root / "benchmark-supervisor.lock", timeout=0)) as guard:
        try:
            guard.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise SystemExit("Another benchmark supervisor is active.") from None
        try:
            with prefix.with_suffix(".ollama.log").open("ab") as log:
                for attempt in range(3):
                    rows = publish("Checking")
                    if all(
                        r["status"] in ("paused", "complete", "partial")
                        and (root / UUID(r["id"]).hex / "comparison.json").is_file()
                        for r in rows
                    ):
                        publish("Reports saved")
                        return
                    with connect() as db, worker_lock(db) as held:
                        if not held:
                            raise RuntimeError("Another worker owns the queue. No restart performed.")
                    digests = ensure_server(log, owned)
                    if any(digests.get(j["model"]) != j["digest"] for j in jobs):
                        raise RuntimeError("Installed model differs from the saved benchmark")
                    if not requeue_disconnects(jobs):
                        raise RuntimeError("Worker lock unavailable")
                    child = subprocess.Popen(
                        [sys.executable, "-u", "-m", "scripts.benchmark_reviews", session],
                        creationflags=FLAGS,
                    )
                    while child.poll() is None:
                        publish("Monitoring")
                        try:
                            child.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            continue
                    rows = publish("Checking results")
                    if child.returncode == 0 and all(
                        r["status"] in ("paused", "partial", "complete") for r in rows
                    ):
                        publish("Reports saved")
                        return
                    if any(
                        r["status"] == "failed" and (r["attempts"] >= 3 or r["error"] not in TRANSIENT)
                        for r in rows
                    ):
                        raise RuntimeError("Review failed. Check the incident before retrying.")
                    if attempt < 2:
                        time.sleep(5 * (attempt + 1))
                raise RuntimeError("Restart limit reached")
        except Exception, KeyboardInterrupt:
            stop_owned(child)
            publish("Stopped - check worker and incident logs")
            raise
        finally:
            for server in owned:
                stop_owned(server)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("session")
    supervise(parser.parse_args().session)
