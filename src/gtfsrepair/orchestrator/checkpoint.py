"""Runs one node: skips it when its checkpoint exists, else runs, stores and marks it."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from gtfsrepair.protocol import Checkpoint
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database


class Ledger(Protocol):
    """Where finished nodes and job lines go: SQLite on the box, HTTP on a runner."""

    def find(self, job_id: str, number: int, node: str, inputs: str) -> Checkpoint | None:
        """Return a finished node."""

    def save(self, point: Checkpoint) -> bool:
        """Store a finished node; False when it was stored before."""

    def event(self, job_id: str, node: str, text: str) -> None:
        """Add one line to the job page."""

    def fetch_blob(self, digest: str) -> None:
        """Make sure a blob is on this disk."""

    def send_blob(self, digest: str) -> None:
        """Make sure the owner has a blob."""


class LocalLedger:
    """Checkpoints in SQLite, blobs on this disk."""

    def __init__(self, db: Database, blobs: BlobStore) -> None:
        self.db = db
        self.blobs = blobs

    def find(self, job_id: str, number: int, node: str, inputs: str) -> Checkpoint | None:
        """Return a finished node whose output is still on disk."""
        point = self.db.checkpoint(job_id, number, node, inputs)
        return point if point and self.blobs.has(point.output_sha256) else None

    def save(self, point: Checkpoint) -> bool:
        """Store a finished node."""
        return self.db.add_checkpoint(point)

    def event(self, job_id: str, node: str, text: str) -> None:
        """Add one line to the job page."""
        self.db.add_event(job_id, node, text)

    def fetch_blob(self, digest: str) -> None:
        """Blobs are already here."""

    def send_blob(self, digest: str) -> None:
        """Blobs are already here."""


@dataclass
class Usage:
    """What a Claude call cost; zero for every other node."""

    model: str = ""
    tokens: int = 0
    dollars: float = 0.0
    request_id: str = ""


@dataclass
class NodeOutput:
    """The JSON result of a node and the blobs it refers to."""

    data: dict[str, Any]
    blobs: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


Work = Callable[[], NodeOutput]


class NodeRunner:
    """Runs the nodes of one job in order. Each node's inputs hash chains the nodes before it."""

    def __init__(self, job_id: str, ledger: Ledger, blobs: BlobStore) -> None:
        self.job_id = job_id
        self.ledger = ledger
        self.blobs = blobs
        self.chain = hashlib.sha256(job_id.encode()).hexdigest()
        self.ran: list[str] = []
        self.skipped: list[str] = []
        self.after_node: Callable[[int, str], None] = lambda number, node: None
        self.owns_job: Callable[[], bool] = lambda: True
        self.last: Checkpoint | None = None

    def done(self, number: int, node: str) -> bool:
        """Say whether the next node, if it is this one, has a checkpoint already."""
        inputs = hashlib.sha256(f"{self.chain}|{number}|{node}".encode()).hexdigest()
        return self.ledger.find(self.job_id, number, node, inputs) is not None

    def run(self, number: int, node: str, work: Work) -> dict[str, Any]:
        """Return the node's output, from its checkpoint when there is one."""
        inputs = hashlib.sha256(f"{self.chain}|{number}|{node}".encode()).hexdigest()
        point = self.ledger.find(self.job_id, number, node, inputs)
        if point is not None:
            data = self._load(point.output_sha256)
            self.skipped.append(node)
        else:
            point, data = self._execute(number, node, inputs, work)
            self.ran.append(node)
        self.chain = hashlib.sha256(f"{inputs}|{point.output_sha256}".encode()).hexdigest()
        self.after_node(number, node)
        return data

    def _load(self, digest: str) -> dict[str, Any]:
        self.ledger.fetch_blob(digest)
        stored: dict[str, Any] = json.loads(self.blobs.path(digest).read_text("utf-8"))
        for blob in stored["blobs"]:
            self.ledger.fetch_blob(blob)
        data: dict[str, Any] = stored["data"]
        return data

    def _execute(
        self, number: int, node: str, inputs: str, work: Work
    ) -> tuple[Checkpoint, dict[str, Any]]:
        started = time.monotonic()
        output = work()
        body = json.dumps({"data": output.data, "blobs": output.blobs}, sort_keys=True)
        digest = self.blobs.put_bytes(body.encode())
        for blob in [*output.blobs, digest]:
            self.ledger.send_blob(blob)
        point = Checkpoint(
            job_id=self.job_id,
            round=number,
            node=node,
            inputs_sha256=inputs,
            output_sha256=digest,
            ms=int((time.monotonic() - started) * 1000),
            model=output.usage.model,
            tokens=output.usage.tokens,
            dollars=output.usage.dollars,
            request_id=output.usage.request_id,
            execution=uuid.uuid4().hex,
        )
        self.ledger.save(point)
        self.last = point
        return point, output.data

    def runtime_checks(self) -> dict[str, dict[str, Any]]:
        """I7: this worker holds the lease. I8: storing a finished node again changes nothing."""
        replayed = self.last is not None and self.ledger.save(self.last)
        return {
            "I7_single_owner": {"pass": self.owns_job()},
            "I8_checkpoint_replay": {"pass": not replayed},
        }

    def say(self, node: str, text: str) -> None:
        """Add one line to the job page; a skipped node said its line before."""
        if node not in self.skipped or node in self.ran:
            self.ledger.event(self.job_id, node, text)


def stop_after_first_repair(nodes: NodeRunner, stop: Callable[[], None]) -> None:
    """Fault switch kill_mid_job: call `stop` after the first repair node of round 1, found early
    or in the rounds, as a kill of the worker would stop the job there."""

    def after(number: int, node: str) -> None:
        if number == 1 and node.startswith(("repair(", "early repair(")):
            changes = "finished steps are kept; press Resume"
            nodes.say(node, f"Worker stopped at round {number}, node {node}; {changes}")
            stop()

    nodes.after_node = after
