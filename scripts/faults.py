"""Forces each upstream fault against a local server and prints what the retry layer did.

FAULT=503x2 python -m scripts.faults     503 twice, then 200: 2 retries with different waits
FAULT=400 ...                            0 retries, one plain sentence
FAULT=529 ...                            a Claude overload, then an answer
FAULT=timeout ...                        a server that never answers
With no FAULT, all four run.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx

from gtfsrepair.agent.caller import FaultError, classify_claude
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import RetryLog, call_with_retries, classify_http

SLOW_S = 2.0


def serve(answers: list[int]) -> tuple[HTTPServer, str]:
    """Start a server that gives each status in turn; 0 means no answer in time."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            status = answers.pop(0) if answers else 200
            if status == 0:
                time.sleep(SLOW_S)
                return
            self.send_response(status)
            self.send_header("x-request-id", f"req_{len(answers)}")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *_args: object) -> None:
            """Keep the output to our own lines."""

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/"


def over_http(answers: list[int]) -> Callable[[RetryLog], str]:
    """Return a GET through the retry layer."""
    _, url = serve(answers)

    def run(record: RetryLog) -> str:
        def once() -> str:
            reply = httpx.get(url, timeout=0.5)
            reply.raise_for_status()
            return reply.text

        return call_with_retries(once, classify_http, record)

    return run


def over_claude(answers: list[int]) -> Callable[[RetryLog], str]:
    """Return a Claude call that fails with each status in turn."""

    def run(record: RetryLog) -> str:
        def once() -> str:
            if answers:
                raise FaultError(answers.pop(0), {})
            return "ok"

        return call_with_retries(once, classify_claude, record)

    return run


FAULTS: dict[str, tuple[Callable[[RetryLog], str], int, bool]] = {
    "503x2": (over_http([503, 503, 200]), 2, True),
    "400": (over_http([400]), 0, False),
    "529": (over_claude([529]), 1, True),
    "timeout": (over_http([0, 0, 0]), 2, False),
}


def show(name: str) -> bool:
    """Run one fault and print one line; return True when it went as designed."""
    run, retries, answers = FAULTS[name]
    record = RetryLog()
    try:
        end, answered = run(record), True
    except GtfsRepairError as exc:
        end, answered = exc.user_message, False
    waits = ", ".join(f"{wait:.2f}" for wait in record.waits) or "none"
    good = len(record.waits) == retries and answered == answers
    good = good and len(set(record.waits)) == len(record.waits)
    mark = "PASS" if good else "FAIL"
    sys.stdout.write(f"{mark} FAULT={name}: {len(record.waits)} retries, waits {waits} s, {end}\n")
    return good


def main() -> int:
    """Run the named fault, or all of them."""
    chosen = os.environ.get("FAULT")
    results = [show(name) for name in ([chosen] if chosen else list(FAULTS))]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
