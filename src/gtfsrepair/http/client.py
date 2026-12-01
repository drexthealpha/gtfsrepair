"""One retry layer: typed errors, 2 retries, capped backoff with jitter, retry-after first."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from gtfsrepair.errors import (
    FeedNotFoundError,
    FeedTooLargeError,
    GtfsRepairError,
    UpstreamRateLimitedError,
    UpstreamRejectedError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)

log = logging.getLogger(__name__)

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


def call_with_retries[T](
    attempt: Callable[[], T],
    classify: Callable[[Exception], Failure],
    record: RetryLog | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Run `attempt`; on failure ask `classify` and retry at most MAX_RETRIES times."""
    record = record if record is not None else RetryLog()
    for number in range(MAX_RETRIES + 1):
        record.attempts = number + 1
        try:
            return attempt()
        except Exception as exc:
            failure = classify(exc)
            hint = failure.retry_after
            if hint is not None and hint > MAX_RETRY_AFTER:
                raise UpstreamRateLimitedError(str(exc)) from exc
            if not failure.retry or number == MAX_RETRIES:
                log.warning("not retrying", extra={"code": failure.error.code})
                raise failure.error from exc
            wait = backoff(number, hint)
            record.waits.append(wait)
            log.warning("retrying", extra={"wait_s": round(wait, 3), "code": failure.error.code})
            sleep(wait)
    raise UpstreamUnavailableError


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


FEED_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
USER_AGENT = "gtfsrepair (+https://github.com/drexthealpha/gtfsrepair)"


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """Return an HTTP client with the feed timeouts: connect 10 s, read 60 s."""
    return httpx.Client(
        timeout=FEED_TIMEOUT,
        follow_redirects=True,
        headers={"user-agent": USER_AGENT},
        transport=transport,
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
