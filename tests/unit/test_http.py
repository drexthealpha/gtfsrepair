"""The one retry layer: what is retried, how long it waits, and what the user is told."""

import socket
from pathlib import Path

import httpx
import pytest

from gtfsrepair.errors import (
    FeedNotFoundError,
    FeedTooLargeError,
    GtfsRepairError,
    UpstreamRateLimitedError,
    UpstreamRejectedError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from gtfsrepair.http.client import (
    RetryLog,
    backoff,
    call_with_retries,
    classify_http,
    download,
    get_text,
    make_client,
    parse_retry_after,
    require_address,
    require_public,
)


def client(*answers: int | Exception, headers: dict[str, str] | None = None) -> httpx.Client:
    """Return a client that gives each answer in turn."""
    left = list(answers)

    def handle(_request: httpx.Request) -> httpx.Response:
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, headers=headers, text="body")

    return make_client(httpx.MockTransport(handle))


def fetch(made: httpx.Client, record: RetryLog, waits: list[float]) -> str:
    """GET with the retry layer and no real waiting."""

    def once() -> str:
        reply = made.get("https://example.com/x")
        reply.raise_for_status()
        return reply.text

    return call_with_retries(once, classify_http, record, waits.append)


def test_503_twice_then_200_is_two_retries_with_growing_waits() -> None:
    record, waits = RetryLog(), list[float]()
    assert fetch(client(503, 503, 200), record, waits) == "body"
    assert record.attempts == 3
    assert 0.375 <= waits[0] <= 0.5
    assert 0.75 <= waits[1] <= 1.0


def test_400_is_never_retried() -> None:
    record, waits = RetryLog(), list[float]()
    with pytest.raises(UpstreamRejectedError) as caught:
        fetch(client(400), record, waits)
    assert (record.attempts, waits) == (1, [])
    assert "Traceback" not in caught.value.user_message


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (404, FeedNotFoundError),
        (500, UpstreamUnavailableError),
        (429, UpstreamRateLimitedError),
        (httpx.ReadTimeout("slow"), UpstreamTimeoutError),
        (httpx.ConnectError("down"), UpstreamUnavailableError),
    ],
)
def test_errors_are_typed(answer: int | Exception, error: type[GtfsRepairError]) -> None:
    with pytest.raises(error):
        fetch(client(answer, answer, answer), RetryLog(), [])


def test_retry_after_is_honored_up_to_two_minutes() -> None:
    waits: list[float] = []
    fetch(client(429, 200, headers={"retry-after": "7"}), RetryLog(), waits)
    assert waits == [7.0]
    with pytest.raises(UpstreamRateLimitedError):
        fetch(client(429, 200, headers={"retry-after": "121"}), RetryLog(), waits)


def test_x_should_retry_wins() -> None:
    record = RetryLog()
    with pytest.raises(UpstreamUnavailableError):
        fetch(client(503, headers={"x-should-retry": "false"}), record, [])
    assert record.attempts == 1


def test_backoff_is_capped() -> None:
    assert backoff(20) <= 8.0
    assert backoff(0, 3.5) == 3.5


def test_retry_after_headers() -> None:
    assert parse_retry_after({"retry-after-ms": "1500"}) == 1.5
    assert parse_retry_after({"retry-after": "soon"}) is None
    assert parse_retry_after({}) is None


def test_an_unknown_failure_is_not_retried() -> None:
    def broken() -> str:
        raise RuntimeError

    with pytest.raises(GtfsRepairError):
        call_with_retries(broken, classify_http)


def test_a_bad_address_is_not_found() -> None:
    def bad() -> str:
        raise httpx.UnsupportedProtocol("x")

    with pytest.raises(GtfsRepairError):
        call_with_retries(bad, classify_http)


def test_download_stops_at_the_limit(tmp_path: Path) -> None:
    with pytest.raises(FeedTooLargeError):
        download("https://example.com/x", tmp_path / "x", 2, client(200))
    assert download("https://example.com/x", tmp_path / "x", 99, client(200)).read_text() == "body"
    assert get_text("https://example.com/x", client(200)) == "body"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/feed.zip",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost:8080/",
        "file:///etc/passwd",
        "ftp://example.com/x.zip",
        "not a url",
    ],
)
def test_private_addresses_are_refused(url: str) -> None:
    with pytest.raises(GtfsRepairError):
        require_public(url)


def test_every_error_has_one_plain_sentence() -> None:
    def kinds(base: type[GtfsRepairError]) -> list[type[GtfsRepairError]]:
        return [base] + [item for child in base.__subclasses__() for item in kinds(child)]

    for kind in kinds(GtfsRepairError):
        body = kind("detail with a secret").as_dict()["error"]
        assert set(body) == {"code", "message", "metadata"}
        assert body["code"] == kind.status
        message = str(body["message"])
        assert message.endswith(".")
        assert "secret" not in message
        assert len(message) < 200


def test_no_retry_starts_past_the_600_s_deadline() -> None:
    times = iter([0.0, 600.0])
    tries: list[int] = []

    def attempt() -> None:
        tries.append(1)
        raise httpx.ReadTimeout("stalled")

    with pytest.raises(GtfsRepairError):
        call_with_retries(attempt, classify_http, sleep=lambda _s: None, clock=lambda: next(times))
    assert tries == [1]


def test_a_private_address_written_out_is_refused_without_a_lookup() -> None:
    for url in ("http://10.0.0.1/a.zip", "http://localhost/a.zip", "http://x.localhost/a.zip"):
        with pytest.raises(GtfsRepairError):
            require_address(url)
    with pytest.raises(GtfsRepairError):
        require_address("ftp://example.com/a.zip")
    require_address("https://example.com/a.zip")


def test_every_request_to_a_public_host_is_checked_and_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GTFSREPAIR_ALLOW_PRIVATE", raising=False)
    public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kw: public)
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=b"ok"))
    with make_client(transport) as client:
        assert client.get("https://feeds.example/feed.zip").content == b"ok"
