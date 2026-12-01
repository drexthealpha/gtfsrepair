"""Sends one request to Claude: live through the Anthropic SDK, or from a cassette."""

from __future__ import annotations

import hashlib
import json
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
TOO_LARGE, TOO_MANY, BAD, SERVER = 413, 429, 400, 500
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


def _error_type(exc: anthropic.APIStatusError) -> str:
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error")
    return str(error.get("type", "")) if isinstance(error, dict) else ""


def _is_spend_limit(exc: anthropic.APIStatusError) -> bool:
    text = f"{exc.message} {_error_type(exc)}"
    return "enforced_spend_limit_reached" in text or "API usage limits" in text


def classify_claude(exc: Exception) -> Failure:
    """Map SDK exceptions to typed errors and say which may be tried again."""
    if isinstance(exc, anthropic.APITimeoutError):
        return Failure(retry=True, retry_after=None, error=UpstreamTimeoutError(str(exc)))
    if isinstance(exc, anthropic.APIConnectionError):
        return Failure(retry=True, retry_after=None, error=UpstreamUnavailableError(str(exc)))
    if isinstance(exc, anthropic.APIStatusError):
        return _classify_status(exc)
    if isinstance(exc, GtfsRepairError):
        return Failure(retry=False, retry_after=None, error=exc)
    if isinstance(exc, anthropic.AnthropicError):
        error = ModelNotConfiguredError(type(exc).__name__)
        return Failure(retry=False, retry_after=None, error=error)
    return Failure(retry=False, retry_after=None, error=GtfsRepairError(type(exc).__name__))


def _classify_status(exc: anthropic.APIStatusError) -> Failure:
    status, headers = exc.status_code, exc.response.headers
    hint = parse_retry_after(headers)
    if _is_spend_limit(exc):
        return Failure(retry=False, retry_after=None, error=SpendCapReachedError(exc.message))
    if status == TOO_LARGE:
        error: GtfsRepairError = ModelInputTooLargeError(exc.message)
        return Failure(retry=False, retry_after=None, error=error)
    if status in AUTH:
        error = ModelNotConfiguredError(_error_type(exc))
        return Failure(retry=False, retry_after=None, error=error)
    if status == TOO_MANY:
        retry = hint is not None and should_retry(status, headers)
        return Failure(retry, hint, UpstreamRateLimitedError(exc.message))
    if should_retry(status, headers):
        return Failure(retry=True, retry_after=hint, error=UpstreamUnavailableError(exc.message))
    rejected: GtfsRepairError = UpstreamRejectedError(exc.message)
    return Failure(retry=False, retry_after=None, error=rejected)
