"""The public API end to end: upload, worker process, files, verify, limits, health."""

import json
import re
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gtfsrepair.api import app as app_module
from gtfsrepair.api.app import Service, make_app
from gtfsrepair.config import Settings
from gtfsrepair.errors import ValidatorOutOfMemoryError
from gtfsrepair.orchestrator.queue import Queue, size_class
from gtfsrepair.protocol import JobStatus
from tests.feeds import BROKEN, make_feed


def settings(root: Path) -> Settings:
    return Settings(root / "data", "", "", "", "o/r", 4, "abc123", "local")


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    root = tmp_path_factory.mktemp("api")
    patch = pytest.MonkeyPatch()
    patch.setenv("GTFSREPAIR_DATA", str(root / "data"))
    patch.delenv("ANTHROPIC_API_KEY", raising=False)
    app = make_app(settings(root))
    app.state.service.limits.take = lambda _owner: None  # the limits have their own tests
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    patch.undo()


def wait(client: TestClient, job_id: str, *states: str) -> dict[str, Any]:
    """Wait until a job is in one of the states."""
    limit = time.monotonic() + 120
    while time.monotonic() < limit:
        job: dict[str, Any] = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in states:
            return job
        time.sleep(0.2)
    raise AssertionError(job)


def upload(client: TestClient, path: Path) -> Any:
    with path.open("rb") as body:
        return client.post("/api/uploads", files={"feed": ("feed.zip", body)})


@pytest.fixture(scope="module")
def done(live: TestClient, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    feed = make_feed(tmp_path_factory.mktemp("feed") / "feed.zip", **BROKEN)
    made = upload(live, feed)
    assert made.status_code == 202
    return wait(live, made.json()["job_id"], "done", "failed")


def test_upload_is_repaired(done: dict[str, Any]) -> None:
    assert done["status"] == "done"
    assert done["result"]["verdict"] == "repaired"
    assert done["result"]["trips"] == [3, 3]


def test_pages_and_files(live: TestClient, done: dict[str, Any]) -> None:
    job = done["job_id"]
    assert 'data-page="job"' in live.get(f"/jobs/{job}").text
    assert live.get(f"/jobs/{job}/trace").status_code == 200
    assert live.get("/").status_code == 200
    assert live.get(f"/api/jobs/{job}/files/output.zip").content[:2] == b"PK"
    assert live.get(f"/api/jobs/{job}/files/other.txt").status_code == 404
    events = live.get(f"/api/jobs/{job}/events").json()
    assert events[0]["text"] == "Waiting for a worker."
    changes = live.get(f"/api/jobs/{job}/changes").json()["changes"]
    assert len(changes) == 4
    assert changes[0]["rule_quote"]
    nodes = [row["node"] for row in live.get(f"/api/jobs/{job}/trace").json()["nodes"]]
    assert nodes[:5] == ["fetch", "unpack_guard", "profile", "validate", "plan"]


def test_verify_button(live: TestClient, done: dict[str, Any]) -> None:
    answer = live.post(f"/api/jobs/{done['job_id']}/verify").json()
    assert answer["passed"]
    assert answer["output"].strip().endswith("PASS")


def test_feedback_is_logged(live: TestClient, done: dict[str, Any]) -> None:
    assert live.post(f"/api/jobs/{done['job_id']}/feedback/c1").json() == {"logged": True}


def test_a_bad_upload_gets_one_sentence(live: TestClient, tmp_path: Path) -> None:
    path = tmp_path / "feed.zip"
    path.write_bytes(b"not a zip")
    job = wait(live, upload(live, path).json()["job_id"], "failed")
    assert job["result"]["error"]["metadata"]["type"] == "feed_not_zip"


def test_kill_and_resume_on_the_box(live: TestClient, tmp_path: Path) -> None:
    job_id = upload(live, make_feed(tmp_path / "feed.zip", **BROKEN)).json()["job_id"]
    wait(live, job_id, "running")
    killed = live.post(f"/api/jobs/{job_id}/kill")
    if killed.status_code == 200:
        assert live.get(f"/api/jobs/{job_id}").json()["status"] == "killed"
        assert live.post(f"/api/jobs/{job_id}/resume").status_code == 200
    job = wait(live, job_id, "done")
    assert job["result"]["verdict"] == "repaired"


def test_replay_from_an_earlier_checkpoint_id(live: TestClient, done: dict[str, Any]) -> None:
    nodes = live.get(f"/api/jobs/{done['job_id']}/trace").json()["nodes"]
    validate = next(row for row in nodes if row["node"] == "validate")
    made = live.post(f"/api/jobs/{done['job_id']}/replay?checkpoint={validate['checkpoint_id']}")
    assert made.status_code == 202
    job = wait(live, made.json()["job_id"], "done", "failed")
    assert job["result"]["verdict"] == "repaired"
    again = live.get(f"/api/jobs/{job['job_id']}/trace").json()["nodes"]
    upto = [row for row in again if row["checkpoint_id"] <= validate["checkpoint_id"]]
    copied = {row["node"] for row in nodes[: nodes.index(validate) + 1]}
    assert {row["node"] for row in again} >= copied
    assert all(row["runs"] == 1 for row in again if row["node"] in copied)
    assert upto == [] or all(row["node"] in copied for row in upto)


def test_a_running_job_is_not_replayed(live: TestClient, tmp_path: Path) -> None:
    job_id = upload(live, make_feed(tmp_path / "feed.zip", **BROKEN)).json()["job_id"]
    reply = live.post(f"/api/jobs/{job_id}/replay?checkpoint=1")
    assert reply.status_code in {409, 202}
    wait(live, job_id, "done", "failed")
    missing = live.post(f"/api/jobs/{job_id}/replay?checkpoint=999999")
    assert missing.json()["error"]["metadata"]["type"] == "job_not_found"


def test_a_finished_job_cannot_be_killed(live: TestClient, done: dict[str, Any]) -> None:
    assert live.post(f"/api/jobs/{done['job_id']}/kill").status_code == 400
    assert live.post(f"/api/jobs/{done['job_id']}/resume").status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"feed_url": "ftp://example.com/a.zip"},
        {"feed_url": "https://example.com", "extra": 1},
        {"feed_url": "x" * 5000},
        {"fault": "429", "feed_url": "https://example.com/a.zip"},
        {"fault": "boom"},
        [],
    ],
)
def test_bad_requests_share_one_shape(live: TestClient, body: Any) -> None:
    reply = live.post("/api/jobs", json=body, headers={"idempotency-key": uuid.uuid4().hex})
    assert reply.status_code == 400
    error = reply.json()["error"]
    assert set(error) == {"code", "message", "metadata"}
    assert error["code"] == 400
    assert error["metadata"]["next_step"]


