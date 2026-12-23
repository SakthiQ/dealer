"""Authenticated operations read models and versioned issue updates."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from backend.database import connect
from backend.issues import STATES, Issue, transition
from backend.telemetry import inspect_events

router = APIRouter()


def stamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def require_json(request):
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415)


@router.get("/operations")
def overview(request: Request):
    with connect() as db:
        bugs = db.execute("SELECT id,body,version,updated FROM issues ORDER BY id DESC").fetchall()
        incidents = db.execute("""SELECT id,review_id,issue_id,stage,code,recorded FROM incidents
                              ORDER BY id DESC LIMIT 100""").fetchall()
        jobs = db.execute("""SELECT id,status,created,attempts,heartbeat,error FROM reviews
                           ORDER BY created DESC LIMIT 100""").fetchall()
        runs = []
        for identifier, status, created, attempts, heartbeat, error in jobs:
            last = db.execute(
                "SELECT body FROM review_events WHERE review_id=%s ORDER BY seq DESC LIMIT 1", (identifier,)
            ).fetchone()
            event = last[0] if last else {}
            age = (datetime.now(UTC) - stamp(heartbeat)).total_seconds() if heartbeat else None
            stale = status == "running" and (age is None or age > 60)
            runs.append(
                dict(
                    id=identifier,
                    status="stale" if stale else status,
                    created=stamp(created),
                    attempts=attempts,
                    heartbeat=stamp(heartbeat) if heartbeat else None,
                    error=error,
                    model=event.get("model"),
                    stage=event.get("stage"),
                    updated=event.get("timestamp"),
                )
            )
    return dict(
        editable=request.state.editable,
        states=STATES,
        runs=runs,
        issues=[dict(id=i, body=b, version=v, updated=stamp(u)) for i, b, v, u in bugs],
        incidents=[
            dict(id=i, review=r, issue=b, stage=s, code=c, recorded=stamp(t))
            for i, r, b, s, c, t in incidents
        ],
    )


@router.get("/reviews/{identifier}/events")
def events(identifier: UUID, after: int = 0):
    with connect() as db:
        if not db.execute("SELECT 1 FROM reviews WHERE id=%s", (identifier,)).fetchone():
            raise HTTPException(404)
        rows = db.execute(
            "SELECT seq,body FROM review_events WHERE review_id=%s ORDER BY seq", (identifier,)
        ).fetchall()
    return dict(
        summary=inspect_events([r[1] for r in rows]), events=[dict(seq=i, **e) for i, e in rows if i > after]
    )


@router.post("/reviews/{identifier}/retry")
def retry(identifier: UUID, key: UUID, request: Request):
    require_json(request)
    with connect() as db, db.transaction():
        row = db.execute(
            """UPDATE reviews SET status='queued',retry_key=%s,error=NULL
            WHERE id=%s AND status='failed' AND attempts<3 AND coalesce(error,'') NOT IN
            ('ValueError','ValidationError','RESTART_LIMIT') AND (retry_key IS NULL OR retry_key<>%s)
            RETURNING id""",
            (key, identifier, key),
        ).fetchone()
        if (
            not row
            and not db.execute(
                "SELECT id FROM reviews WHERE id=%s AND retry_key=%s", (identifier, key)
            ).fetchone()
        ):
            raise HTTPException(409, "Only eligible failed reviews with attempts remaining can be retried.")
    return {"id": identifier}


@router.get("/issues/{number}")
def history(number: int):
    with connect() as db:
        rows = db.execute(
            """SELECT version,actor,changed,body FROM issue_history WHERE issue_id=%s
                           ORDER BY version DESC""",
            (number,),
        ).fetchall()
    if not rows:
        raise HTTPException(404)
    return [dict(version=v, actor=a, time=stamp(t), body=b) for v, a, t, b in rows]


@router.post("/issues")
def create_issue(item: Issue, request: Request, incident: int | None = None):
    require_json(request)
    if item.status != "RECORDED":
        raise HTTPException(422, "New issues start at RECORDED.")
    with connect() as db, db.transaction():
        data = item.model_dump_json()
        number = db.execute("INSERT INTO issues(body) VALUES(%s::jsonb) RETURNING id", (data,)).fetchone()[0]
        db.execute(
            """INSERT INTO issue_history(issue_id,version,actor,body)
                     VALUES(%s,1,'reviewer',%s::jsonb)""",
            (number, data),
        )
        if incident is not None:
            link(db, incident, number)
    return {"id": number}


def link(db, incident, number):
    if not db.execute(
        """UPDATE incidents SET issue_id=%s WHERE id=%s AND issue_id IS NULL
        AND EXISTS(SELECT 1 FROM issues WHERE id=%s) RETURNING id""",
        (number, incident, number),
    ).fetchone():
        raise HTTPException(409, "Refresh the incident list and check the issue number.")


@router.post("/incidents/{incident}/link")
def associate(incident: int, number: int, request: Request):
    require_json(request)
    with connect() as db:
        link(db, incident, number)
    return {"id": number}


@router.patch("/issues/{number}")
def update_issue(number: int, version: int, item: Issue, request: Request):
    require_json(request)
    data = item.model_dump_json()
    with connect() as db, db.transaction():
        old = db.execute("SELECT body FROM issues WHERE id=%s", (number,)).fetchone()
        if not old:
            raise HTTPException(404)
        try:
            transition(old[0]["status"], item.status)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not db.execute(
            """UPDATE issues SET version=version+1,updated=now(),body=%s::jsonb
            WHERE id=%s AND version=%s RETURNING id""",
            (data, number, version),
        ).fetchone():
            raise HTTPException(409, "Another edit was saved. Reopen the issue before updating.")
        db.execute(
            """INSERT INTO issue_history(issue_id,version,actor,body)
             VALUES(%s,%s,'reviewer',%s::jsonb)""",
            (number, version + 1, data),
        )
    return {"id": number}
