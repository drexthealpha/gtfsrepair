"""Starts and stops GitHub runners. A dispatch is never repeated blindly."""

from __future__ import annotations

from typing import Any

import httpx

from gtfsrepair.errors import GtfsRepairError, UpstreamUnavailableError
from gtfsrepair.http.client import USER_AGENT, RetryLog, call_with_retries, classify_http

API = "https://api.github.com"
WORKFLOW = "repair.yml"
TIMEOUT_S = 10.0
NOT_FOUND = 404


class Dispatcher:
    """Talks to the Actions API of one repository."""

    def __init__(self, repo: str, token: str, client: httpx.Client | None = None) -> None:
        self.base = f"{API}/repos/{repo}/actions"
        self.client = client or httpx.Client(timeout=TIMEOUT_S)
        self.headers = {
            "authorization": f"Bearer {token}",
            "accept": "application/vnd.github+json",
            "user-agent": USER_AGENT,
        }

    def _get(self, url: str, **params: str | int) -> dict[str, Any]:
        def attempt() -> dict[str, Any]:
            reply = self.client.get(url, params=params, headers=self.headers)
            reply.raise_for_status()
            data: dict[str, Any] = reply.json()
            return data

        return call_with_retries(attempt, classify_http)

    def find_run(self, job_id: str) -> str:
        """Return the newest run whose name holds the job id, or an empty string."""
        runs = self._get(f"{self.base}/workflows/{WORKFLOW}/runs", per_page=50)
        for run in runs.get("workflow_runs", []):
            if job_id in str(run.get("display_title", "")) and run.get("status") != "completed":
                return str(run["id"])
        return ""

    def start(self, job_id: str, record: RetryLog | None = None) -> None:
        """Dispatch a job. After a failed try, look for the run before trying again."""

        record = record if record is not None else RetryLog()

        def attempt() -> None:
            if record.attempts > 1 and self.find_run(job_id):
                return
            reply = self.client.post(
                f"{self.base}/workflows/{WORKFLOW}/dispatches",
                json={"ref": "main", "inputs": {"job_id": job_id}},
                headers=self.headers,
            )
            reply.raise_for_status()

        call_with_retries(attempt, classify_http, record)

    def cancel(self, run_id: str) -> None:
        """Cancel a run; 202 is the answer."""

        def attempt() -> None:
            reply = self.client.post(f"{self.base}/runs/{run_id}/cancel", headers=self.headers)
            if reply.status_code != NOT_FOUND:
                reply.raise_for_status()

        try:
            call_with_retries(attempt, classify_http)
        except GtfsRepairError as exc:
            raise UpstreamUnavailableError(exc.detail) from exc
