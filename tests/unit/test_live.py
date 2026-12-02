"""The live caller against a stand-in for the API: our fields are the SDK's, retries are off."""

import inspect
import json
from typing import Any

import anthropic
import httpx2
import pytest
from anthropic.resources.messages import Messages

from gtfsrepair.agent.caller import classify_claude
from gtfsrepair.agent.claude import SONNET, choose_request, read_choice
from gtfsrepair.agent.live import LiveCaller
from gtfsrepair.errors import GtfsRepairError
from tests.unit.test_agent import CASE, QUOTE

REPLY = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": SONNET,
    "content": [
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": "choose_candidate",
            "input": {
                "choice": 1,
                "reason": "fits",
                "rule_quote": QUOTE,
                "confidence": 0.9,
            },
        }
    ],
    "stop_reason": "tool_use",
    "stop_sequence": None,
    "usage": {"input_tokens": 10, "output_tokens": 5},
}


class Api:
    """Answers every request the same way and keeps the bodies."""

    def __init__(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        self.status, self.body, self.headers = status, body, headers or {}
        self.seen: list[dict[str, Any]] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.seen.append(json.loads(request.content))
        return httpx2.Response(self.status, json=self.body, headers=self.headers)


def caller(monkeypatch: pytest.MonkeyPatch, api: Api) -> LiveCaller:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-value")
    live = LiveCaller()
    transport = httpx2.MockTransport(api.handle)
    live.client = live.client.with_options(http_client=httpx2.Client(transport=transport))
    return live


def test_request_fields_are_the_sdk_fields() -> None:
    known = set(inspect.signature(Messages.create).parameters)
    assert set(choose_request(CASE, SONNET)) <= known


def test_a_reply_becomes_plain_data(monkeypatch: pytest.MonkeyPatch) -> None:
    api = Api(200, REPLY, {"request-id": "req_9"})
    reply = caller(monkeypatch, api).send(choose_request(CASE, SONNET))
    assert reply["request_id"] == "req_9"
    assert reply["usage"] == [10, 5]
    assert read_choice(reply, 2).choice == 1
    assert "tool_choice" in api.seen[0]
    json.dumps(reply)


@pytest.mark.parametrize(
    ("status", "kind", "code"),
    [
        (529, "overloaded_error", "upstream_unavailable"),
        (429, "rate_limit_error", "upstream_rate_limited"),
        (400, "invalid_request_error", "upstream_rejected"),
        (401, "authentication_error", "model_not_configured"),
        (413, "request_too_large", "model_input_too_large"),
    ],
)
def test_the_sdk_does_not_retry_and_errors_are_typed(
    monkeypatch: pytest.MonkeyPatch, status: int, kind: str, code: str
) -> None:
    api = Api(status, {"type": "error", "error": {"type": kind, "message": "x"}})
    with pytest.raises(anthropic.APIStatusError) as caught:
        caller(monkeypatch, api).send(choose_request(CASE, SONNET))
    assert len(api.seen) == 1
    assert classify_claude(caught.value).error.code == code


def test_a_timeout_is_typed(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(_request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow")

    live = caller(monkeypatch, Api(200, REPLY))
    client = httpx2.Client(transport=httpx2.MockTransport(slow))
    live.client = live.client.with_options(http_client=client)
    with pytest.raises(anthropic.APITimeoutError) as caught:
        live.send(choose_request(CASE, SONNET))
    failure = classify_claude(caught.value)
    assert (failure.error.code, failure.retry) == ("upstream_timeout", True)


def test_no_key_is_typed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    try:
        LiveCaller().send(choose_request(CASE, SONNET))
    except (anthropic.AnthropicError, TypeError) as exc:
        assert isinstance(classify_claude(exc).error, GtfsRepairError)
