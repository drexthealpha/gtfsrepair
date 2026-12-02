"""Sends one request to Claude from a cassette, fails on purpose, and maps every failure."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from gtfsrepair.errors import (
    GtfsRepairError,
    ModelInputTooLargeError,
    ModelNotConfiguredError,
    ModelReplyInvalidError,
    SpendCapReachedError,
    UpstreamRateLimitedError,
    UpstreamRejectedError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from gtfsrepair.http.client import Failure, parse_retry_after, should_retry

TOO_LARGE, TOO_MANY = 413, 429
AUTH = frozenset({401, 403})


class Caller(Protocol):
    """One request in, one plain reply out."""

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Return {content, stop_reason, model, usage, request_id}."""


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


RETRIED: tuple[tuple[frozenset[str], type[GtfsRepairError]], ...] = (
    (frozenset({"APITimeoutError", "UpstreamTimeoutFaultError"}), UpstreamTimeoutError),
    (frozenset({"JSONDecodeError", "APIResponseValidationError"}), ModelReplyInvalidError),
    (frozenset({"APIConnectionError"}), UpstreamUnavailableError),
)
"""SDK failures read by class name, each tried again: a timeout, a body not JSON, no link."""


def classify_claude(exc: Exception) -> Failure:
    """Map a failed call to a typed error and say which may be tried again.

    SDK exceptions are read by shape, so this module also loads where the SDK is not installed.
    """
    if isinstance(exc, GtfsRepairError):
        return Failure(retry=False, retry_after=None, error=exc)
    if isinstance(exc, FaultError):
        return classify_status(exc.status, exc.headers, str(exc))
    names = {kind.__name__ for kind in type(exc).__mro__}
    for kinds, error in RETRIED:
        if names & kinds:
            return Failure(retry=True, retry_after=None, error=error(str(exc)))
    if "APIStatusError" in names:
        response = getattr(exc, "response")  # noqa: B009 - checked by name above
        text = f"{getattr(exc, 'body', '')} {exc}"
        return classify_status(response.status_code, response.headers, text)
    setup = "AnthropicError" in names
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
