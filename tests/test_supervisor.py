import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.database import connect, initialize_schema
from backend.recovery import claim, worker_lock
from scripts import supervise_benchmark as supervisor


@pytest.fixture
def session(tmp_path, monkeypatch):
    root = tmp_path / "runs"
    root.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(supervisor, "PROJECT_DIR", tmp_path)
    monkeypatch.setenv("DEAL_LOCAL_DB", str(root / "workstation.sqlite"))
    initialize_schema()
    job = dict(id=str(uuid4()), model="fixture", sample="synthetic", digest="fixed")
    (root / "benchmark-test.json").write_text(json.dumps([job]))
    with connect() as db:
        db.execute("INSERT INTO reviews(id,document) VALUES(%s,%s)", (job["id"], b"fake"))
    return job


def test_benchmark_does_not_claim_wrong_job(session):
    with connect() as db:
        assert claim(db, str(uuid4())) is None
        assert db.execute("SELECT status,attempts FROM reviews").fetchone() == ("queued", 0)


@pytest.mark.parametrize(
    ("state", "error", "count", "expected"),
    [
        ("failed", "CONNECTION_REFUSED", 1, "queued"),
        ("failed", "INFERENCE_TIMEOUT", 1, "failed"),
        ("failed", "CONNECTION_REFUSED", 3, "failed"),
        ("paused", None, 1, "paused"),
        ("complete", None, 1, "complete"),
    ],
)
def test_bounded_recovery(session, state, error, count, expected):
    with connect() as db:
        db.execute("UPDATE reviews SET status=%s,error=%s,attempts=%s", (state, error, count))
        with worker_lock(db) as held:
            assert held and not supervisor.requeue_disconnects([session])
        assert supervisor.requeue_disconnects([session])
        assert db.execute("SELECT status,attempts,acknowledged FROM reviews").fetchone() == (
            expected,
            count,
            0,
        )


def test_controller_crash_resumes_once(session, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(supervisor, "ensure_server", lambda *a: {"fixture": "fixed"})
    monkeypatch.setattr(supervisor.time, "sleep", lambda _: None)

    def launch(*args, **kwargs):
        with connect() as db, worker_lock(db) as held:
            assert held
            job = claim(db, session["id"])
            calls.append(job[2])
            if len(calls) == 2:
                db.execute("UPDATE reviews SET status='paused'")
        code = int(len(calls) == 1)
        return SimpleNamespace(returncode=code, poll=lambda: code)

    monkeypatch.setattr(supervisor.subprocess, "Popen", launch)
    supervisor.supervise("test")
    assert calls == [1, 2]
    with connect() as db:
        assert db.execute("SELECT code FROM incidents").fetchall() == [("WORKER_INTERRUPTED",)]
    status = json.loads((tmp_path / "runs/benchmark-test.status.json").read_text())
    assert status["jobs"][0]["status"] == "paused"


def test_changed_digest_stops_before_claim(session, monkeypatch):
    monkeypatch.setattr(supervisor, "ensure_server", lambda *a: {"fixture": "changed"})
    with pytest.raises(RuntimeError, match="differs"):
        supervisor.supervise("test")
    with connect() as db:
        assert db.execute("SELECT attempts FROM reviews").fetchone() == (0,)
