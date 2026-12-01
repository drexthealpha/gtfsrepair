"""Runner dispatch: the answer of GitHub is checked, and a dispatch is never repeated blindly."""

import httpx
import pytest

from gtfsrepair.errors import UpstreamUnavailableError
from gtfsrepair.http.client import RetryLog
from gtfsrepair.orchestrator.dispatch import Dispatcher


class GitHub:
    """A small stand-in for the Actions API."""

    def __init__(self, dispatch: list[int], title: str = "") -> None:
        self.dispatch = dispatch
        self.title = title
        self.posts = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            run = {"id": 7, "display_title": self.title, "status": "queued"}
            return httpx.Response(200, json={"workflow_runs": [run] if self.title else []})
        self.posts += 1
        return httpx.Response(self.dispatch.pop(0) if self.dispatch else 204)


def dispatcher(github: GitHub) -> Dispatcher:
    return Dispatcher("o/r", "token", httpx.Client(transport=httpx.MockTransport(github.handle)))


def test_start_posts_once() -> None:
    github = GitHub([204])
    dispatcher(github).start("j_1")
    assert github.posts == 1


def test_a_started_run_is_not_started_again() -> None:
    github = GitHub([502, 204], title="repair j_1")
    dispatcher(github).start("j_1", RetryLog())
    assert github.posts == 1


def test_find_run_reads_the_run_name() -> None:
    assert dispatcher(GitHub([], title="repair j_1")).find_run("j_1") == "7"
    assert dispatcher(GitHub([], title="repair j_2")).find_run("j_1") == ""


def test_cancel_accepts_202_and_a_gone_run() -> None:
    dispatcher(GitHub([202])).cancel("7")
    dispatcher(GitHub([404])).cancel("7")
    with pytest.raises(UpstreamUnavailableError):
        dispatcher(GitHub([403])).cancel("7")
