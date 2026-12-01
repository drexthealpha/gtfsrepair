"""The public API end to end: upload, worker process, files, verify, limits, health."""

import time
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


def settings(root: Path, per_day: int = 50) -> Settings:
    return Settings(root / "data", "", "", "", "o/r", 4, per_day, "abc123", "local")


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    root = tmp_path_factory.mktemp("api")
    patch = pytest.MonkeyPatch()
    patch.setenv("GTFSREPAIR_DATA", str(root / "data"))
    patch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(make_app(settings(root)), raise_server_exceptions=False) as client:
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
    assert "Verify this certificate" in live.get(f"/jobs/{job}").text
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
    assert job["result"]["error"]["code"] == "feed_not_zip"


def test_kill_and_resume_on_the_box(live: TestClient, tmp_path: Path) -> None:
    job_id = upload(live, make_feed(tmp_path / "feed.zip", **BROKEN)).json()["job_id"]
    wait(live, job_id, "running")
    killed = live.post(f"/api/jobs/{job_id}/kill")
    if killed.status_code == 200:
        assert live.get(f"/api/jobs/{job_id}").json()["status"] == "killed"
        assert live.post(f"/api/jobs/{job_id}/resume").status_code == 200
    job = wait(live, job_id, "done")
    assert job["result"]["verdict"] == "repaired"


def test_a_finished_job_cannot_be_killed(live: TestClient, done: dict[str, Any]) -> None:
    assert live.post(f"/api/jobs/{done['job_id']}/kill").status_code == 400
    assert live.post(f"/api/jobs/{done['job_id']}/resume").status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"feed_url": "ftp://example.com/a.zip"},
        {"feed_url": "http://127.0.0.1/a.zip"},
        {"feed_url": "https://example.com", "extra": 1},
        {"feed_url": "x" * 5000},
        {"fault": "429", "feed_url": "https://example.com/a.zip"},
        {"fault": "boom"},
        [],
    ],
)
def test_bad_requests_share_one_shape(live: TestClient, body: Any) -> None:
    reply = live.post("/api/jobs", json=body)
    assert reply.status_code == 400
    assert set(reply.json()["error"]) == {"code", "message", "status"}


def test_unknown_job(live: TestClient) -> None:
    assert live.get("/api/jobs/j_none").json()["error"]["code"] == "job_not_found"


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


def test_one_running_job_and_a_daily_limit(tmp_path: Path) -> None:
    app = make_app(settings(tmp_path, per_day=2))
    service: Service = app.state.service
    client = TestClient(app)
    feed = make_feed(tmp_path / "feed.zip")
    first = upload(client, feed).json()["job_id"]
    assert upload(client, feed).json()["error"]["code"] == "too_many_jobs"
    service.db.set_job(first, status=JobStatus.DONE)
    second = upload(client, feed).json()["job_id"]
    service.db.set_job(second, status=JobStatus.DONE)
    assert upload(client, feed).status_code == 429


def test_actions_are_limited(tmp_path: Path) -> None:
    client = TestClient(make_app(settings(tmp_path)))
    codes = [client.post("/api/jobs/j_x/kill").status_code for _ in range(31)]
    assert codes[-1] == 429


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
    here = Settings(tmp_path, "token", "secret", "https://box", "o/r", 4, 5, "c", "i")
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
    monkeypatch.setattr(app_module, "require_public", lambda _url: None)
    monkeypatch.setattr(app_module, "feed_size", lambda _url: 10)
    client = TestClient(make_app(settings(tmp_path)))
    body = {"feed_url": "https://example.com/feed.zip"}
    made = [
        client.post("/api/jobs", json=body, headers={"idempotency-key": "one"}).json()["job_id"]
        for _ in range(2)
    ]
    assert made[0] == made[1]
