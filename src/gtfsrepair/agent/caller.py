"""Sends one request to Claude: live through the Anthropic SDK, or from a cassette."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import anthropic

from gtfsrepair.errors import (
    GtfsRepairError,
    ModelInputTooLargeError,
    ModelNotConfiguredError,
    SpendCapReachedError,
    UpstreamRateLimitedError,
    UpstreamRejectedError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from gtfsrepair.http.client import Failure, parse_retry_after, should_retry

TIMEOUT_S = 60.0
TOO_LARGE, TOO_MANY = 413, 429
AUTH = frozenset({401, 403})


class Caller(Protocol):
    """One request in, one plain reply out."""

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Return {content, stop_reason, model, usage, request_id}."""


class LiveCaller:
    """The Anthropic SDK with its own retries off. The SDK alone reads the key."""

    def __init__(self) -> None:
        self.client = anthropic.Anthropic(max_retries=0, timeout=TIMEOUT_S)

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Make one attempt."""
        message = self.client.messages.create(**request)
        return {
            "content": [block.model_dump(mode="json") for block in message.content],
            "stop_reason": message.stop_reason,
            "model": message.model,
            "usage": [message.usage.input_tokens, message.usage.output_tokens],
            "request_id": message._request_id or "",
        }


def request_key(request: dict[str, Any]) -> str:
    """Return the name a request is recorded under."""
    body = json.dumps(request, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()[:24]


class CassetteMissingError(GtfsRepairError):
    code = "cassette_missing"
    status = 500
    sentence = "This request was never recorded; run the eval live once to record it."


class CassetteCaller:
    """Replays recorded replies, and records new ones when a live caller is given.

    A cassette holds the request and the reply. It holds no headers and no key.
    """

    def __init__(self, folder: Path, live: Caller | None = None) -> None:
        self.folder = folder
        self.live = live

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Return the recorded reply."""
        path = self.folder / f"{request_key(request)}.json"
        if path.exists():
            stored: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            reply: dict[str, Any] = stored["reply"]
            return reply
        if self.live is None:
            raise CassetteMissingError(path.name)
        reply = self.live.send(request)
        self.folder.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"request": request, "reply": reply}, indent=1, ensure_ascii=False)
        path.write_text(body + "\n", encoding="utf-8", newline="\n")
        return reply


class FaultError(Exception):
    """What the fault switch raises in place of an answer from the Claude API."""

    def __init__(self, status: int, headers: dict[str, str]) -> None:
        super().__init__(f"fault {status}")
        self.status = status
        self.headers = headers


class FaultCaller:
    """Fails the first `count` calls to one model with a chosen status, then passes calls on."""

    def __init__(self, inner: Caller, fault: str, model: str, count: int) -> None:
        self.inner = inner
        self.fault = fault
        self.model = model
        self.left = count

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Fail or pass on."""
        if request["model"] != self.model or self.left <= 0:
            return self.inner.send(request)
        self.left -= 1
        if self.fault == "timeout":
            raise UpstreamTimeoutFaultError
        headers = {"retry-after": "2"} if self.fault == "429" else {}
        raise FaultError(int(self.fault), headers)


class UpstreamTimeoutFaultError(Exception):
    """A simulated timeout."""


class NoKeyCaller:
    """Stands where the live caller would be on a host without a key."""

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Refuse."""
        raise ModelNotConfiguredError(str(request["model"]))


def _error_type(exc: anthropic.APIStatusError) -> str:
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error")
    return str(error.get("type", "")) if isinstance(error, dict) else ""


def classify_claude(exc: Exception) -> Failure:
    """Map SDK exceptions to typed errors and say which may be tried again."""
    if isinstance(exc, (anthropic.APITimeoutError, UpstreamTimeoutFaultError)):
        return Failure(retry=True, retry_after=None, error=UpstreamTimeoutError(str(exc)))
    if isinstance(exc, anthropic.APIConnectionError):
        return Failure(retry=True, retry_after=None, error=UpstreamUnavailableError(str(exc)))
    if isinstance(exc, anthropic.APIStatusError):
        text = f"{_error_type(exc)} {exc.message}"
        return classify_status(exc.status_code, exc.response.headers, text)
    if isinstance(exc, FaultError):
        return classify_status(exc.status, exc.headers, str(exc))
    if isinstance(exc, GtfsRepairError):
        return Failure(retry=False, retry_after=None, error=exc)
    setup = isinstance(exc, anthropic.AnthropicError)
    error = ModelNotConfiguredError if setup else GtfsRepairError
    return Failure(retry=False, retry_after=None, error=error(type(exc).__name__))


def classify_status(status: int, headers: Mapping[str, str], text: str) -> Failure:
    """Map one Claude API status to a typed error."""
    hint = parse_retry_after(headers)
    if "enforced_spend_limit_reached" in text or "API usage limits" in text:
        return Failure(retry=False, retry_after=None, error=SpendCapReachedError(text))
    if status == TOO_LARGE:
        return Failure(retry=False, retry_after=None, error=ModelInputTooLargeError(text))
    if status in AUTH:
        return Failure(retry=False, retry_after=None, error=ModelNotConfiguredError(text))
    if status == TOO_MANY:
        retry = hint is not None and should_retry(status, headers)
        return Failure(retry, hint, UpstreamRateLimitedError(text))
    if should_retry(status, headers):
        return Failure(retry=True, retry_after=hint, error=UpstreamUnavailableError(text))
    return Failure(retry=False, retry_after=None, error=UpstreamRejectedError(text))
