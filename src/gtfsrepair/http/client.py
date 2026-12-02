"""One retry layer: typed errors, 2 retries, capped backoff with jitter, retry-after first."""

from __future__ import annotations

import ipaddress
import logging
import os
import random
import socket
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from gtfsrepair.errors import (
    BadRequestError,
    FeedForbiddenError,
    FeedNotFoundError,
    FeedTooLargeError,
    GtfsRepairError,
    UpstreamRateLimitedError,
    UpstreamRejectedError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)

log = logging.getLogger(__name__)

# The defaults of the OpenAI Python SDK (src/openai/_constants.py), cited in docs/LINES.md.
TIMEOUT_S = 600.0
CONNECT_S = 5.0
MAX_RETRIES = 2
INITIAL_RETRY_DELAY = 0.5
MAX_RETRY_DELAY = 8.0
MAX_RETRY_AFTER = 120.0
JITTER = 0.25
RETRY_STATUS = frozenset({408, 409, 429})
SERVER_ERROR = 500
CLIENT_ERROR = 400
RATE_LIMITED = 429
NOT_FOUND = 404
_RANDOM = random.SystemRandom()


def backoff(attempt: int, retry_after: float | None = None) -> float:
    """Return the wait before retry `attempt` (0 based): server hint first, else capped backoff."""
    if retry_after is not None:
        return retry_after
    delay = min(INITIAL_RETRY_DELAY * 2.0**attempt, MAX_RETRY_DELAY)
    return delay * (1 - JITTER * _RANDOM.random())


def parse_retry_after(headers: Mapping[str, str]) -> float | None:
    """Read retry-after-ms or retry-after in seconds; None when absent or not a number."""
    for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        value = headers.get(name)
        if value is None:
            continue
        try:
            return max(0.0, float(value) * scale)
        except ValueError:
            continue
    return None


def should_retry(status: int, headers: Mapping[str, str]) -> bool:
    """Obey x-should-retry, then retry 408, 409, 429 and 5xx."""
    hint = headers.get("x-should-retry")
    if hint in {"true", "false"}:
        return hint == "true"
    return status in RETRY_STATUS or status >= SERVER_ERROR


@dataclass
class RetryLog:
    """What happened on one call, kept for the job page and the tests."""

    attempts: int = 0
    waits: list[float] = field(default_factory=list)
    request_id: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Failure:
    """One failed attempt: retry or not, with which server hint, and the error to raise."""

    retry: bool
    retry_after: float | None
    error: GtfsRepairError


def request_id(exc: Exception) -> str:
    """Return the upstream's request id of a failed call, when it sent one."""
    headers = getattr(getattr(exc, "response", None), "headers", {})
    return str(headers.get("request-id") or headers.get("x-request-id") or "")


