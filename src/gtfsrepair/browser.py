"""Runs the same job inside a browser tab (Pyodide). The validator JAR runs beside it in JavaScript.

`step` runs the state machine until it needs a validator report it does not have, and returns the
zip to validate. The page validates it, hands back the report, and calls `step` again: the job
starts over and skips every finished node, the same way a killed worker resumes.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from gtfsrepair.agent.caller import Caller, CassetteCaller, FaultCaller
from gtfsrepair.agent.claude import SONNET, ClaudeChooser
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeRunner, stop_after_first_repair
from gtfsrepair.orchestrator.graph import Graph, JobInput
from gtfsrepair.protocol import JobStatus
from gtfsrepair.repairs.changes import expand, read_changes
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report, ValidatorLimits, read_report

OWNER = "tab"
SHOWN = 1_000
FAULT_CALLS = 3


class NeedsReportError(Exception):
    """The job needs the validator's report on a feed."""

    def __init__(self, key: str, path: Path) -> None:
        super().__init__(key)
        self.key = key
        self.path = path


class TabStoppedError(Exception):
    """The fault kill_mid_job stopped the job in the tab, where a killed worker would stop."""


def _stop() -> None:
    raise TabStoppedError


class BrowserJob:
    """One job in one tab. Everything lives under `root`, which the page keeps between visits."""

    def __init__(self, root: str, job_id: str, recorded: str = "") -> None:
        self.root = Path(root)
        self.job_id = job_id
        self.reports = self.root / "reports"
        self.reports.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.root / "gtfsrepair.db")
        self.blobs = BlobStore(self.root / "blobs")
        self.recorded = Path(recorded or self.root / "cassettes")

    def create(self, feed_zip: str, name: str, fault: str = "") -> None:
        """Store the input and add the job."""
        digest = self.blobs.put(Path(feed_zip))
        self.db.add_job(self.job_id, OWNER, {"upload": digest, "name": name, "fault": fault})
        self.db.add_event(self.job_id, "queue", "Running in this browser tab.")

    def _check(self, feed: FeedState, _limits: ValidatorLimits) -> Report:
        """Return a stored report, or ask the page for it.

        Each feed version has its own zip: the early families ask on a thread of their own.
        """
        body = json.dumps(sorted(feed.files.items()))
        key = hashlib.sha256(body.encode()).hexdigest()
        path = self.reports / f"{key}.json"
        if path.exists():
            return read_report(path)
        target = self.root / f"validate-{key[:16]}.zip"
        feed.write_zip(target)
        raise NeedsReportError(key, target)

    def put_report(self, key: str, text: str) -> None:
        """Store the report the page got from the validator."""
        (self.reports / f"{key}.json").write_text(text, encoding="utf-8")

    def _chooser(self, fault: str) -> ClaudeChooser:
        """Replay recorded Claude replies; a choice never recorded goes to the agency."""
        caller: Caller = CassetteCaller(self.recorded)
        if fault in {"429", "529", "timeout"}:
            caller = FaultCaller(caller, fault, SONNET, FAULT_CALLS)
        return ClaudeChooser(caller, SpendLedger(self.db, Caps(1.0, 1.0)))

    def step(self) -> str:
        """Run until a report is needed or the job ends; return JSON for the page."""
        job = self.db.job(self.job_id)
        if job["status"] == JobStatus.DONE:
            return self._page("done")
        self.db.drop_lease(self.job_id)
        self.db.take_lease(self.job_id, OWNER, 3600)
        self.db.set_job(self.job_id, status=JobStatus.RUNNING)
        nodes = NodeRunner(self.job_id, LocalLedger(self.db, self.blobs), self.blobs)
        nodes.owns_job = lambda: self.db.lease_owner(self.job_id) == OWNER
        start = JobInput(self.job_id, upload_sha256=job["request"]["upload"])
        fault = job["request"].get("fault", "")
        stopped = self.root / "stopped"
        if fault == "kill_mid_job" and not stopped.exists():
            stop_after_first_repair(nodes, _stop)
        graph = Graph(start, nodes, self.blobs, self._chooser(fault), self._check)
        try:
            result = graph.run()
        except NeedsReportError as need:
            return self._page("validate", key=need.key, zip=str(need.path))
        except TabStoppedError:
            stopped.touch()
            self.db.set_job(self.job_id, status=JobStatus.KILLED)
            return self._page("killed")
        except GtfsRepairError as exc:
            self.db.add_event(self.job_id, "error", exc.user_message)
            self.db.set_job(self.job_id, status=JobStatus.FAILED, result=json.dumps(exc.as_dict()))
            return self._page("failed")
        done = result.model_dump() | {"files": graph.delivered, "explanations": graph.explain()}
        self.db.set_job(self.job_id, status=JobStatus.DONE, result=json.dumps(done))
        return self._page("done")

    def replay(self, root: str, job_id: str, checkpoint: int) -> None:
        """Start a new job in this tab that keeps every checkpoint up to one checkpoint id."""
        new = BrowserJob(root, job_id, str(self.recorded))
        shutil.copytree(self.blobs.root, new.blobs.root, dirs_exist_ok=True)
        shutil.copytree(self.reports, new.reports, dirs_exist_ok=True)
        request = self.db.job(self.job_id)["request"]
        new.db.add_job(
            job_id, OWNER, request | {"replay_of": self.job_id, "checkpoint": checkpoint}
        )
        self.db.copy_checkpoints(self.job_id, job_id, checkpoint, into=new.db)
        new.db.add_event(job_id, "queue", f"Replay of {self.job_id} from checkpoint {checkpoint}.")
        new.db.close()

    def feedback(self, change_id: str) -> None:
        """Log a change the reader marked as wrong, in this browser."""
        self.db.add_feedback(self.job_id, change_id)

    def state(self) -> str:
        """Return where the job stands, without running it."""
        return self._page("")

    def _page(self, want: str, **extra: str) -> str:
        """Return the job, its lines and its trace."""
        job = self.db.job(self.job_id)
        page: dict[str, Any] = {
            "want": want,
            "job": {
                "job_id": self.job_id,
                "status": job["status"],
                "place": "this browser tab",
                "request": job["request"],
                "result": job["result"],
            },
            "events": [item.model_dump() for item in self.db.events(self.job_id)],
            "trace": {
                "job_id": self.job_id,
                "status": job["status"],
                "place": "this browser tab",
                "nodes": self.db.checkpoints(self.job_id),
            },
            **extra,
        }
        files = job["result"].get("files")
        if files:
            texts = job["result"].get("explanations", {})
            page["changes"] = self._changes(files["changes.json"], texts)
            asked = self.blobs.path(files["agency_decisions.json"])
            page["decisions"] = json.loads(asked.read_text(encoding="utf-8"))
        return json.dumps(page)

    def _changes(self, digest: str, texts: dict[str, str]) -> list[dict[str, Any]]:
        rules, lines = read_changes(self.blobs.path(digest))
        found: list[dict[str, Any]] = []
        for line in lines:
            if len(found) >= SHOWN:
                break
            change = expand(line, rules)
            change = change.model_copy(update={"explanation": texts.get(line["id"], "")})
            found.append(change.model_dump(mode="json"))
        return found

    def file(self, name: str) -> str:
        """Return the path of a delivered file."""
        files = self.db.job(self.job_id)["result"]["files"]
        return str(self.blobs.path(files[name]))
