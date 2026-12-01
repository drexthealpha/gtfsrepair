"""The public API, the pages, and the internal routes a runner uses."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from gtfsrepair import __version__
from gtfsrepair.api.faults import check_fault
from gtfsrepair.api.health import Health
from gtfsrepair.api.limits import ActionLimit, check_jobs
from gtfsrepair.api.verify import run_verify
from gtfsrepair.api.web import web_folder
from gtfsrepair.config import Settings
from gtfsrepair.errors import (
    BadRequestError,
    FeedTooLargeError,
    GtfsRepairError,
    JobNotFoundError,
)
from gtfsrepair.http.client import make_client, require_public
from gtfsrepair.orchestrator.queue import Queue, size_class
from gtfsrepair.orchestrator.remote import TOKEN_HEADER, TOKEN_LIFE_S, token_ok
from gtfsrepair.protocol import Checkpoint, JobRequest, JobStatus
from gtfsrepair.repairs.changes import expand, read_changes
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from gtfsrepair.validator.runner import sha256_file

FILES = frozenset(
    {"input.zip", "output.zip", "changes.json", "certificate.json", "agency_decisions.json"}
)
PAGE = 200
MAX_UPLOAD = 200_000_000


class Service:
    """The parts every route shares."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.data / "gtfsrepair.db")
        self.blobs = BlobStore(settings.data / "blobs")
        self.queue = Queue(settings, self.db)
        self.health = Health(self.db)
        self.actions = ActionLimit()

    def now(self) -> float:
        """Return the clock a token's life is measured with."""
        return time.time()

    def owner(self, request: Request) -> str:
        """Return a short hash of the client address, so that no address is stored."""
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        host = forwarded or (request.client.host if request.client else "unknown")
        return hashlib.sha256(host.encode()).hexdigest()[:16]

    def files_of(self, job_id: str) -> dict[str, str]:
        """Return the delivered files of a finished job."""
        files: dict[str, str] = self.db.job(job_id)["result"].get("files", {})
        return files

    def blob_of(self, job_id: str, name: str) -> Path:
        """Return one delivered file of a finished job."""
        digest = self.files_of(job_id).get(name, "")
        if name not in FILES or not digest:
            raise JobNotFoundError(name)
        return self.blobs.path(digest)


def feed_size(url: str) -> int:
    """Ask the server how large the feed is; unknown counts as small and the cap still holds."""
    try:
        with make_client() as client:
            reply = client.head(url)
        return int(reply.headers.get("content-length") or 0)
    except (httpx.HTTPError, ValueError, GtfsRepairError):
        return 0


def make_app(settings: Settings | None = None) -> FastAPI:
    """Build the app."""
    service = Service(settings or Settings.from_env())

    @asynccontextmanager
    async def life(_app: FastAPI) -> AsyncIterator[None]:
        service.queue.start()
        yield
        service.health.stopping = True
        service.queue.stop()

    app = FastAPI(title="gtfsrepair", version=__version__, lifespan=life)
    app.state.service = service
    _add_errors(app)
    _add_health(app, service)
    _add_jobs(app, service)
    _add_actions(app, service)
    _add_internal(app, service)
    _add_pages(app)
    return app