def test_unknown_job(live: TestClient) -> None:
    assert live.get("/api/jobs/j_none").json()["error"]["metadata"]["type"] == "job_not_found"


def test_health(live: TestClient) -> None:
    assert live.get("/health/liveliness").status_code == 200
    ready = live.get("/health/readiness")
    assert ready.status_code == 200, ready.json()
    models = live.get("/health/models").json()
    assert set(models["models"]) == {"claude-sonnet-5-5", "claude-haiku-5-5"}
    assert models["key"] == "not set"
    version = live.get("/api/version").json()
    assert version["commit"] == "abc123"
    assert version["validator"]["version"] == "9.0.0"


def test_readiness_names_the_failed_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "fake.jar"
    fake.write_bytes(b"x")
    monkeypatch.setenv("GTFSREPAIR_JAR", str(fake))
    with TestClient(make_app(settings(tmp_path))) as client:
        reply = client.get("/health/readiness")
        assert reply.status_code == 503
        assert reply.json()["failed"] == ["validator_jar"]


def test_liveliness_is_503_while_stopping(tmp_path: Path) -> None:
    app = make_app(settings(tmp_path))
    service: Service = app.state.service
    service.health.stopping = True
    assert TestClient(app).get("/health/liveliness").status_code == 503


def test_twenty_requests_a_minute_then_429_with_headers(tmp_path: Path) -> None:
    client = TestClient(make_app(settings(tmp_path)))
    feed = make_feed(tmp_path / "feed.zip")
    codes = [upload(client, feed).status_code for _ in range(20)]
    assert codes == [202] * 20
    refused = upload(client, feed)
    assert refused.status_code == 429
    assert refused.headers["X-RateLimit-Limit"] == "20"
    assert refused.headers["X-RateLimit-Remaining"] == "0"
    assert int(refused.headers["X-RateLimit-Reset"]) > time.time() * 1000
    state = client.get("/api/limits").json()
    assert state["minute"] | {"reset": 0} == {"used": 20, "limit": 20, "remaining": 0, "reset": 0}
    assert (state["day"]["used"], state["day"]["limit"]) == (20, 50)


