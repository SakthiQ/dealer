import subprocess
import sys
from uuid import uuid4

import pytest

from backend.database import connect, initialize_schema
from backend.recovery import claim, worker_lock
from backend.telemetry import Trace, TracedModel, inspect_events, read_events


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite"
    monkeypatch.setenv("DEAL_LOCAL_DB", str(path))
    monkeypatch.setenv("REVIEW_PASSWORD", "fixture")
    monkeypatch.setenv("VIEW_PASSWORD", "observer")
    initialize_schema()
    return path


def test_interruption_and_recovery(db_path, tmp_path):
    key = str(uuid4())
    with connect() as db:
        db.execute("INSERT INTO reviews(id,document) VALUES(%s,%s)", (key, b"fixture"))
    script = """
import os,sys
from pathlib import Path
from backend.telemetry import Trace,TracedModel
from backend.database import connect
from backend.recovery import worker_lock,claim
from backend.domain.extraction_io import ExtractionOutput
root=Path(sys.argv[1])
class Model:
    def invoke(self,prompt,schema,*,purpose):
        with (root/'calls').open('a') as f:print(purpose,file=f)
        if purpose=='extract.G2' and sys.argv[2]=='stop':
            os._exit(37)
        return schema(terms=[])
with connect() as db,worker_lock(db) as held:
    assert held
    run=claim(db)[0]
    trace=Trace(root,run,'local')
    model=TracedModel(Model(),trace,{'policy':'1'},True)
    for stage in ['extract.G1','extract.G1.expanded','extract.G2']:
        model.invoke('private',ExtractionOutput,purpose=stage)
    db.execute("UPDATE reviews SET status='complete' WHERE id=%s",(run,))
"""
    args = [sys.executable, "-c", script, str(tmp_path)]
    assert subprocess.run([*args, "stop"]).returncode == 37
    path = tmp_path / key / "events.jsonl"
    summary = inspect_events(read_events(path))
    assert summary["status"] == "UNFINISHED" and summary["stage"] == "extract.G2"
    assert summary["error"] is None
    subprocess.run([*args, "resume"], check=True)
    assert (tmp_path / "calls").read_text().splitlines() == [
        "extract.G1",
        "extract.G1.expanded",
        "extract.G2",
        "extract.G2",
    ]
    assert "private" not in path.read_text()
    with connect() as db:
        assert db.execute("SELECT status,attempts FROM reviews").fetchone() == ("complete", 2)
        assert db.execute("SELECT code FROM incidents").fetchall() == [("WORKER_INTERRUPTED",)]


def test_model_timeout_is_sanitized(tmp_path):
    class Model:
        def invoke(self, *args, **kwargs):
            raise TimeoutError("secret token")

    trace = Trace(tmp_path, "run", "test")
    with pytest.raises(TimeoutError):
        TracedModel(Model(), trace, {}, False).invoke("private PDF", dict, purpose="extract.G2")
    path = trace.folder / "events.jsonl"
    assert inspect_events(read_events(path))["error"] == "INFERENCE_TIMEOUT"
    assert "secret" not in path.read_text() and "private" not in path.read_text()


def test_lock_limit_and_pause(db_path):
    with connect() as db, worker_lock(db) as held, connect() as other, worker_lock(other) as second:
        assert held and not second
        for status, n in [("paused", 1), ("running", 3)]:
            db.execute("INSERT INTO reviews(id,status,attempts) VALUES(%s,%s,%s)", (uuid4(), status, n))
        assert claim(db) is None
        assert db.execute("SELECT count(*) FROM reviews WHERE status='paused'").fetchone() == (1,)
        assert db.execute("SELECT error FROM reviews WHERE status='failed'").fetchone() == ("RESTART_LIMIT",)


