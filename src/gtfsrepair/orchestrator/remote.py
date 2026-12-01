"""Runner to box: checkpoints and blobs over HTTP, with one HMAC token per job."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from gtfsrepair.http.client import call_with_retries, classify_http
from gtfsrepair.protocol import Checkpoint, JobStatus
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.validator.runner import sha256_file

TOKEN_HEADER = "x-job-token"  # noqa: S105 - the name of a header
TOKEN_LIFE_S = 7 * 3600


def job_token(secret: str, job_id: str) -> str:
    """Return HMAC-SHA256(secret, job id). It opens /internal/jobs/<job id>/* only."""
    return hmac.new(secret.encode(), job_id.encode(), hashlib.sha256).hexdigest()


def token_ok(secret: str, job_id: str, given: str) -> bool:
    """Compare in constant time; no secret means no access."""
    return bool(secret) and hmac.compare_digest(job_token(secret, job_id), given)


class HttpLedger:
    """The Ledger a runner uses. The box stores everything."""

    def __init__(
        self,
        base: str,
        secret: str,
        job_id: str,
        blobs: BlobStore,
        client: httpx.Client | None = None,
    ) -> None:
        self.job_id = job_id
        self.blobs = blobs
        self.root = f"{base}/internal/jobs/{job_id}"
        self.client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=10.0))
        self.headers = {TOKEN_HEADER: job_token(secret, job_id)}

    def _call(self, send: Callable[[], httpx.Response]) -> httpx.Response:
        def attempt() -> httpx.Response:
            reply = send()
            reply.raise_for_status()
            return reply

        return call_with_retries(attempt, classify_http)

    def claim(self) -> dict[str, Any]:
        """Take the job and return it."""
        reply = self._call(lambda: self.client.post(f"{self.root}/claim", headers=self.headers))
        data: dict[str, Any] = reply.json()
        return data

    def find(self, job_id: str, number: int, node: str, inputs: str) -> Checkpoint | None:
        """Return a finished node of this job."""
        params: dict[str, str | int] = {"round": number, "node": node, "inputs": inputs}
        reply = self._call(
            lambda: self.client.get(f"{self.root}/checkpoints", params=params, headers=self.headers)
        )
        found = reply.json()
        return Checkpoint(**found) if found else None

    def save(self, point: Checkpoint) -> bool:
        """Post a finished node. Posting it twice is a no-op."""
        body = point.model_dump()
        reply = self._call(
            lambda: self.client.post(f"{self.root}/checkpoints", json=body, headers=self.headers)
        )
        return bool(reply.json()["stored"])

    def event(self, job_id: str, node: str, text: str) -> None:
        """Add one line to the job page."""
        body = {"node": node, "text": text}
        self._call(lambda: self.client.post(f"{self.root}/events", json=body, headers=self.headers))

    def fetch_blob(self, digest: str) -> None:
        """Download a blob once."""
        if self.blobs.has(digest):
            return
        reply = self._call(
            lambda: self.client.get(f"{self.root}/blobs/{digest}", headers=self.headers)
        )
        self.blobs.put_bytes(reply.content)

    def send_blob(self, digest: str) -> None:
        """Upload a blob the box does not have."""
        url = f"{self.root}/blobs/{digest}"
        known = self.client.head(url, headers=self.headers)
        if known.status_code == httpx.codes.OK:
            return
        path = self.blobs.path(digest)
        self._call(lambda: self._put(url, path))

    def _put(self, url: str, path: Path) -> httpx.Response:
        with path.open("rb") as body:
            return self.client.put(url, content=body, headers=self.headers)

    def finish(self, status: JobStatus, result: dict[str, Any]) -> None:
        """Report the end of the job."""
        body = {"status": status.value, "result": result}
        self._call(lambda: self.client.post(f"{self.root}/finish", json=body, headers=self.headers))


def check_blob(path: Path, digest: str) -> bool:
    """Return True when a received file has the sha256 it was sent under."""
    return sha256_file(path) == digest
