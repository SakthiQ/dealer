"""Reviewer HTTP endpoints and the same-origin dashboard."""

import os
import secrets
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

from agents.corrections import Correction
from agents.ingestion import ingest
from backend.config import PROJECT_DIR
from backend.database import connect, initialize_schema
from backend.limits import (
    check_daily_reviews,
    check_login_allowed,
    client_address,
    record_failed_login,
)
from backend.operations import router


def authenticate(request: Request, credentials: HTTPBasicCredentials = Depends(HTTPBasic())):
    client = client_address(request)
    check_login_allowed(client)
    request.state.editable = credentials.username == "reviewer"
    if credentials.username == "viewer" and os.environ.get("VIEW_PASSWORD"):
        if not secrets.compare_digest(credentials.password.encode(), os.environ["VIEW_PASSWORD"].encode()):
            record_failed_login(client)
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
        route = request.scope["route"].path.removeprefix("/api")
        if request.method != "GET" or route not in {
            "/", "/operations", "/issues/{number}", "/reviews/{identifier}/events"
        }:
            raise HTTPException(403)
        return
    secret = os.environ["REVIEW_PASSWORD"]
    if (
        not secret
        or credentials.username != "reviewer"
        or not secrets.compare_digest(secret.encode(), credentials.password.encode())
    ):
        record_failed_login(client)
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_schema()
    yield


app = FastAPI(dependencies=[Depends(authenticate)], openapi_url=None, lifespan=lifespan)


# Vercel Functions reject request bodies over 4.5 MB before they reach the app.
MAX_PDF_BYTES = 4 * 1024 * 1024

routes = APIRouter()
routes.include_router(router)

FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"
app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets", check_dir=False), name="assets")


@app.get("/")
def dashboard():
    page = FRONTEND_DIST / "index.html"
    if not page.is_file():
        raise HTTPException(503, "Build the dashboard with npm run build in frontend.")
    return FileResponse(page)


@routes.post("/reviews", status_code=202)
async def submit(request: Request):
    if request.headers.get("content-type") != "application/pdf":
        raise HTTPException(415)
    data = bytearray()
    async for segment in request.stream():
        if len(data) + len(segment) > MAX_PDF_BYTES:
            raise HTTPException(413, "Choose a PDF of 4 MB or less.")
        data.extend(segment)
    if not data.startswith(b"%PDF-"):
        raise HTTPException(422)
    identifier = uuid4()
    with connect() as db:
        check_daily_reviews(db)
        db.execute("INSERT INTO reviews(id,document) VALUES (%s,%s)", (identifier, bytes(data)))
    return {"id": identifier}


@routes.get("/reviews")
def history():
    with connect() as db:
        rows = db.execute("SELECT id,created,status FROM reviews ORDER BY created DESC LIMIT 50").fetchall()
    return [{"id": i, "created": created, "status": status} for i, created, status in rows]


@routes.get("/reviews/{identifier}")
def read(identifier: UUID):
    with connect() as db:
        row = db.execute("SELECT status,report,error,note FROM reviews WHERE id=%s", (identifier,)).fetchone()
    if not row:
        raise HTTPException(404)
    return dict(zip(("status", "report", "error", "note"), row, strict=True))


@routes.post("/reviews/{identifier}/note")
async def record_note(identifier: UUID, request: Request):
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(415)
    note = await request.json()
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
        raise HTTPException(422)
    with connect() as db:
        row = db.execute(
            """UPDATE reviews SET note=%s,reviewed_at=now()
            WHERE id=%s AND report IS NOT NULL AND note IS NULL RETURNING id""",
            (note, identifier),
        ).fetchone()
    if not row:
        raise HTTPException(409)
    return {"saved": True}


@routes.get("/reviews/{identifier}/chunks")
def chunks(identifier: UUID):
    with connect() as db:
        row = db.execute(
            "SELECT document FROM reviews WHERE id=%s AND report IS NOT NULL", (identifier,)
        ).fetchone()
    if not row:
        raise HTTPException(404)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "source.pdf"
        path.write_bytes(row[0])
        return ingest(path).chunks


@routes.post("/reviews/{identifier}/correct", status_code=202)
def correct(identifier: UUID, correction: Correction):
    child = uuid4()
    with connect() as db:
        check_daily_reviews(db)
        row = db.execute(
            """INSERT INTO reviews(id,document,parent_id,correction)
              SELECT %s,document,id,%s::jsonb FROM reviews WHERE id=%s AND report IS NOT NULL
              AND status IN ('paused','complete','partial') RETURNING id""",
            (child, correction.model_dump_json(), identifier),
        ).fetchone()
    if not row:
        raise HTTPException(409)
    return {"id": child}


@routes.post("/reviews/{identifier}/resume", status_code=202)
def resume(identifier: UUID, request: Request):
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(415)
    with connect() as db:
        row = db.execute(
            """UPDATE reviews SET status='queued',acknowledged=true,attempts=0
                         WHERE id=%s AND status='paused' RETURNING id""",
            (identifier,),
        ).fetchone()
    if not row:
        raise HTTPException(409)
    return {"id": identifier}


# Existing clients and Compose health checks use the original paths.
app.include_router(routes)
app.include_router(routes, prefix="/api")
