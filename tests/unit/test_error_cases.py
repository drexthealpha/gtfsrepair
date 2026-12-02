"""One test per error case in OpenRouter's errors page: 400, 401, 402, 403 with moderation
details, 408, 429, 502, 503, a failure in the middle of a job, and an empty answer.

Each answer has one shape: {"error": {"code", "message", "status", "metadata"?}}.
"""

import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from gtfsrepair.agent.caller import NoKeyCaller
from gtfsrepair.agent.claude import ClaudeChooser
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.api.app import Service, make_app
from gtfsrepair.config import Settings
from gtfsrepair.errors import (
    ModelNotConfiguredError,
    ModelReplyInvalidError,
    SpendCapReachedError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from gtfsrepair.http.client import download, make_client, require_address
from gtfsrepair.protocol import JobStatus
from gtfsrepair.store.db import Database
from tests.feeds import BROKEN, make_feed
from tests.unit.test_agent import CASE, QUOTE, Fixed, chooser, tool_reply

KEY = {"idempotency-key": "k"}


def app(tmp_path: Path) -> TestClient:
    here = Settings(tmp_path / "data", "", "secret", "", "o/r", 4, "c", "i")
    return TestClient(make_app(here), raise_server_exceptions=False)


def shape(reply: Any, status: int, code: str) -> dict[str, Any]:
    assert reply.status_code == status
    error: dict[str, Any] = reply.json()["error"]
    assert (error["code"], error["metadata"]["type"]) == (status, code)
    assert error["message"]
    assert error["metadata"]["next_step"]
    return error


def test_400_bad_request(tmp_path: Path) -> None:
    shape(app(tmp_path).post("/api/jobs", json={}, headers=KEY), 400, "bad_request")


def test_401_a_runner_route_without_the_signed_challenge(tmp_path: Path) -> None:
    client = app(tmp_path)
    service: Service = client.app.state.service  # type: ignore[attr-defined]
    service.db.add_job("j_r", "o", {}, place="runner")
    shape(client.post("/internal/jobs/j_r/claim"), 401, "unauthorized")


def test_402_the_budget_is_used_up(tmp_path: Path) -> None:
    caller = Fixed(
        tool_reply(
            choice=1,
            reason="fits",
            rule_quote=QUOTE,
            confidence=0.9,
        )
    )
    answer, _ = chooser(tmp_path, caller, Caps(0, 0)).choose(CASE, "j")
    assert SpendCapReachedError.status == 402
    assert answer.choice is None
    assert answer.reason == SpendCapReachedError.sentence
    assert caller.requests == []


def test_403_a_private_address_with_moderation_details(tmp_path: Path) -> None:
    body = {"feed_url": "http://127.0.0.1/feed.zip"}
    error = shape(app(tmp_path).post("/api/jobs", json=body, headers=KEY), 403, "feed_forbidden")
    assert error["metadata"]["reasons"] == ["private network address"]
    assert error["metadata"]["flagged_input"] == "127.0.0.1"


def test_408_the_feed_host_is_too_slow(tmp_path: Path) -> None:
    def slow(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(UpstreamTimeoutError) as caught:
        download(
            "https://example.com/f.zip",
            tmp_path / "f.zip",
            10,
            make_client(httpx.MockTransport(slow)),
        )
    assert caught.value.status == 408


def test_429_with_the_rate_limit_headers(tmp_path: Path) -> None:
    client = app(tmp_path)
    for _ in range(20):
        client.post("/api/jobs/j_none/kill")
    reply = client.post("/api/jobs/j_none/kill")
    shape(reply, 429, "too_many_jobs")
    names = {"x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset"}
    assert names <= {name.lower() for name in reply.headers}


def test_502_the_feed_host_keeps_failing(tmp_path: Path) -> None:
    def broken(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with pytest.raises(UpstreamUnavailableError) as caught:
        download(
            "https://example.com/f.zip",
            tmp_path / "f.zip",
            10,
            make_client(httpx.MockTransport(broken)),
        )
    assert caught.value.status == 502


def test_502_claude_answers_outside_the_schema(tmp_path: Path) -> None:
    caller = Fixed(
        tool_reply(
            choice=7,
            reason="?",
            rule_quote=QUOTE,
            confidence=0.9,
        )
    )
    answer, _ = chooser(tmp_path, caller).choose(CASE, "j")
    assert ModelReplyInvalidError.status == 502
    assert answer.choice is None


def test_503_no_model_is_available(tmp_path: Path) -> None:
    ledger = SpendLedger(Database(tmp_path / "a.db"), Caps(10, 10))
    answer, _ = ClaudeChooser(NoKeyCaller(), ledger, sleep=lambda _s: None).choose(CASE, "j")
    assert ModelNotConfiguredError.status == 503
    assert answer.choice is None


def test_503_readiness_when_the_store_is_down(tmp_path: Path) -> None:
    client = app(tmp_path)
    service: Service = client.app.state.service  # type: ignore[attr-defined]
    service.health._sqlite = lambda: "disk I/O error"  # type: ignore[method-assign]
    reply = client.get("/health/readiness")
    assert reply.status_code == 503
    assert reply.json()["failed"] == ["sqlite"]


def test_a_failure_in_the_middle_of_a_job_keeps_finished_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GTFSREPAIR_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with app(tmp_path) as client:
        service: Service = client.app.state.service  # type: ignore[attr-defined]
        setattr(service.limits, "take", lambda _owner: None)  # noqa: B010 - stub a method
        feed = make_feed(tmp_path / "feed.zip", **BROKEN)
        with feed.open("rb") as body:
            job_id = client.post("/api/uploads", files={"feed": ("f.zip", body)}).json()["job_id"]
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and len(service.db.checkpoints(job_id)) < 3:
            time.sleep(0.05)
        client.post(f"/api/jobs/{job_id}/kill")
        kept = len(service.db.checkpoints(job_id))
        job = client.get(f"/api/jobs/{job_id}").json()
        assert job["status"] in {JobStatus.KILLED, JobStatus.DONE}
        assert kept >= 3


def test_an_empty_answer_goes_to_the_agency(tmp_path: Path) -> None:
    empty = {
        "content": [],
        "stop_reason": "end_turn",
        "model": "claude-sonnet-5-5",
        "usage": [10, 0],
        "request_id": "r",
    }
    answer, _ = chooser(tmp_path, Fixed(empty)).choose(CASE, "j")
    assert answer.choice is None


def test_every_api_reply_names_the_cause_and_the_next_step(tmp_path: Path) -> None:
    client = app(tmp_path)
    cases = [
        (client.post("/api/jobs", content=b'{"feed_url":', headers=KEY), "not valid JSON"),
        (client.post("/api/jobs", content=b"", headers=KEY), "empty"),
        (client.post("/api/jobs", json={"feed_url": 5}, headers=KEY), "Field feed_url"),
        (client.get("/api/does-not-exist"), "no route"),
        (client.get("/api/jobs"), "does not take"),
    ]
    for reply, cause in cases:
        error = reply.json()["error"]
        assert error["code"] == reply.status_code
        assert cause.lower() in error["message"].lower()
        assert error["metadata"]["next_step"]
        assert reply.headers["x-ratelimit-limit"]


def test_a_query_field_problem_is_named(tmp_path: Path) -> None:
    reply = app(tmp_path).post("/api/uploads", headers=KEY)
    assert reply.status_code == 400
    assert reply.json()["error"]["message"].startswith("Field ")


def test_429_says_when_to_send_again(tmp_path: Path) -> None:
    client = app(tmp_path)
    for _ in range(20):
        client.post("/api/jobs", json={"feed_url": "http://127.0.0.1/a.zip"}, headers=KEY)
    reply = client.post("/api/jobs", json={"feed_url": "http://127.0.0.1/a.zip"}, headers=KEY)
    assert reply.status_code == 429
    assert int(reply.headers["retry-after"]) >= 1


def test_another_framework_status_keeps_the_shape(tmp_path: Path) -> None:
    here = Settings(tmp_path / "data", "", "secret", "", "o/r", 4, "c", "i")
    made = make_app(here)

    def teapot() -> None:
        raise StarletteHTTPException(418)

    made.add_api_route("/api/teapot", teapot)
    made.router.routes.insert(0, made.router.routes.pop())
    reply = TestClient(made, raise_server_exceptions=False).get("/api/teapot")
    assert reply.json()["error"]["metadata"]["type"] == "internal_error"


def test_the_app_starts_with_the_store_down_and_names_the_cause(tmp_path: Path) -> None:
    blocked = tmp_path / "data"
    blocked.write_text("a file where the store folder should be", encoding="utf-8")
    here = Settings(blocked / "inner", "", "secret", "", "o/r", 4, "c", "i")
    with TestClient(make_app(here), raise_server_exceptions=False) as client:
        reply = client.get("/health/readiness")
        assert reply.status_code == 503
        assert reply.json()["checks"]["sqlite"].startswith("down: ")
        blocked.unlink()
        assert client.get("/health/readiness").json()["checks"]["sqlite"] == "ok"


def test_a_body_that_is_not_an_object_is_named(tmp_path: Path) -> None:
    reply = app(tmp_path).post("/api/jobs?fault=429", json=[], headers=KEY)
    assert reply.json()["error"]["message"] == "The request body must be a JSON object."


def test_private_addresses_pass_when_tests_allow_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GTFSREPAIR_ALLOW_PRIVATE", "1")
    require_address("http://10.0.0.1/a.zip")
