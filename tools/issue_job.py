"""The issue path: reads the feed address from an issue, hands it to the live app or runs it here.

Only reads the issue through environment variables. Prints the comment to post.
"""

from __future__ import annotations

import os
import re
import sys
import uuid
from pathlib import Path

import httpx

from gtfsrepair.cli import repair
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import require_public

OUT = Path("job")


def address(body: str) -> str:
    """Return the first web address in an issue body."""
    found = re.search(r"https?://[^\s<>\"')]+", body)
    return found.group()[:2048] if found else ""


def ask_live_app(base: str, url: str, key: str) -> str:
    """Create the job on the live app and return the comment. The issue number is the key."""
    headers = {"idempotency-key": key}
    reply = httpx.post(f"{base}/api/jobs", json={"feed_url": url}, headers=headers, timeout=600)
    body = reply.json()
    if reply.status_code != httpx.codes.ACCEPTED:
        return str(body["error"]["message"])
    return f"Job: {base}{body['url']}"


def run_here(url: str, run: str) -> str:
    """Run the job on this runner and return the comment."""
    graph, result = repair(url, Path("data"))
    OUT.mkdir(exist_ok=True)
    for name, digest in graph.delivered.items():
        (OUT / name).write_bytes(graph.blobs.path(digest).read_bytes())
    before, after = sum(result.errors_before.values()), sum(result.errors_after.values())
    return (
        f"Errors {before:,} to {after:,}. Trips kept: {result.trips[1]:,} of {result.trips[0]:,}. "
        f"{result.changes:,} changes, {result.agency_decisions:,} left to the agency.\n\n"
        f"Output zip, change list and certificate: {run}"
    )


def main() -> int:
    """Answer one issue."""
    url = address(os.environ.get("ISSUE_BODY", ""))
    try:
        require_public(url)
        base = (os.environ.get("AGENT37_PUBLIC_URL") or "").rstrip("/")
        run = os.environ.get("RUN_URL", "")
        key = f"issue-{os.environ.get('ISSUE_NUMBER') or uuid.uuid4().hex}"
        text = ask_live_app(base, url, key) if base else run_here(url, run)
    except GtfsRepairError as exc:
        text = exc.user_message
    Path("comment.md").write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
