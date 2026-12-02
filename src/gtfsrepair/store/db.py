"""The SQLite schema and every query: jobs, events, checkpoints, leases and the spend ledger."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gtfsrepair.errors import JobNotFoundError
from gtfsrepair.protocol import Checkpoint, JobEvent, JobStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, created_at REAL NOT NULL, owner TEXT NOT NULL, status TEXT NOT NULL,
  request TEXT NOT NULL, place TEXT NOT NULL DEFAULT 'box', result TEXT NOT NULL DEFAULT '{}',
  pid INTEGER NOT NULL DEFAULT 0, run_id TEXT NOT NULL DEFAULT '', dispatched_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
  job_id TEXT NOT NULL, seq INTEGER NOT NULL, at TEXT NOT NULL, node TEXT NOT NULL,
  text TEXT NOT NULL, PRIMARY KEY (job_id, seq)
);
CREATE TABLE IF NOT EXISTS checkpoints (
  job_id TEXT NOT NULL, round INTEGER NOT NULL, node TEXT NOT NULL,
  inputs_sha256 TEXT NOT NULL, output_sha256 TEXT NOT NULL, ms INTEGER NOT NULL,
  model TEXT NOT NULL, tokens INTEGER NOT NULL, dollars REAL NOT NULL, request_id TEXT NOT NULL,
  at TEXT NOT NULL, PRIMARY KEY (job_id, round, node, output_sha256)
);
CREATE TABLE IF NOT EXISTS executions (
  job_id TEXT NOT NULL, round INTEGER NOT NULL, node TEXT NOT NULL,
  inputs_sha256 TEXT NOT NULL, execution TEXT NOT NULL, PRIMARY KEY (job_id, execution)
);
CREATE TABLE IF NOT EXISTS leases (
  job_id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS spend (
  at REAL NOT NULL, job_id TEXT NOT NULL, model TEXT NOT NULL, dollars REAL NOT NULL,
  request_id TEXT NOT NULL, ok INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS challenges (
  job_id TEXT PRIMARY KEY, nonce TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
  at REAL NOT NULL, job_id TEXT NOT NULL, change_id TEXT NOT NULL
);
"""


