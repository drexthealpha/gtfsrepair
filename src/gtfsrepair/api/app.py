"""The public API, the pages, and the internal routes a runner uses."""

from __future__ import annotations

import gc
import hashlib
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.background import BackgroundTask
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from gtfsrepair import __version__
from gtfsrepair.api.faults import check_fault
from gtfsrepair.api.health import Health
from gtfsrepair.api.limits import RateLimit
from gtfsrepair.api.verify import run_verify
from gtfsrepair.api.web import web_folder
from gtfsrepair.config import Settings
from gtfsrepair.errors import (
    BadRequestError,
    FeedTooLargeError,
    GtfsRepairError,
    JobNotFoundError,
    JobRunningError,
    KeyRequiredError,
    KeyReusedError,
    MethodNotAllowedError,
    RouteNotFoundError,
    UnauthorizedError,
)
from gtfsrepair.http.client import download, make_client, require_address
from gtfsrepair.orchestrator.graph import warm
from gtfsrepair.orchestrator.queue import Queue, size_class
from gtfsrepair.orchestrator.remote import SIGNATURE_HEADER, signature_ok
from gtfsrepair.protocol import Checkpoint, JobRequest, JobStatus
from gtfsrepair.repairs.changes import expand, read_changes
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from gtfsrepair.validator.runner import sha256_file

FILES = frozenset(
    {"input.zip", "output.zip", "changes.json", "certificate.json", "agency_decisions.json"}
)
PAGE = 200
EMPTY_BODY = "The request body is empty."
NOT_JSON = "The request body is not valid JSON."
NOT_OBJECT = "The request body must be a JSON object."
MAX_UPLOAD = 200_000_000
MAX_KEY = 255
SIZING = "sizing"
"""Place of a URL job until its size is known; the queue starts only jobs placed on the box."""
SIZES: dict[str, tuple[float, int]] = {}
SIZE_TTL_S = 600.0


class Service:
    """The parts every route shares."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.data / "gtfsrepair.db", durable=False)
        self.blobs = BlobStore(settings.data / "blobs")
        self.queue = Queue(settings, self.db)
        self.health = Health(self.db)
        self.limits = RateLimit()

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


def sized(url: str) -> int:
    """Return a feed's size, asking its server at most once every 10 minutes."""
    now = time.monotonic()
    known = SIZES.get(url)
    if known is None or now - known[0] > SIZE_TTL_S:
        known = (now, feed_size(url))
        SIZES[url] = known
    return known[1]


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
    _add_errors(app, service)
    _add_create(app, service)
    _add_health(app, service)
    _add_jobs(app, service)
    _add_uploads(app, service)
    _add_actions(app, service)
    _add_internal(app, service)
    _add_pages(app, service)
    return app