def test_issue_access_and_history(db_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from backend.api import app

    with TestClient(app) as c:
        c.auth = ("viewer", "observer")
        view = c.get("/operations").json()
        assert len(view["issues"]) == 8 and not view["editable"]
        assert c.post("/issues", json={}).status_code == 403
        assert c.get("/reviews").status_code == 403
        c.auth = ("reviewer", "fixture")
        issue = view["issues"][0]
        url = f"/issues/{issue['id']}"
        data = issue["body"]
        data.update(reason="Triage update", owner="Test owner")
        assert c.patch(url + "?version=1", json=data).status_code == 200
        assert c.patch(url + "?version=1", json=data).status_code == 409
        assert len(c.get(url).json()) == 2
        assert c.patch(url + "?version=2", json={**data, "status": "VERIFIED"}).status_code == 422
        run = uuid4()
        with connect() as db:
            db.execute("INSERT INTO reviews(id,status,attempts) VALUES(%s,'failed',1)", (run,))
        path = f"/reviews/{run}/retry?key="
        key = str(uuid4())
        for _ in range(2):
            assert c.post(path + key, json={}).status_code == 200
        assert c.post(path + str(uuid4()), json={}).status_code == 409
        assert c.post(f"/reviews/{run}/resume", json={}).status_code == 409


def test_worker_review(db_path, tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from pathlib import Path

    from fastapi.testclient import TestClient

    from agents.risk_summary import Proposal
    from backend import worker
    from backend.api import app
    from backend.domain.extraction_io import EvidenceOutput, ExtractionOutput, ModelTerm
    from backend.domain.taxonomy import TERMS_BY_KEY

    monkeypatch.setenv("DEAL_CHECKPOINT_DIR", str(tmp_path))
    calls = []

    class Fake:
        model = "fixture"

        def invoke(self, prompt, schema, *, purpose):
            calls.append(purpose)
            if schema is Proposal:
                return Proposal(risks=[], recommendation="approve")
            if schema is ExtractionOutput:
                return schema(
                    terms=[
                        ModelTerm(key=k, status="missing")
                        for k, s in TERMS_BY_KEY.items()
                        if s.group == purpose.split(".")[1]
                    ]
                )
            return EvidenceOutput(result="absent", sections_searched=["Agreement"])

    monkeypatch.setattr(worker, "make_llm", lambda *a: Fake())
    with TestClient(app) as c:
        c.auth = ("reviewer", "fixture")
        data = Path("samples/normal_northwind/deal.pdf").read_bytes()
        run = c.post("/reviews", content=data, headers={"content-type": "application/pdf"}).json()["id"]
        assert worker.process_one()
        path = "/reviews/" + run
        result = c.get(path).json()
        assert result["status"] == "paused", result["error"]
        events = c.get(path + "/events").json()
        assert events["summary"]["status"] == "PAUSED"
        assert len(result["report"]["rule_results"]) == 12
        assert not worker.process_one()
        # Exercise a real two-period source correction on a disposable copy.
        source = next(
            chunk
            for chunk in c.get(path + "/chunks").json()
            if "Maximum Leverage Ratio." in chunk["text"] and "3.25:1.00" in chunk["text"]
        )
        ref = {"chunk_id": source["chunk_id"], "quote": source["text"]}
        change = {
            **ref,
            "key": "max_leverage_ratio",
            "value_text": "3.50:1.00",
            "reviewer": "Fixture reviewer",
            "justification": "Confirmed both periods against the source.",
            "schedule": [
                {
                    **ref,
                    "value_text": "3.50:1.00",
                    "applies": "The Leverage Ratio shall not exceed 3.50:1.00",
                },
                {**ref, "value_text": "3.25:1.00", "applies": "after December 31, 2028"},
            ],
        }
        child = c.post(path + "/correct", json=change)
        assert child.status_code == 202
        assert worker.process_one()
        child_path = "/reviews/" + child.json()["id"]
        revision = c.get(child_path).json()
        assert revision["status"] == "paused", revision["error"]
        prior = {r["rule_id"]: r["verdict"] for r in result["report"]["rule_results"]}
        updated = {r["rule_id"]: r["verdict"] for r in revision["report"]["rule_results"]}
        assert prior["CR-02"] == "needs_human_review"
        assert updated == {**prior, "CR-02": "pass"}
        assert c.get(path).json()["report"] == result["report"]
        assert revision["report"]["corrections"][0]["schedule"] == change["schedule"]
        path = child_path
        before = len(calls)
        assert c.post(path + "/resume", json={}).status_code == 202
        assert c.post(path + "/resume", json={}).status_code == 409
        assert worker.process_one()
        assert c.get(path).json()["status"] == "complete"
        assert c.post(path + "/resume", json={}).status_code == 409
        assert before == len(calls)


def test_compare_bad_findings():
    from types import SimpleNamespace

    from backend.compare import compare

    doc = SimpleNamespace(sha256="fixture", chunks=[])
    row = {"rule_id": "R1", "verdict": "pass", "evidence": [{"chunk_id": "bad", "quote": "bad"}]}
    result = compare(
        {"status": "paused", "document": {"sha256": "fixture"}, "rule_results": [row, row]},
        {"rules": {"R1": {"verdict": "fail"}, "R2": {"verdict": "pass"}}},
        doc,
    )
    assert {"RUN_PAUSED", "DUPLICATE R1", "FALSE_PASS R1", "UNSUPPORTED_CITATION R1", "MISSING R2"} <= set(
        result["errors"]
    )


def test_worker_kill_then_resume_graph(db_path, tmp_path, monkeypatch):
    from pathlib import Path

    key = str(uuid4())
    with connect() as db:
        db.execute(
            "INSERT INTO reviews(id,document) VALUES(%s,%s)",
            (key, Path("samples/normal_northwind/deal.pdf").read_bytes()),
        )
    monkeypatch.setenv("DEAL_CHECKPOINT_DIR", str(tmp_path))
    code = """
import os,sys
from backend import worker
from backend.domain.extraction_io import ExtractionOutput, ModelTerm, EvidenceOutput
from backend.domain.taxonomy import TERMS_BY_KEY

class Simulation:
    model="test"
    def invoke(self,prompt,schema,*,purpose):
        if purpose=="extract.G2" and sys.argv[1]=="stop":
            os._exit(37)
        if purpose=="extract.G1" and sys.argv[1]=="restart":
            raise AssertionError("G1 was repeated")
        if schema is ExtractionOutput:
            return schema(terms=[ModelTerm(key=k,status="missing")
                                 for k,s in TERMS_BY_KEY.items() if s.group==purpose.split(".")[1]])
        return EvidenceOutput(result="absent",sections_searched=["Agreement"])

worker.make_llm=lambda *args:Simulation()
assert worker.process_one()
"""
    args = [sys.executable, "-c", code]
    assert subprocess.run([*args, "stop"], timeout=90).returncode == 37
    subprocess.run([*args, "restart"], timeout=90, check=True)
    with connect() as db:
        status, attempts, report, error = db.execute(
            "SELECT status,attempts,report,error FROM reviews"
        ).fetchone()
        assert (status, attempts) == ("paused", 2), error
        assert len(report["rule_results"]) == 12
        assert db.execute("SELECT stage,code FROM incidents").fetchall() == [
            ("extract.G2", "WORKER_INTERRUPTED")
        ]
    assert len(list(tmp_path.glob("*.json"))) == 1
    assert any(
        row["state"] == "REUSED" and row["stage"] == "extract.G1"
        for row in read_events(tmp_path / key.replace("-", "") / "events.jsonl")
    )

def test_vercel_api_prefix_and_permissions(db_path):
    from fastapi.testclient import TestClient

    from backend.api import app

    with TestClient(app) as client:
        assert client.get("/api/operations").status_code == 401
        client.auth = ("viewer", "observer")
        issue = client.get("/api/operations").json()["issues"][0]
        assert client.get(f"/api/issues/{issue['id']}").status_code == 200
        assert client.get("/api/reviews").status_code == 403
        assert client.post("/api/issues", json={}).status_code == 403
        client.auth = ("reviewer", "fixture")
        response = client.post(
            "/api/reviews", content=b"%PDF-test", headers={"content-type": "application/pdf"}
        )
        assert response.status_code == 202
        job = response.json()["id"]
        assert client.get("/api/reviews").json()[0]["id"] == job
        assert client.get(f"/api/reviews/{job}").json()["status"] == "queued"
        assert client.get("/reviews").json() == client.get("/api/reviews").json()
        client.auth = ("viewer", "observer")
        assert client.get(f"/api/reviews/{job}/events").status_code == 200
        assert client.get(f"/api/reviews/{job}").status_code == 403


def test_upload_limit(db_path):
    from fastapi.testclient import TestClient

    from backend.api import MAX_PDF_BYTES, app

    largest = b"%PDF-".ljust(MAX_PDF_BYTES, b"0")
    headers = {"content-type": "application/pdf"}
    with TestClient(app) as client:
        client.auth = ("reviewer", "fixture")
        assert client.post("/api/reviews", content=largest, headers=headers).status_code == 202
        response = client.post("/api/reviews", content=largest + b"0", headers=headers)
        assert response.status_code == 413
        assert response.json()["detail"] == "Choose a PDF of 4 MB or less."
        assert len(client.get("/api/reviews").json()) == 1
