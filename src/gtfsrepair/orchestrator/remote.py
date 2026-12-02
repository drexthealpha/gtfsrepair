"""Runner to box: checkpoints and blobs over HTTP.

A runner first asks for the job's challenge, then signs it: HMAC-SHA256(secret, job id | nonce).
Every later call carries that signature. Without the handshake every call is refused, and the
challenge ends when the job finishes, so there is no time window to steal.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from gtfsrepair.http.client import TIMEOUT, call_with_retries, classify_http
from gtfsrepair.protocol import Checkpoint, JobStatus
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.validator.runner import sha256_file

SIGNATURE_HEADER = "x-job-signature"


def sign(secret: str, job_id: str, nonce: str) -> str:
    """Return HMAC-SHA256(secret, job id | nonce). It opens /internal/jobs/<job id>/* only."""
    return hmac.new(secret.encode(), f"{job_id}|{nonce}".encode(), hashlib.sha256).hexdigest()


def signature_ok(secret: str, job_id: str, nonce: str, given: str) -> bool:
    """Compare in constant time; no secret or no handshake means no access."""
    return bool(secret and nonce) and hmac.compare_digest(sign(secret, job_id, nonce), given)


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
        self.client = client or httpx.Client(timeout=TIMEOUT)
        self.secret = secret
        self.headers: dict[str, str] = {}

    def _call(self, send: Callable[[], httpx.Response]) -> httpx.Response:
        if not self.headers:
            self.hello()

        def attempt() -> httpx.Response:
            reply = send()
            reply.raise_for_status()
            return reply

        return call_with_retries(attempt, classify_http)

    def hello(self) -> None:
        """Ask for the job's challenge and sign it; every later call carries the signature."""
        reply = self.client.post(f"{self.root}/hello")
        reply.raise_for_status()
        nonce = str(reply.json()["nonce"])
        self.headers = {SIGNATURE_HEADER: sign(self.secret, self.job_id, nonce)}

    def claim(self) -> dict[str, Any]:
        """Shake hands, take the job and return it."""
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