def _add_errors(app: FastAPI, service: Service) -> None:
    """One error shape for every failure."""

    @app.exception_handler(GtfsRepairError)
    async def known(_request: Request, exc: GtfsRepairError) -> JSONResponse:
        return JSONResponse(exc.as_dict(), exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
        error = BadRequestError(cause=_cause(exc.errors()))
        return JSONResponse(error.as_dict(), error.status)

    @app.exception_handler(StarletteHTTPException)
    async def routing(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        found: GtfsRepairError = GtfsRepairError()
        allowed = _methods_at(app, request.url.path)
        if exc.status_code == MethodNotAllowedError.status or (
            allowed and request.method not in allowed
        ):
            found = MethodNotAllowedError(metadata={"allowed": allowed})
        elif exc.status_code == RouteNotFoundError.status:
            found = RouteNotFoundError(metadata={"path": request.url.path})
        return JSONResponse(found.as_dict(), found.status, headers=exc.headers)

    @app.exception_handler(Exception)
    async def unknown(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(GtfsRepairError().as_dict(), GtfsRepairError.status)

    app.add_middleware(Headers, service=service)
    app.add_middleware(GZipMiddleware, minimum_size=1024, exclude_content_types=NOT_GZIPPED)


NOT_GZIPPED = (
    "text/event-stream",
    "application/zip",
    "application/x-zip-compressed",
    "application/octet-stream",
)
"""Replies that are compressed already or streamed."""


class Headers:
    """Safety headers on every reply, and the X-RateLimit headers on every API reply.

    A plain ASGI middleware: it only edits the start of the reply.
    """

    def __init__(self, app: ASGIApp, service: Service) -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        api = str(scope["path"]).startswith("/api/")

        async def sending(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["x-content-type-options"] = "nosniff"
                headers["referrer-policy"] = "no-referrer"
                headers.setdefault("cache-control", _cache_rule(str(scope["path"])))
                if api and "x-ratelimit-limit" not in headers:
                    owner = self.service.owner(Request(scope))
                    headers.update(self.service.limits.headers(owner))
            await send(message)

        await self.app(scope, receive, sending)


def _cache_rule(path: str) -> str:
    """Hashed assets never change; pages are checked again; API replies are not kept."""
    if path.startswith("/assets/"):
        return "public, max-age=31536000, immutable"
    return "no-store" if path.startswith("/api/") else "no-cache"


def _methods_at(app: FastAPI, path: str) -> list[str]:
    """Return the methods the API routes take at a path."""
    return sorted(
        method
        for route in app.routes
        if isinstance(route, APIRoute) and route.path_regex.match(path)
        for method in route.methods or ()
    )


def _cause(errors: Sequence[Any]) -> str:
    """Name the first field problem of a request in one sentence."""
    first = errors[0] if errors else {}
    where = [str(part) for part in first.get("loc", ())]
    if where and where[0] in {"body", "query", "path", "header"}:
        where = where[1:]
    field = ".".join(where) or "body"
    return f"Field {field}: {first.get('msg', 'not understood')}."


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
        return _version(service)


def _version(service: Service) -> dict[str, Any]:
    """The running commit, image, repository and validator."""
    here = service.settings
    return {
        "commit": here.commit,
        "image": here.image,
        "repo": here.repo,
        "validator": service.health.validator(),
    }


def _add_create(app: FastAPI, service: Service) -> None:
    """POST /api/jobs, the call every new job makes.

    A plain route in front answers it: it skips the dependency and response steps of the
    documented route, a third of the work of each call. The documented route stays for the schema.
    """

    async def create_job(request: Request) -> Response:
        fault = request.query_params.get("fault", "")
        key = request.headers.get("idempotency-key", "")
        if not key or len(key) > MAX_KEY:
            raise KeyRequiredError
        raw = await request.body()
        if not raw.strip():
            raise BadRequestError(cause=EMPTY_BODY)
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise BadRequestError(cause=NOT_JSON) from exc
        try:
            job = JobRequest.model_validate(body if not fault else {**body, "fault": fault})
        except ValidationError as exc:
            raise BadRequestError(cause=_cause(exc.errors())) from exc
        except TypeError as exc:
            raise BadRequestError(cause=NOT_OBJECT) from exc
        owner = service.owner(request)
        job_id = job_id_for(owner, key)
        digest = hashlib.sha256(raw + fault.encode()).hexdigest()
        if service.db.rows("SELECT 1 FROM jobs WHERE job_id = ?", job_id):
            if service.db.job(job_id)["request"].get("body_sha256") != digest:
                raise KeyReusedError(job_id)
            return JSONResponse({"job_id": job_id, "url": f"/jobs/{job_id}"}, ACCEPTED)
        counted = service.limits.take(owner)
        check_fault(job)
        require_address(job.feed_url)
        request_body = job.model_dump() | {"body_sha256": digest}
        known = SIZES.get(job.feed_url)
        if known is not None and time.monotonic() - known[0] <= SIZE_TTL_S:
            size = size_class(known[1])
            made = add_job(service, owner, request_body | {"size": size}, size, job_id)
            return JSONResponse(made, ACCEPTED, headers=counted)
        service.db.add_job(job_id, owner, request_body, SIZING, "Waiting for a worker.")
        url = f"/jobs/{job_id}"
        sizing = BackgroundTask(place, service, job_id, job.feed_url)
        return JSONResponse(
            {"job_id": job_id, "url": url}, ACCEPTED, headers=counted, background=sizing
        )

    @app.post("/api/jobs", status_code=202)
    async def create(request: Request, fault: str = "") -> Response:
        del fault  # read from the query by create_job
        return await create_job(request)

    app.router.routes.insert(0, Route("/api/jobs", create_job, methods=["POST"]))


def _add_jobs(app: FastAPI, service: Service) -> None:
    @app.get("/api/limits")
    def limits(request: Request) -> dict[str, Any]:
        return service.limits.state(service.owner(request))

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> dict[str, Any]:
        found = service.db.job(job_id)
        keep = ("job_id", "status", "place", "result", "created_at")
        request = {k: v for k, v in found["request"].items() if k in {"feed_url", "name", "fault"}}
        return {name: found[name] for name in keep} | {"request": request}

    @app.get("/api/jobs/{job_id}/events")
    def events(job_id: str, after: int = 0, wait: float = 0) -> list[dict[str, Any]]:
        """Lines after `after`. With `wait`, hold the reply up to that many seconds (at most
        WAIT_S) until a new line comes, so the page sees each line as soon as it is written."""
        deadline = time.monotonic() + min(max(wait, 0.0), WAIT_S)
        while True:
            open_job = service.db.job(job_id)["status"] in OPEN
            found = service.db.events(job_id, after)
            if found or not open_job or time.monotonic() >= deadline:
                return [item.model_dump() for item in found]
            time.sleep(WAIT_STEP_S)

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


def _add_uploads(app: FastAPI, service: Service) -> None:
    @app.post("/api/uploads", status_code=202)
    async def upload(
        request: Request,
        feed: Annotated[UploadFile, File()],
        name: Annotated[str, Form()] = "",
    ) -> dict[str, str]:
        owner = service.owner(request)
        service.limits.take(owner)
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


def job_id_for(owner: str, key: str) -> str:
    """Return a job id; the same user and idempotency key give the same id, so a retry dedupes."""
    if not key:
        return f"j_{uuid.uuid4().hex[:12]}"
    return f"j_{hashlib.sha256(f'{owner}|{key}'.encode()).hexdigest()[:12]}"


def add_job(
    service: Service, owner: str, request: dict[str, Any], size: str, job_id: str = ""
) -> dict[str, str]:
    """Add a job; a feed too large for the box goes to a runner."""
    job_id = job_id or job_id_for(owner, "")
    service.db.add_job(job_id, owner, request, event="Waiting for a worker.")
    service.queue.wake.set()
    if size == "runner":
        if not service.settings.can_dispatch:
            raise FeedTooLargeError(job_id)
        service.queue.send_to_runner(job_id)
    return {"job_id": job_id, "url": f"/jobs/{job_id}"}


def place(service: Service, job_id: str, url: str) -> None:
    """Size a URL job after its reply is sent, then hand it to the box or to a runner.

    The size probe is a network call, so job intake never waits for it.
    """
    size = size_class(sized(url))
    request = service.db.job(job_id)["request"] | {"size": size}
    if size != "runner":
        service.db.set_job(job_id, request=json.dumps(request), place="box")
        service.queue.wake.set()
        return
    service.db.set_job(job_id, request=json.dumps(request))
    if not service.settings.can_dispatch:
        error = FeedTooLargeError(job_id)
        service.db.set_job(job_id, status=JobStatus.FAILED, result=json.dumps(error.as_dict()))
        return
    service.queue.send_to_runner(job_id)


def _add_actions(app: FastAPI, service: Service) -> None:
    @app.post("/api/jobs/{job_id}/kill")
    def kill(job_id: str, request: Request) -> dict[str, str]:
        service.limits.take(service.owner(request))
        service.queue.kill(job_id)
        return {"status": JobStatus.KILLED}

    @app.post("/api/jobs/{job_id}/resume")
    def resume(job_id: str, request: Request) -> dict[str, str]:
        service.limits.take(service.owner(request))
        service.queue.resume(job_id)
        return {"status": JobStatus.QUEUED}

    @app.post("/api/jobs/{job_id}/replay", status_code=202)
    def replay(job_id: str, checkpoint: int, request: Request) -> dict[str, str]:
        owner = service.owner(request)
        service.limits.take(owner)
        found = service.db.job(job_id)
        if found["status"] not in {JobStatus.DONE, JobStatus.FAILED, JobStatus.KILLED}:
            raise JobRunningError(job_id)
        new_id = job_id_for(owner, "")
        request_body = found["request"] | {"replay_of": job_id, "checkpoint": checkpoint}
        service.db.add_job(new_id, owner, request_body)
        service.db.copy_checkpoints(job_id, new_id, checkpoint)
        service.db.add_event(new_id, "queue", f"Replay of {job_id} from checkpoint {checkpoint}.")
        if found["place"] == "runner":
            service.queue.send_to_runner(new_id)
        return {"job_id": new_id, "url": f"/jobs/{new_id}"}

    @app.post("/api/jobs/{job_id}/verify")
    def verify(job_id: str, request: Request) -> dict[str, Any]:
        service.limits.take(service.owner(request))
        paths = {name: service.blob_of(job_id, name) for name in FILES}
        return run_verify(paths)

    @app.post("/api/jobs/{job_id}/feedback/{change_id}")
    def feedback(job_id: str, change_id: str, request: Request) -> dict[str, bool]:
        service.limits.take(service.owner(request))
        service.db.job(job_id)
        service.db.add_feedback(job_id, change_id[:40])
        return {"logged": True}


def _add_internal(app: FastAPI, service: Service) -> None:
    """Routes for one job, opened by that job's own token."""
    root = "/internal/jobs/{job_id}"
    ended = {JobStatus.DONE, JobStatus.FAILED}

    def runner_job(job_id: str) -> dict[str, Any]:
        job = service.db.job(job_id)
        if job["place"] != "runner" or job["status"] in ended:
            raise UnauthorizedError(job_id)
        return job

    def check(job_id: str, request: Request) -> dict[str, Any]:
        job = runner_job(job_id)
        nonce = service.db.challenge_of(job_id)
        given = request.headers.get(SIGNATURE_HEADER, "")
        if not signature_ok(service.settings.worker_secret, job_id, nonce, given):
            raise UnauthorizedError(job_id)
        return job

    @app.post(root + "/hello")
    def hello(job_id: str) -> dict[str, str]:
        runner_job(job_id)
        return {"nonce": service.db.challenge(job_id, secrets.token_hex(16))}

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
        service.db.drop_challenge(job_id)
        return {"stored": True}


def _add_pages(app: FastAPI, service: Service) -> None:
    web = web_folder()

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    def home() -> HTMLResponse:
        return HTMLResponse(_home_page(web, _version(service)))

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


def _home_page(web: Path, version: dict[str, Any]) -> str:
    """The first page with the site facts and demo feeds written in, so it asks for neither."""
    site = json.loads((web / "site.json").read_text(encoding="utf-8")) | version | {"api": ""}
    demos = json.loads((web / "demo_feeds.json").read_text(encoding="utf-8"))
    data = json.dumps({"site": site, "demos": demos}).replace("<", "\\u003c")
    script = f'<script id="boot" type="application/json">{data}</script>'
    return (
        (web / "index.html").read_text(encoding="utf-8").replace("</head>", script + "</head>", 1)
    )


ACCEPTED = 202
WAIT_S = 10.0
"""The longest a request for new job lines is held."""
WAIT_STEP_S = 0.05
"""How often a held request looks for new lines."""
OPEN = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})
"""States in which a job may still write lines."""
DEMO_BYTES = 100_000_000
"""The largest demo feed fetched at a start."""


def prefetch_demos(blobs: BlobStore) -> None:
    """Fetch the pinned demo feeds into the store, so a demo job starts on a stored copy.

    A copy whose sha256 is not the pinned one is not kept; a feed that cannot be fetched is
    left to the job, which fetches it as any feed.
    """
    demos = json.loads((web_folder() / "demo_feeds.json").read_text(encoding="utf-8"))
    for demo in demos:
        digest = str(demo.get("sha256", ""))
        if not digest or blobs.has(digest):
            continue
        with tempfile.TemporaryDirectory(dir=blobs.root) as work:
            try:
                part = download(str(demo["url"]), Path(work) / "feed.zip", DEMO_BYTES)
            except (GtfsRepairError, OSError):
                continue
            if sha256_file(part) == digest:
                blobs.put(part)


def main() -> int:
    """Start the server."""
    import uvicorn  # noqa: PLC0415 - only the server process needs it

    from gtfsrepair.jsonlog import setup_logging  # noqa: PLC0415

    setup_logging()
    port = int(os.environ.get("PORT") or 8080)
    app = make_app()
    threading.Thread(target=warm, args=(web_folder() / "warm.zip",), daemon=True).start()
    threading.Thread(target=prefetch_demos, args=(app.state.service.blobs,), daemon=True).start()
    gc.collect()
    gc.freeze()
    uvicorn.run(app, host="0.0.0.0", port=port, log_config=None, access_log=False)  # noqa: S104
    return 0


if __name__ == "__main__":
    sys.exit(main())