def _add_errors(app: FastAPI) -> None:
    """One error shape for every failure."""

    @app.exception_handler(GtfsRepairError)
    async def known(_request: Request, exc: GtfsRepairError) -> JSONResponse:
        return JSONResponse(exc.as_dict(), exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(BadRequestError().as_dict(), BadRequestError.status)

    @app.exception_handler(Exception)
    async def unknown(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(GtfsRepairError().as_dict(), GtfsRepairError.status)

    @app.middleware("http")
    async def headers(request: Request, call: Callable[[Request], Awaitable[Response]]) -> Response:
        reply = await call(request)
        reply.headers["x-content-type-options"] = "nosniff"
        reply.headers["referrer-policy"] = "no-referrer"
        return reply


def _add_health(app: FastAPI, service: Service) -> None:
    @app.get("/health/liveliness")
    def liveliness() -> JSONResponse:
        stopping = service.health.stopping
        return JSONResponse({"alive": not stopping}, 503 if stopping else 200)

    @app.get("/health/readiness")
    def readiness() -> JSONResponse:
        state = service.health.readiness()
        return JSONResponse(state, 200 if state["ready"] else 503)

    @app.get("/health/models")
    def models() -> dict[str, Any]:
        return service.health.models()

    @app.get("/api/version")
    def version() -> dict[str, Any]:
        here = service.settings
        return {
            "commit": here.commit,
            "image": here.image,
            "repo": here.repo,
            "validator": service.health.validator(),
        }


def _add_jobs(app: FastAPI, service: Service) -> None:
    @app.post("/api/jobs", status_code=202)
    async def create(request: Request, fault: str = "") -> dict[str, str]:
        try:
            body = await request.json()
            job = JobRequest.model_validate(body if not fault else {**body, "fault": fault})
        except (ValidationError, ValueError, TypeError) as exc:
            raise BadRequestError from exc
        check_fault(job)
        require_public(job.feed_url)
        owner = service.owner(request)
        key = request.headers.get("idempotency-key", "")
        job_id = job_id_for(owner, key)
        if key and service.db.rows("SELECT 1 FROM jobs WHERE job_id = ?", job_id):
            return {"job_id": job_id, "url": f"/jobs/{job_id}"}
        check_jobs(service.db, owner, service.settings.jobs_per_day)
        size = size_class(feed_size(job.feed_url))
        return add_job(service, owner, job.model_dump() | {"size": size}, size, job_id)

    @app.post("/api/uploads", status_code=202)
    async def upload(
        request: Request,
        feed: Annotated[UploadFile, File()],
        name: Annotated[str, Form()] = "",
    ) -> dict[str, str]:
        owner = service.owner(request)
        check_jobs(service.db, owner, service.settings.jobs_per_day)
        with tempfile.NamedTemporaryFile(dir=service.blobs.root, delete=False) as part:
            total = 0
            while block := await feed.read(1 << 20):
                total += len(block)
                if total > MAX_UPLOAD:
                    raise FeedTooLargeError(name)
                part.write(block)
        digest = service.blobs.put(Path(part.name), move=True)
        size = size_class(total)
        return add_job(service, owner, {"upload": digest, "size": size, "name": name[:200]}, size)

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> dict[str, Any]:
        found = service.db.job(job_id)
        keep = ("job_id", "status", "place", "result", "created_at")
        request = {k: v for k, v in found["request"].items() if k in {"feed_url", "name", "fault"}}
        return {name: found[name] for name in keep} | {"request": request}

    @app.get("/api/jobs/{job_id}/events")
    def events(job_id: str, after: int = 0) -> list[dict[str, Any]]:
        service.db.job(job_id)
        return [item.model_dump() for item in service.db.events(job_id, after)]

    @app.get("/api/jobs/{job_id}/trace")
    def trace(job_id: str) -> dict[str, Any]:
        found = service.db.job(job_id)
        return {
            "job_id": job_id,
            "status": found["status"],
            "place": found["place"],
            "nodes": service.db.checkpoints(job_id),
        }

    @app.get("/api/jobs/{job_id}/changes")
    def changes(job_id: str, start: int = 0) -> dict[str, Any]:
        rules, lines = read_changes(service.blob_of(job_id, "changes.json"))
        texts = service.db.job(job_id)["result"].get("explanations", {})
        page = []
        for index, line in enumerate(lines):
            if index >= start + PAGE:
                break
            if index >= start:
                change = expand(line, rules)
                page.append(change.model_copy(update={"explanation": texts.get(line["id"], "")}))
        return {"start": start, "changes": [item.model_dump() for item in page]}

    @app.get("/api/jobs/{job_id}/files/{name}")
    def file(job_id: str, name: str) -> FileResponse:
        path = service.blob_of(job_id, name)
        kind = "application/zip" if name.endswith(".zip") else "application/json"
        return FileResponse(path, filename=f"{job_id}-{name}", media_type=kind)


def job_id_for(owner: str, key: str) -> str:
    """Return a new job id; the same user and idempotency key give the same id."""
    if not key:
        return f"j_{uuid.uuid4().hex[:12]}"
    return f"j_{hashlib.sha256(f'{owner}|{key}'.encode()).hexdigest()[:12]}"


def add_job(
    service: Service, owner: str, request: dict[str, Any], size: str, job_id: str = ""
) -> dict[str, str]:
    """Add a job; a feed too large for the box goes to a runner."""
    job_id = job_id or job_id_for(owner, "")
    service.db.add_job(job_id, owner, request)
    service.db.add_event(job_id, "queue", "Waiting for a worker.")
    if size == "runner":
        if not service.settings.can_dispatch:
            raise FeedTooLargeError(job_id)
        service.queue.send_to_runner(job_id)
    return {"job_id": job_id, "url": f"/jobs/{job_id}"}


def _add_actions(app: FastAPI, service: Service) -> None:
    @app.post("/api/jobs/{job_id}/kill")
    def kill(job_id: str, request: Request) -> dict[str, str]:
        service.actions.check(service.owner(request))
        service.queue.kill(job_id)
        return {"status": JobStatus.KILLED}

    @app.post("/api/jobs/{job_id}/resume")
    def resume(job_id: str, request: Request) -> dict[str, str]:
        service.actions.check(service.owner(request))
        service.queue.resume(job_id)
        return {"status": JobStatus.QUEUED}

    @app.post("/api/jobs/{job_id}/verify")
    def verify(job_id: str, request: Request) -> dict[str, Any]:
        service.actions.check(service.owner(request))
        paths = {name: service.blob_of(job_id, name) for name in FILES}
        return run_verify(paths)

    @app.post("/api/jobs/{job_id}/feedback/{change_id}")
    def feedback(job_id: str, change_id: str, request: Request) -> dict[str, bool]:
        service.actions.check(service.owner(request))
        service.db.job(job_id)
        service.db.add_feedback(job_id, change_id[:40])
        return {"logged": True}


def _add_internal(app: FastAPI, service: Service) -> None:
    """Routes for one job, opened by that job's own token."""
    root = "/internal/jobs/{job_id}"

    def check(job_id: str, request: Request) -> dict[str, Any]:
        given = request.headers.get(TOKEN_HEADER, "")
        if not token_ok(service.settings.worker_secret, job_id, given):
            raise JobNotFoundError(job_id)
        job = service.db.job(job_id)
        now = service.now()
        if job["place"] != "runner" or now > float(job["dispatched_at"]) + TOKEN_LIFE_S:
            raise JobNotFoundError(job_id)
        return job

    @app.post(root + "/claim")
    def claim(job_id: str, request: Request) -> dict[str, Any]:
        job = check(job_id, request)
        return {"job_id": job_id, "request": job["request"]}

    @app.get(root + "/checkpoints")
    def find(request: Request, job_id: str, round: int, node: str, inputs: str) -> Any:
        check(job_id, request)
        point = service.db.checkpoint(job_id, round, node, inputs)
        ready = point is not None and service.blobs.has(point.output_sha256)
        return point.model_dump() if point and ready else None

    @app.post(root + "/checkpoints")
    def save(job_id: str, point: Checkpoint, request: Request) -> dict[str, bool]:
        check(job_id, request)
        if point.job_id != job_id:
            raise BadRequestError
        return {"stored": service.db.add_checkpoint(point)}

    @app.post(root + "/events")
    def event(job_id: str, request: Request, body: dict[str, str]) -> dict[str, bool]:
        check(job_id, request)
        service.db.add_event(job_id, body.get("node", "")[:80], body.get("text", "")[:500])
        return {"stored": True}

    @app.head(root + "/blobs/{digest}")
    def has_blob(job_id: str, digest: str, request: Request) -> Response:
        check(job_id, request)
        return Response(status_code=200 if service.blobs.has(digest) else 404)

    @app.get(root + "/blobs/{digest}")
    def get_blob(job_id: str, digest: str, request: Request) -> FileResponse:
        check(job_id, request)
        if not service.blobs.has(digest):
            raise JobNotFoundError(digest)
        return FileResponse(service.blobs.path(digest))

    @app.put(root + "/blobs/{digest}")
    async def put_blob(job_id: str, digest: str, request: Request) -> dict[str, bool]:
        check(job_id, request)
        with tempfile.NamedTemporaryFile(dir=service.blobs.root, delete=False) as part:
            async for block in request.stream():
                part.write(block)
        path = Path(part.name)
        if sha256_file(path) != digest:
            path.unlink()
            raise BadRequestError(digest)
        service.blobs.put(path, move=True)
        return {"stored": True}

    @app.post(root + "/finish")
    def finish(job_id: str, request: Request, body: dict[str, Any]) -> dict[str, bool]:
        check(job_id, request)
        status = JobStatus(body["status"])
        service.db.set_job(job_id, status=status, result=json.dumps(body["result"]))
        return {"stored": True}


def _add_pages(app: FastAPI) -> None:
    web = web_folder()

    @app.get("/jobs/{job_id}", include_in_schema=False)
    def job_page(job_id: str) -> FileResponse:
        del job_id
        return FileResponse(web / "job.html")

    @app.get("/jobs/{job_id}/trace", include_in_schema=False)
    def trace_page(job_id: str) -> FileResponse:
        del job_id
        return FileResponse(web / "trace.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def icon() -> RedirectResponse:
        return RedirectResponse("/icon.svg")

    app.mount("/", StaticFiles(directory=web, html=True), name="web")


def main() -> int:
    """Start the server."""
    import uvicorn  # noqa: PLC0415 - only the server process needs it

    from gtfsrepair.jsonlog import setup_logging  # noqa: PLC0415

    setup_logging()
    port = int(os.environ.get("PORT") or 8080)
    uvicorn.run(make_app(), host="0.0.0.0", port=port, log_config=None)  # noqa: S104 - container
    return 0


if __name__ == "__main__":
    sys.exit(main())