def call_with_retries[T](
    attempt: Callable[[], T],
    classify: Callable[[Exception], Failure],
    record: RetryLog | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> T:
    """Run `attempt`; on failure ask `classify` and retry at most MAX_RETRIES times.

    The SDK's 600 s is one deadline for the whole call: no retry starts that would end past it,
    so a stalled upstream ends at 600 s after one attempt instead of three.
    """
    record = record if record is not None else RetryLog()
    started = clock()
    for number in range(MAX_RETRIES + 1):
        record.attempts = number + 1
        try:
            return attempt()
        except Exception as exc:
            failure = classify(exc)
            hint = failure.retry_after
            if hint is not None and hint > MAX_RETRY_AFTER:
                raise UpstreamRateLimitedError(str(exc)) from exc
            wait = backoff(number, hint)
            late = clock() - started + wait >= TIMEOUT_S
            if not failure.retry or number == MAX_RETRIES or late:
                extra = {"code": failure.error.code, "request_id": request_id(exc)}
                log.warning("not retrying", extra=extra)
                raise failure.error from exc
            record.waits.append(wait)
            extra = {"code": failure.error.code, "request_id": request_id(exc)}
            log.warning("retrying", extra={"wait_s": round(wait, 3), **extra})
            sleep(wait)
    raise UpstreamUnavailableError  # pragma: no cover - unreachable: the last try returns or raises


def classify_http(exc: Exception) -> Failure:
    """Map httpx failures to typed errors."""
    if isinstance(exc, httpx.HTTPStatusError):
        status, headers = exc.response.status_code, exc.response.headers
        error: GtfsRepairError
        if status == RATE_LIMITED:
            error = UpstreamRateLimitedError(str(exc))
        elif status >= SERVER_ERROR or status in RETRY_STATUS:
            error = UpstreamUnavailableError(str(exc))
        elif status == NOT_FOUND:
            error = FeedNotFoundError(str(exc))
        else:
            error = UpstreamRejectedError(str(exc))
        return Failure(should_retry(status, headers), parse_retry_after(headers), error)
    if isinstance(exc, httpx.TimeoutException):
        return Failure(retry=True, retry_after=None, error=UpstreamTimeoutError(str(exc)))
    if isinstance(exc, httpx.TransportError):
        return Failure(retry=True, retry_after=None, error=UpstreamUnavailableError(str(exc)))
    if isinstance(exc, GtfsRepairError):
        return Failure(retry=False, retry_after=None, error=exc)
    if isinstance(exc, (httpx.InvalidURL, httpx.UnsupportedProtocol, ValueError)):
        return Failure(retry=False, retry_after=None, error=FeedNotFoundError(str(exc)))
    return Failure(retry=False, retry_after=None, error=GtfsRepairError(str(exc)))


TIMEOUT = httpx.Timeout(TIMEOUT_S, connect=CONNECT_S)
USER_AGENT = "gtfsrepair (+https://github.com/drexthealpha/gtfsrepair)"


def require_public(url: str) -> None:
    """Accept only http and https addresses of public hosts."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise BadRequestError(url)
    if os.environ.get("GTFSREPAIR_ALLOW_PRIVATE") == "1":
        return
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443)
    except (socket.gaierror, UnicodeError, ValueError) as exc:
        raise FeedNotFoundError(url) from exc
    if any(not ipaddress.ip_address(str(item[4][0])).is_global for item in found):
        raise FeedForbiddenError(
            url,
            metadata={"reasons": ["private network address"], "flagged_input": parts.hostname},
        )


def require_address(url: str) -> None:
    """Refuse at once what needs no lookup: another scheme, no host, a private address written out.

    A host name is checked against the addresses it resolves to on every request of the fetch.
    """
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise BadRequestError(url)
    host = parts.hostname
    if os.environ.get("GTFSREPAIR_ALLOW_PRIVATE") == "1":
        return
    try:
        private = not ipaddress.ip_address(host).is_global
    except ValueError:
        private = host == "localhost" or host.endswith(".localhost")
    if private:
        raise FeedForbiddenError(
            url, metadata={"reasons": ["private network address"], "flagged_input": host}
        )


def _public_request(request: httpx.Request) -> None:
    """Check every request, so that a redirect cannot reach a private host either."""
    require_public(str(request.url))


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """Return an HTTP client with the timeouts: connect 5 s, 600 s in all."""
    return httpx.Client(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers={"user-agent": USER_AGENT},
        transport=transport,
        event_hooks={"request": [] if transport else [_public_request]},
    )


def download(
    url: str,
    target: Path,
    max_bytes: int,
    client: httpx.Client | None = None,
    record: RetryLog | None = None,
) -> Path:
    """Stream `url` to `target`, refusing more than `max_bytes`. A GET, so retries are safe."""
    own = client or make_client()

    def once() -> Path:
        with own.stream("GET", url) as reply:
            reply.raise_for_status()
            size = 0
            with target.open("wb") as out:
                for chunk in reply.iter_bytes(1 << 20):
                    size += len(chunk)
                    if size > max_bytes:
                        raise FeedTooLargeError(url)
                    out.write(chunk)
        return target

    return call_with_retries(once, classify_http, record)


def get_text(url: str, client: httpx.Client | None = None, record: RetryLog | None = None) -> str:
    """GET `url` as text."""
    own = client or make_client()

    def once() -> str:
        reply = own.get(url)
        reply.raise_for_status()
        return reply.text

    return call_with_retries(once, classify_http, record)
