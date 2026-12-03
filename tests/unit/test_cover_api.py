"""The rare paths of the API, the agent wiring, the CLI, HTTP and the store."""

import hashlib
import json
import logging
import os
import runpy
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from pydantic import BaseModel

from gtfsrepair import cli, jsonlog
from gtfsrepair.agent import factory
from gtfsrepair.agent.caller import CassetteCaller, FaultCaller, classify_claude
from gtfsrepair.agent.claude import HAIKU, SONNET, ClaudeChooser, prompt
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.api import app as app_module
from gtfsrepair.api import verify as verify_module
from gtfsrepair.api import web as web_module
from gtfsrepair.api.app import Service, feed_size, make_app
from gtfsrepair.api.health import Health
from gtfsrepair.api.limits import RateLimit
from gtfsrepair.api.verify import run_verify, script_path
from gtfsrepair.api.web import web_folder
from gtfsrepair.config import Settings
from gtfsrepair.errors import (
    FeedNotFoundError,
    UpstreamUnavailableError,
    ValidatorTimeoutError,
)
from gtfsrepair.http.client import classify_http, make_client, require_public
from gtfsrepair.orchestrator.remote import SIGNATURE_HEADER, sign
from gtfsrepair.protocol import Checkpoint, JobResult, JobStatus
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from tests.unit.test_agent import Fixed, chooser, tool_reply
from tests.unit.test_api import settings


def api(tmp_path: Path, *, runner: bool = False) -> tuple[TestClient, Service]:
    """Return a client without the lifespan, so no worker starts."""
    here = settings(tmp_path)
    if runner:
        here = Settings(tmp_path / "data", "token", "secret", "https://box", "o/r", 4, "c", "i")
    app = make_app(here)
    return TestClient(app, raise_server_exceptions=False), app.state.service


# agent


class APIConnectionError(Exception):
    """Has the name of the SDK's connection error."""


def test_a_connection_error_is_retried() -> None:
    failure = classify_claude(APIConnectionError("down"))
    assert failure.retry
    assert isinstance(failure.error, UpstreamUnavailableError)


def test_a_missing_prompt_is_named() -> None:
    with pytest.raises(FileNotFoundError, match=r"nothing.md"):
        prompt("nothing.md")


def test_explain_skips_other_blocks_and_bad_items(tmp_path: Path) -> None:
    reply = tool_reply("explain_change", change_id="c1", text="ok")
    reply["content"] += [
        {"type": "text", "text": "hello"},
        {"type": "tool_use", "name": "other", "input": {}},
        {"type": "tool_use", "name": "explain_change", "input": {"change_id": "c2"}},
    ]
    texts, _ = chooser(tmp_path, Fixed(reply)).explain([{"change_id": "c1"}], "j")
    assert texts == {"c1": "ok"}


class FakeLive:
    """Stands where the SDK caller would be."""

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        return request


def test_factory_picks_cassettes_and_the_live_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "a.db")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GTFSREPAIR_CASSETTES", str(tmp_path))
    made = factory.make_chooser(db)
    assert isinstance(made, ClaudeChooser)
    assert isinstance(made.caller, CassetteCaller)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    made = factory.make_chooser(db, "529")
    assert isinstance(made, ClaudeChooser)
    assert isinstance(made.caller, FaultCaller)
    monkeypatch.delenv("GTFSREPAIR_CASSETTES")
    made = factory.make_chooser(db)
    assert isinstance(made, ClaudeChooser)
    first_use = made.caller
    assert isinstance(first_use, factory.FirstUseCaller)
    assert first_use.live is None
    monkeypatch.setattr("gtfsrepair.agent.live.LiveCaller", FakeLive)
    first_use.send({})
    first_use.send({})
    assert isinstance(first_use.live, FakeLive)