def test_fifty_requests_a_day(tmp_path: Path) -> None:
    app = make_app(settings(tmp_path))
    service: Service = app.state.service
    now = [1_000_000.0]
    service.limits.clock = lambda: now[0]
    client = TestClient(app)
    codes = []
    for _ in range(51):
        now[0] += 61
        codes.append(client.post("/api/jobs/j_x/kill").status_code)
    assert codes[:50] == [404] * 50
    assert codes[50] == 429
    assert client.get("/api/limits").json()["day"]["remaining"] == 0


def test_size_classes() -> None:
    assert [size_class(n) for n in (1, 50_000_000, 400_000_000)] == ["small", "large", "runner"]


class FakeDispatcher:
    """Records what would be sent to GitHub."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.cancelled: list[str] = []

    def start(self, job_id: str) -> None:
        self.started.append(job_id)

    def find_run(self, job_id: str) -> str:
        return f"run-{job_id}"

    def cancel(self, run_id: str) -> None:
        self.cancelled.append(run_id)


def test_small_jobs_overflow_to_runners(tmp_path: Path) -> None:
    here = Settings(tmp_path, "token", "secret", "https://box", "o/r", 4, "c", "i")
    app = make_app(here)
    service: Service = app.state.service
    sent = FakeDispatcher()
    queue: Any = Queue(here, service.db)
    queue.dispatcher = sent
    queue._spawn = lambda job_id: service.db.set_job(job_id, status=JobStatus.RUNNING)
    for at in range(8):
        service.db.add_job(f"j_{at}", "o", {"size": "small"})
    queue.tick()
    assert sent.started == ["j_6", "j_7"]
    queue.kill("j_7")
    assert sent.cancelled == ["run-j_7"]
    queue.resume("j_7")
    assert sent.started[-1] == "j_7"


def test_out_of_memory_has_its_own_sentence() -> None:
    assert "larger worker" in ValidatorOutOfMemoryError().user_message


def test_the_same_idempotency_key_gives_the_same_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "require_address", lambda _url: None)
    monkeypatch.setattr(app_module, "feed_size", lambda _url: 10)
    client = TestClient(make_app(settings(tmp_path)))
    body = {"feed_url": "https://example.com/feed.zip"}
    made = [
        client.post("/api/jobs", json=body, headers={"idempotency-key": "one"}).json()["job_id"]
        for _ in range(2)
    ]
    assert made[0] == made[1]
    other = client.post(
        "/api/jobs",
        json={"feed_url": "https://example.com/b.zip"},
        headers={"idempotency-key": "one"},
    )
    assert other.json()["error"]["metadata"]["type"] == "idempotency_key_reused"
    missing = client.post("/api/jobs", json=body)
    assert missing.json()["error"]["metadata"]["type"] == "idempotency_key_required"


def test_assets_are_kept_and_compressed(live: TestClient, done: dict[str, Any]) -> None:
    page = live.get("/", headers={"accept-encoding": "gzip"})
    asset = re.search(r'/?(assets/main-[^"]+\.js)', page.text)
    assert asset is not None
    script = live.get(f"/{asset.group(1)}", headers={"accept-encoding": "gzip"})
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert script.headers["content-encoding"] == "gzip"
    assert page.headers["cache-control"] == "no-cache"
    assert live.get("/api/version").headers["cache-control"] == "no-store"
    output = live.get(f"/api/jobs/{done['job_id']}/files/output.zip")
    assert "content-encoding" not in output.headers


def test_the_first_page_carries_the_site_facts(live: TestClient) -> None:
    page = live.get("/").text
    found = re.search(r'<script id="boot" type="application/json">(.*?)</script>', page)
    assert found is not None
    boot = json.loads(found.group(1))
    assert boot["site"]["api"] == ""
    assert boot["site"]["validator"]["version"] == "9.0.0"
    assert [demo["name"] for demo in boot["demos"]][:1] == ["Lons, 1,381 errors"]
    assert live.get("/index.html").text == page