def now_text() -> str:
    """Return the current UTC time."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Database:
    """One SQLite file. SQLite allows one writer at a time; writes are short.

    Workers write checkpoints with synchronous=FULL. The API takes jobs with synchronous=NORMAL,
    which in WAL mode stays consistent (sqlite.org/pragma.html#pragma_synchronous); a job lost to a
    power cut comes back when the client sends it again with the same Idempotency-Key.
    """

    def __init__(self, path: Path, *, durable: bool = True) -> None:
        self.path = path
        self.sync = "FULL" if durable else "NORMAL"
        self.checkpoint_pages = 1000 if durable else 0
        self._local = threading.local()
        self.broken = ""
        self.setup()

    def setup(self) -> str:
        """Make the folder and the tables; return why they could not be made, or "".

        A store that is down does not stop the app: readiness answers 503 and names the cause.
        """
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.write() as db:
                db.executescript(SCHEMA)
        except (OSError, sqlite3.Error) as exc:
            self.broken = f"{type(exc).__name__}: {exc}"
        else:
            self.broken = ""
        return self.broken

    def _connection(self) -> sqlite3.Connection:
        found: sqlite3.Connection | None = getattr(self._local, "connection", None)
        if found is None:
            found = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            found.row_factory = sqlite3.Row
            found.execute("PRAGMA journal_mode=WAL")
            found.execute(f"PRAGMA synchronous={self.sync}")
            found.execute(f"PRAGMA wal_autocheckpoint={self.checkpoint_pages}")
            self._local.connection = found
        return found

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """Run one write transaction."""
        db = self._connection()
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT") if db.in_transaction else None

    def rows(self, query: str, *values: object) -> list[sqlite3.Row]:
        """Run a read query."""
        return self._connection().execute(query, values).fetchall()

    def fold_log(self) -> None:
        """Copy the write-ahead log into the database without waiting for anyone.

        The API's store does this from the queue thread, never inside a request.
        """
        self._connection().execute("PRAGMA wal_checkpoint(PASSIVE)")

    def close(self) -> None:
        """Close this thread's connection."""
        found = getattr(self._local, "connection", None)
        if found is not None:
            found.close()
            self._local.connection = None

    def add_job(
        self,
        job_id: str,
        owner: str,
        request: dict[str, Any],
        place: str = "box",
        event: str = "",
    ) -> None:
        """Add a queued job, and its first line for the job page, in one transaction."""
        with self.write() as db:
            db.execute(
                "INSERT INTO jobs (job_id, created_at, owner, status, request, place) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (job_id, time.time(), owner, JobStatus.QUEUED, json.dumps(request), place),
            )
            if event:
                db.execute(
                    "INSERT INTO events VALUES (?, 1, ?, ?, ?)",
                    (job_id, now_text(), "queue", event),
                )

    def job(self, job_id: str) -> dict[str, Any]:
        """Return a job, or raise JobNotFoundError."""
        rows = self.rows("SELECT * FROM jobs WHERE job_id = ?", job_id)
        if not rows:
            raise JobNotFoundError(job_id)
        found = dict(rows[0])
        found["request"] = json.loads(found["request"])
        found["result"] = json.loads(found["result"])
        return found

    def set_job(self, job_id: str, **values: object) -> None:
        """Update job columns by name."""
        allowed = {"status", "result", "pid", "run_id", "place", "dispatched_at", "request"}
        names = [name for name in values if name in allowed]
        sets = ", ".join(f"{name} = ?" for name in names)
        with self.write() as db:
            db.execute(
                f"UPDATE jobs SET {sets} WHERE job_id = ?",  # noqa: S608 - names from `allowed`
                (*(values[name] for name in names), job_id),
            )

    def jobs_with(self, status: JobStatus) -> list[dict[str, Any]]:
        """Return the jobs in one state, oldest first."""
        query = "SELECT job_id FROM jobs WHERE status = ? ORDER BY created_at"
        return [self.job(row["job_id"]) for row in self.rows(query, status)]

    def add_event(self, job_id: str, node: str, text: str) -> None:
        """Add one line to the job page."""
        with self.write() as db:
            db.execute(
                "INSERT INTO events SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ? "
                "FROM events WHERE job_id = ?",
                (job_id, now_text(), node, text, job_id),
            )

    def events(self, job_id: str, after: int = 0) -> list[JobEvent]:
        """Return the lines of a job after one sequence number."""
        query = "SELECT * FROM events WHERE job_id = ? AND seq > ? ORDER BY seq"
        return [JobEvent(**dict(row)) for row in self.rows(query, job_id, after)]

    def add_checkpoint(self, point: Checkpoint) -> bool:
        """Store a finished node. Returns False when the same one is already stored."""
        with self.write() as db:
            done = db.execute(
                "INSERT OR IGNORE INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*point.model_dump(exclude={"execution"}).values(), now_text()),
            )
            db.execute(
                "INSERT OR IGNORE INTO executions VALUES (?, ?, ?, ?, ?)",
                (point.job_id, point.round, point.node, point.inputs_sha256, point.execution),
            )
            return done.rowcount == 1

    def checkpoint(self, job_id: str, number: int, node: str, inputs: str) -> Checkpoint | None:
        """Return the stored node for these inputs, if it finished before."""
        query = (
            "SELECT job_id, round, node, inputs_sha256, output_sha256, ms, model, tokens, dollars,"
            " request_id FROM checkpoints WHERE job_id = ? AND round = ? AND node = ?"
            " AND inputs_sha256 = ? ORDER BY at DESC LIMIT 1"
        )
        rows = self.rows(query, job_id, number, node, inputs)
        return Checkpoint(**dict(rows[0])) if rows else None

    def checkpoints(self, job_id: str) -> list[dict[str, Any]]:
        """Return the stored nodes of a job in the order they finished, and how often each ran."""
        query = (
            "SELECT c.rowid AS checkpoint_id, c.*, (SELECT COUNT(*) FROM executions e"
            " WHERE e.job_id = c.job_id AND"
            " e.round = c.round AND e.node = c.node AND e.inputs_sha256 = c.inputs_sha256) AS runs"
            " FROM checkpoints c WHERE c.job_id = ? ORDER BY c.rowid"
        )
        return [dict(row) for row in self.rows(query, job_id)]

    def copy_checkpoints(
        self, source: str, target: str, upto: int, into: Database | None = None
    ) -> int:
        """Copy the checkpoints of a job up to one checkpoint id into another job."""
        points = self.rows(
            "SELECT * FROM checkpoints WHERE job_id = ? AND rowid <= ? ORDER BY rowid", source, upto
        )
        if not self.rows("SELECT 1 FROM checkpoints WHERE job_id = ? AND rowid = ?", source, upto):
            raise JobNotFoundError(source)
        runs = self.rows(
            "SELECT e.* FROM executions e JOIN checkpoints c ON c.job_id = e.job_id"
            " AND c.round = e.round AND c.node = e.node AND c.inputs_sha256 = e.inputs_sha256"
            " WHERE c.job_id = ? AND c.rowid <= ?",
            source,
            upto,
        )
        with (into or self).write() as db:
            for point in points:
                db.execute(
                    "INSERT OR IGNORE INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (target, *tuple(point)[1:]),
                )
            for run in runs:
                db.execute(
                    "INSERT OR IGNORE INTO executions VALUES (?, ?, ?, ?, ?)",
                    (target, *tuple(run)[1:]),
                )
        return len(points)

    def challenge(self, job_id: str, nonce: str) -> str:
        """Store a job's challenge once and return the stored one."""
        with self.write() as db:
            db.execute("INSERT OR IGNORE INTO challenges VALUES (?, ?)", (job_id, nonce))
        return str(self.rows("SELECT nonce FROM challenges WHERE job_id = ?", job_id)[0][0])

    def challenge_of(self, job_id: str) -> str:
        """Return a job's challenge, or an empty string before the handshake."""
        rows = self.rows("SELECT nonce FROM challenges WHERE job_id = ?", job_id)
        return str(rows[0][0]) if rows else ""

    def drop_challenge(self, job_id: str) -> None:
        """End a job's challenge; later calls must shake hands again."""
        with self.write() as db:
            db.execute("DELETE FROM challenges WHERE job_id = ?", (job_id,))

    def take_lease(self, job_id: str, owner: str, seconds: float) -> bool:
        """Own a job for a while. Only a free, expired or own lease can be taken."""
        now = time.time()
        with self.write() as db:
            done = db.execute(
                "INSERT INTO leases VALUES (?, ?, ?) ON CONFLICT(job_id) DO UPDATE SET "
                "owner = excluded.owner, expires = excluded.expires "
                "WHERE leases.owner = excluded.owner OR leases.expires < ?",
                (job_id, owner, now + seconds, now),
            )
            return done.rowcount == 1

    def drop_lease(self, job_id: str, owner: str = "") -> None:
        """Give up a lease; with no owner, whoever holds it loses it (after a kill)."""
        with self.write() as db:
            db.execute(
                "DELETE FROM leases WHERE job_id = ? AND (? = '' OR owner = ?)",
                (job_id, owner, owner),
            )

    def lease_owner(self, job_id: str) -> str:
        """Return the current owner, or an empty string."""
        query = "SELECT owner FROM leases WHERE job_id = ? AND expires > ?"
        rows = self.rows(query, job_id, time.time())
        return str(rows[0]["owner"]) if rows else ""

    def add_spend(self, job_id: str, model: str, dollars: float, request_id: str, ok: bool) -> None:
        """Add one Claude attempt to the ledger."""
        with self.write() as db:
            db.execute(
                "INSERT INTO spend VALUES (?, ?, ?, ?, ?, ?)",
                (time.time(), job_id, model, dollars, request_id, int(ok)),
            )

    def spent_since(self, start: float) -> float:
        """Return the dollars spent since a time."""
        query = "SELECT COALESCE(SUM(dollars), 0) AS total FROM spend WHERE at >= ?"
        return float(self.rows(query, start)[0]["total"])

    def last_call(self, model: str) -> dict[str, Any] | None:
        """Return the last call of a model."""
        query = "SELECT * FROM spend WHERE model = ? ORDER BY at DESC LIMIT 1"
        rows = self.rows(query, model)
        return dict(rows[0]) if rows else None

    def add_feedback(self, job_id: str, change_id: str) -> None:
        """Log a change that a reader marked as wrong."""
        with self.write() as db:
            db.execute("INSERT INTO feedback VALUES (?, ?, ?)", (time.time(), job_id, change_id))

    def jobs_by(self, owner: str, since: float) -> list[dict[str, Any]]:
        """Return the jobs one owner started since a time."""
        query = "SELECT job_id, status FROM jobs WHERE owner = ? AND created_at >= ?"
        return [dict(row) for row in self.rows(query, owner, since)]