def test_spend_states(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    assert SpendLedger(db, Caps(10, 0)).state() == "degraded: daily cap"
    assert SpendLedger(db, Caps(10, 10)).state() == "ok"
    assert SpendLedger(db, Caps(0, 10)).state() == "degraded: monthly cap"


# health, limits, verify, web, log


def test_slow_checks_are_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    health = Health(Database(tmp_path / "a.db"))
    health.cached = {"jar": (time.monotonic(), "ok"), "java": (time.monotonic(), "ok")}
    monkeypatch.setattr("gtfsrepair.api.health.jar_path", lambda: pytest.fail("not cached"))
    assert (health._jar(), health._java()) == ("ok", "ok")


def test_java_missing_or_broken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    health = Health(Database(tmp_path / "a.db"))
    monkeypatch.setattr("gtfsrepair.api.health.shutil.which", lambda _name: None)
    assert health._java() == "not installed"
    monkeypatch.setattr("gtfsrepair.api.health.shutil.which", lambda _name: "java")

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError

    monkeypatch.setattr(subprocess, "run", broken)
    assert health._java() == "does not run"


class DownDb:
    """A store that refuses every write."""

    broken = ""

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        raise sqlite3.OperationalError("disk is down")  # noqa: TRY003 - the message is checked
        yield


def test_sqlite_failure_is_named(tmp_path: Path) -> None:
    health = Health(Database(tmp_path / "a.db"))
    down: Any = DownDb()
    health.db = down
    assert health._sqlite() == "down: disk is down"


def test_models_report_the_last_call(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    db.add_spend("j", SONNET, 0.01, "req_s", ok=True)
    db.add_spend("j", HAIKU, 0.01, "req_h", ok=False)
    models = Health(db).models()["models"]
    assert models[SONNET] == {"state": "healthy", "request_id": "req_s"}
    assert models[HAIKU] == {"state": "unhealthy", "request_id": "req_h"}


def test_old_requests_leave_the_window() -> None:
    now = [0.0]
    limits = RateLimit(clock=lambda: now[0])
    limits.take("a")
    now[0] = 200_000.0
    assert limits.state("a")["day"]["used"] == 0
    assert not limits.seen["a"]


def test_missing_script_and_web_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    deep = str(tmp_path / "a" / "b" / "c" / "d" / "x.py")
    monkeypatch.setattr(verify_module, "__file__", deep)
    monkeypatch.setattr(web_module, "__file__", deep)
    with pytest.raises(FileNotFoundError):
        script_path()
    with pytest.raises(FileNotFoundError):
        web_folder()


def test_verify_times_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = {name: tmp_path / name for name in verify_module.NAMES}
    for path in paths.values():
        path.write_bytes(b"x")
    monkeypatch.setattr(verify_module, "jar_path", lambda: tmp_path / "v.jar")

    def slow(*_args: Any, **_kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("verify", 1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(ValidatorTimeoutError):
        run_verify(paths)


def test_a_log_line_carries_the_error() -> None:
    try:
        raise ValueError("sk-ant-abc123")  # noqa: TRY301 - a real exc_info for the formatter
    except ValueError:
        record = logging.LogRecord("t", logging.ERROR, "", 1, "failed", (), sys.exc_info())
    line = json.loads(jsonlog.JsonFormatter().format(record))
    assert "ValueError" in line["error"]
    assert "sk-ant-" not in line["error"]


# http


def test_bad_addresses_are_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    for exc in (httpx.InvalidURL("x"), ValueError("x")):
        assert isinstance(classify_http(exc).error, FeedNotFoundError)

    def unknown(*_args: Any) -> Any:
        raise socket.gaierror

    monkeypatch.setattr(socket, "getaddrinfo", unknown)
    with pytest.raises(FeedNotFoundError):
        require_public("https://nowhere.example/feed.zip")
    monkeypatch.setenv("GTFSREPAIR_ALLOW_PRIVATE", "1")
    require_public("http://127.0.0.1/feed.zip")


# store


def test_a_failed_write_rolls_back(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    with pytest.raises(ValueError, match="stop"), db.write() as conn:
        conn.execute("INSERT INTO feedback VALUES (1, 'j', 'c')")
        raise ValueError("stop")
    assert not db.rows("SELECT * FROM feedback")


def test_jobs_by_owner(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    db.add_job("j_1", "me", {})
    db.add_job("j_2", "you", {})
    assert db.jobs_by("me", 0) == [{"job_id": "j_1", "status": "queued"}]


def test_link_copies_when_the_disk_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    digest = blobs.put_bytes(b"data")

    def refuse(*_args: Any) -> None:
        raise OSError

    monkeypatch.setattr(os, "link", refuse)
    blobs.link(digest, tmp_path / "out" / "copy")
    assert (tmp_path / "out" / "copy").read_bytes() == b"data"


# cli


class FakeGraph:
    """Records the job instead of running the validator."""

    def __init__(self, job: Any, nodes: Any, blobs: Any, chooser: Any) -> None:
        del nodes, blobs, chooser
        self.job = job

    def run(self) -> JobResult:
        return JobResult(job_id=self.job.job_id, status=JobStatus.DONE)


def test_cli_takes_a_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "Graph", FakeGraph)
    monkeypatch.setattr(cli, "make_chooser", lambda _db, _fault: None)
    graph, result = cli.repair("https://example.com/feed.zip", tmp_path, job_id="j_url")
    assert graph.job.feed_url == "https://example.com/feed.zip"
    assert result.status == JobStatus.DONE


def test_cli_prints_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*_args: Any) -> Any:
        raise FeedNotFoundError("x")

    monkeypatch.setattr(cli, "repair", fail)
    monkeypatch.setattr(sys, "argv", ["gtfsrepair", "repair", "x.zip", "--data", str(tmp_path)])
    assert cli.main() == 1
    assert json.loads(capsys.readouterr().out)["error"]["metadata"]["type"] == "feed_not_found"


# api


def test_feed_size_reads_the_length(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[httpx.Response | Exception] = [
        httpx.Response(200, headers={"content-length": "123"}),
        httpx.Response(200, headers={"content-length": "many"}),
        httpx.ConnectError("down"),
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        app_module, "make_client", lambda: make_client(httpx.MockTransport(handler))
    )
    assert [feed_size("https://example.com/f.zip") for _ in range(3)] == [123, 0, 0]


def test_invalid_and_unknown_failures_share_one_shape(tmp_path: Path) -> None:
    client, service = api(tmp_path)
    assert client.post("/api/jobs/j_x/replay").json()["error"]["metadata"]["type"] == "bad_request"

    def broken() -> Any:
        raise RuntimeError

    service.health.models = broken  # type: ignore[method-assign]
    reply = client.get("/health/models")
    error = reply.json()["error"]
    assert (reply.status_code, error["code"], error["metadata"]["type"]) == (
        500,
        500,
        "internal_error",
    )
    assert client.get("/favicon.ico", follow_redirects=False).headers["location"] == "/icon.svg"


class FakeChange(BaseModel):
    """Stands for one expanded change."""

    change_id: str
    explanation: str = ""


def test_changes_are_paged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, service = api(tmp_path)
    service.db.add_job("j_c", "o", {})
    files = {"changes.json": service.blobs.put_bytes(b"[]")}
    result = {"files": files, "explanations": {"c3": "why"}}
    service.db.set_job("j_c", result=json.dumps(result))
    lines = [{"id": f"c{at}"} for at in range(205)]
    monkeypatch.setattr(app_module, "read_changes", lambda _path: ([], iter(lines)))
    monkeypatch.setattr(app_module, "expand", lambda line, _rules: FakeChange(change_id=line["id"]))
    page = client.get("/api/jobs/j_c/changes?start=2").json()["changes"]
    assert len(page) == app_module.PAGE
    assert (page[0]["change_id"], page[-1]["change_id"]) == ("c2", "c201")
    assert page[1]["explanation"] == "why"


def test_a_large_upload_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = api(tmp_path)
    monkeypatch.setattr(app_module, "MAX_UPLOAD", 4)
    reply = client.post("/api/uploads", files={"feed": ("f.zip", b"0123456789")})
    assert reply.json()["error"]["metadata"]["type"] == "feed_too_large"


POINT: dict[str, Any] = {
    "job_id": "j_other",
    "round": 0,
    "node": "fetch",
    "inputs_sha256": "a",
    "output_sha256": "b",
    "ms": 1,
}


def test_runner_sized_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "size_class", lambda _total: "runner")
    client, _ = api(tmp_path / "box")
    refused = client.post("/api/uploads", files={"feed": ("f.zip", b"PK")})
    assert refused.json()["error"]["metadata"]["type"] == "feed_too_large"
    client, service = api(tmp_path / "runner", runner=True)
    sent: list[str] = []
    monkeypatch.setattr(service.queue, "send_to_runner", sent.append)
    made = client.post("/api/uploads", files={"feed": ("f.zip", b"PK")}).json()
    assert sent == [made["job_id"]]
    service.db.add_job("j_r", "o", {}, place="runner")
    service.db.set_job("j_r", status=JobStatus.DONE)
    service.db.add_checkpoint(Checkpoint(**POINT | {"job_id": "j_r"}))
    number = service.db.checkpoints("j_r")[0]["checkpoint_id"]
    again = client.post(f"/api/jobs/j_r/replay?checkpoint={number}").json()
    assert sent[-1] == again["job_id"]


def test_internal_routes_check_their_input(tmp_path: Path) -> None:
    client, service = api(tmp_path, runner=True)
    service.db.add_job("j_r", "o", {}, place="runner")
    nonce = client.post("/internal/jobs/j_r/hello").json()["nonce"]
    signed = {SIGNATURE_HEADER: sign("secret", "j_r", nonce)}
    wrong = client.post("/internal/jobs/j_r/checkpoints", json=POINT, headers=signed)
    assert wrong.json()["error"]["metadata"]["type"] == "bad_request"
    missing = client.get("/internal/jobs/j_r/blobs/" + "0" * 64, headers=signed)
    assert missing.json()["error"]["metadata"]["type"] == "job_not_found"


def test_the_server_starts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[int] = []
    monkeypatch.setenv("GTFSREPAIR_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PORT", "9001")
    monkeypatch.setattr(jsonlog, "setup_logging", lambda: None)
    monkeypatch.setattr(uvicorn, "run", lambda _app, **given: started.append(given["port"]))
    asked: list[str] = []

    class Held:
        """A thread that is only noted: no JVM starts and nothing is fetched in a test."""

        def __init__(self, target: Any, **_kw: Any) -> None:
            asked.append(target.__name__)

        def start(self) -> None:
            return None

    monkeypatch.setattr(threading, "Thread", Held)
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(Path(app_module.__file__)), run_name="__main__")
    assert (stopped.value.code, started) == (0, [9001])
    assert asked == ["warm", "prefetch_demos"]


def test_a_url_job_is_placed_after_its_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = api(tmp_path)
    monkeypatch.setattr(app_module, "sized", lambda _url: 10)
    reply = client.post(
        "/api/jobs",
        json={"feed_url": "https://example.com/a.zip"},
        headers={"idempotency-key": "k"},
    )
    job = service.db.job(reply.json()["job_id"])
    assert (job["place"], job["request"]["size"]) == ("box", "small")


def test_a_runner_sized_url_job_fails_without_runners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, service = api(tmp_path)
    monkeypatch.setattr(app_module, "size_class", lambda _total: "runner")
    monkeypatch.setattr(app_module, "sized", lambda _url: 10)
    service.db.add_job("j_big", "o", {}, app_module.SIZING)
    app_module.place(service, "j_big", "https://example.com/a.zip")
    assert service.db.job("j_big")["result"]["error"]["metadata"]["type"] == "feed_too_large"
    _, runner = api(tmp_path / "r", runner=True)
    sent: list[str] = []
    monkeypatch.setattr(runner.queue, "send_to_runner", sent.append)
    runner.db.add_job("j_big", "o", {}, app_module.SIZING)
    app_module.place(runner, "j_big", "https://example.com/a.zip")
    assert sent == ["j_big"]


def test_a_feed_size_is_asked_once_in_ten_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def size(url: str) -> int:
        asked.append(url)
        return 7

    monkeypatch.setattr(app_module, "feed_size", size)
    monkeypatch.setattr(app_module, "SIZES", {})
    assert [app_module.sized("https://example.com/b.zip") for _ in range(3)] == [7, 7, 7]
    assert asked == ["https://example.com/b.zip"]


def test_a_url_of_known_size_is_placed_in_the_same_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service = api(tmp_path)
    url = "https://example.com/known.zip"
    monkeypatch.setattr(app_module, "SIZES", {url: (time.monotonic(), 10)})
    reply = client.post("/api/jobs", json={"feed_url": url}, headers={"idempotency-key": "known"})
    job = service.db.job(reply.json()["job_id"])
    assert (job["place"], job["request"]["size"]) == ("box", "small")


def test_the_demo_feeds_are_fetched_once_and_only_as_pinned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = tmp_path / "web"
    web.mkdir()
    good = b"pinned feed"
    demos = [
        {"url": "https://a.example/good.zip", "sha256": hashlib.sha256(good).hexdigest()},
        {"url": "https://a.example/other.zip", "sha256": "0" * 64},
        {"url": "https://a.example/gone.zip", "sha256": "1" * 64},
        {"url": "https://a.example/plain.zip"},
    ]
    (web / "demo_feeds.json").write_text(json.dumps(demos), encoding="utf-8")
    monkeypatch.setattr(app_module, "web_folder", lambda: web)
    fetched: list[str] = []

    def fake(url: str, target: Path, _limit: int) -> Path:
        fetched.append(url)
        if url.endswith("gone.zip"):
            raise OSError(url)
        target.write_bytes(good if url.endswith("good.zip") else b"something else")
        return target

    monkeypatch.setattr(app_module, "download", fake)
    blobs = BlobStore(tmp_path / "blobs")
    app_module.prefetch_demos(blobs)
    assert blobs.has(demos[0]["sha256"])
    assert not blobs.has(demos[1]["sha256"])
    app_module.prefetch_demos(blobs)
    assert fetched.count("https://a.example/good.zip") == 1
    assert "https://a.example/plain.zip" not in fetched


def test_a_held_request_for_lines_returns_on_a_new_line_or_its_time(tmp_path: Path) -> None:
    client, service = api(tmp_path)
    service.db.add_job("j_h", "o", {}, "box", "Waiting for a worker.")
    first = client.get("/api/jobs/j_h/events?after=0&wait=5").json()
    assert [item["seq"] for item in first] == [1]

    def later() -> None:
        threading.Event().wait(0.3)
        service.db.add_event("j_h", "validate", "4 errors")

    threading.Thread(target=later).start()
    started = time.monotonic()
    found = client.get("/api/jobs/j_h/events?after=1&wait=5").json()
    assert [item["text"] for item in found] == ["4 errors"]
    assert time.monotonic() - started < 3
    assert client.get("/api/jobs/j_h/events?after=2&wait=0.2").json() == []
    service.db.set_job("j_h", status=JobStatus.DONE)
    started = time.monotonic()
    assert client.get("/api/jobs/j_h/events?after=2&wait=5").json() == []
    assert time.monotonic() - started < 3
