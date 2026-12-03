"""Edge paths of the orchestrator: graph rounds, refine, the queue, the worker and the ledger."""

from __future__ import annotations

import os
import shutil
import signal
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.config import Settings
from gtfsrepair.errors import (
    BadRequestError,
    FeedHashMismatchError,
    JobKilledError,
    ValidatorOutOfMemoryError,
)
from gtfsrepair.orchestrator import graph as graph_module
from gtfsrepair.orchestrator import queue as queue_module
from gtfsrepair.orchestrator import worker
from gtfsrepair.orchestrator.certify import holds_key, rule_is_cited
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeRunner, Usage
from gtfsrepair.orchestrator.dispatch import Dispatcher
from gtfsrepair.orchestrator.graph import Check, Chooser, Graph, JobInput
from gtfsrepair.orchestrator.queue import Queue
from gtfsrepair.orchestrator.refine import (
    Answer,
    Progress,
    add_choice,
    all_changes,
    case_to_json,
    input_row,
    read_outcome,
    write_outcome,
)
from gtfsrepair.orchestrator.remote import HttpLedger, check_blob
from gtfsrepair.protocol import Candidate, JobStatus
from gtfsrepair.repairs.base import WHOLE_ROW, Cell, ChangeRow, ChoiceCase, Outcome, RepairContext
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report, ValidatorLimits
from gtfsrepair.validator.stream import FileEdits
from tests.feeds import make_feed

CODE = "duplicate_key"
TRIP_ROW = "R1,WK,T1,0,SH,B1"


# certify ------------------------------------------------------------------------------------


def test_a_line_ending_rule_needs_the_file_requirements_anchor() -> None:
    rule = {
        "gtfs_reference_url": "https://elsewhere#stops-txt",
        "notice_code": "invalid_line_ending",
        "file": "stops.txt",
        "rule_quote": "",
    }
    assert not rule_is_cited(rule)


def test_a_key_split_across_blocks_is_found(tmp_path: Path) -> None:
    clean, leaky = tmp_path / "clean.json", tmp_path / "leaky.json"
    clean.write_bytes(b"{}")
    leaky.write_bytes(b"x" * ((1 << 20) - 4) + b"sk-ant-" + b"a1" * 8)
    assert not holds_key([clean])
    assert holds_key([clean, leaky])


# refine -------------------------------------------------------------------------------------


def test_an_outcome_keeps_drops_columns_and_added_rows(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    edits = FileEdits(drops={3}, new_columns=["wheelchair_accessible"], added=["R9,WK,T9"])
    edits.set_cell(2, "block_id", "B9")
    outcome = Outcome(edits={"trips.txt": edits})
    read, changes = read_outcome(blobs.path(write_outcome(outcome, blobs)))
    assert changes == []
    back = read["trips.txt"]
    assert (back.cells, back.drops) == ({2: {"block_id": "B9"}}, {3})
    assert (back.new_columns, back.added) == (["wheelchair_accessible"], ["R9,WK,T9"])


def choice_case() -> dict[str, Any]:
    key = {"trip_id": "T1"}
    cells = [
        Cell("trips.txt", 2, key, WHOLE_ROW),
        Cell("trips.txt", 3, key, "block_id"),
        Cell("trips.txt", 4, key, "block_id"),
    ]
    case = ChoiceCase(
        case_id="c1",
        notice_code=CODE,
        column="block_id",
        old_value="B1",
        question="Which block?",
        candidates=[Candidate(value="B2", label="Block 2", evidence="seen")],
        cells=cells,
        new_column=("trips.txt", "wheelchair_accessible"),
    )
    return case_to_json(case)


def test_a_chosen_candidate_adds_its_column_once_and_skips_dropped_rows() -> None:
    edits = {"trips.txt": FileEdits(drops={3})}
    changes: list[ChangeRow] = []
    case = choice_case()
    add_choice(edits, changes, case, Answer(None, "agency"))
    assert changes == []
    add_choice(edits, changes, case, Answer(0, "fits", model="m"))
    entry = edits["trips.txt"]
    assert entry.new_columns == ["wheelchair_accessible"]
    assert entry.drops == {2, 3}
    assert entry.cells == {4: {"block_id": "B2"}}
    assert [(c.row, c.field) for c in changes] == [
        (1, "wheelchair_accessible"),
        (2, WHOLE_ROW),
        (4, "block_id"),
    ]
    add_choice(edits, changes, case, Answer(0, "again"))
    assert entry.new_columns == ["wheelchair_accessible"]


def test_input_row_counts_the_dropped_rows_before_it() -> None:
    assert input_row([2, 5], 4) == 6
    assert input_row([7], 3) == 3


def test_a_row_edited_then_dropped_is_listed_with_its_input_text(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    trips = tmp_path / "trips.txt"
    trips.write_text(f"route_id,service_id,trip_id\n{TRIP_ROW}\nR1,WK,T2\n", encoding="utf-8")
    original = {"trips.txt": blobs.put(trips)}
    key = (("trip_id", "T1"),)
    first = Outcome(
        changes=[
            ChangeRow("trips.txt", 2, key, "service_id", "WK", "WX", CODE),
            ChangeRow("trips.txt", 3, key, "service_id", "WK", "WK", CODE),
        ]
    )
    second = Outcome(changes=[ChangeRow("trips.txt", 2, key, WHOLE_ROW, "R1,WX,T1", "", CODE)])
    progress = Progress(files=original, changes=[write_outcome(first, blobs)])
    progress.changes.append(write_outcome(second, blobs))
    kept = all_changes(progress, blobs, original)
    assert [(c.row, c.field, c.old) for c in kept] == [(2, WHOLE_ROW, TRIP_ROW)]


# graph --------------------------------------------------------------------------------------


def reports(*errors: dict[str, int]) -> Check:
    """Stand in for the validator: one report per call, in order."""
    waiting = list(errors)

    def check(feed: FeedState, limits: ValidatorLimits) -> Report:
        del feed, limits
        return Report(errors=waiting.pop(0))

    return check


def fake_detect(name: str, context: RepairContext) -> tuple[Outcome, dict[str, str]]:
    """A family that renames stop S1 differently every call and asks one question."""
    del name, context
    fake_detect.calls += 1  # type: ignore[attr-defined]
    value = f"Name {fake_detect.calls}"  # type: ignore[attr-defined]
    key = {"stop_id": "S1"}
    edits = FileEdits()
    edits.set_cell(2, "stop_name", value)
    case = ChoiceCase(
        case_id="same",
        notice_code=CODE,
        column="stop_name",
        old_value="Second",
        question="Which name?",
        candidates=[Candidate(value="A", label="A"), Candidate(value="B", label="B")],
        cells=[Cell("stops.txt", 3, {"stop_id": "S2"}, "stop_name")],
    )
    change = ChangeRow("stops.txt", 2, tuple(key.items()), "stop_name", "First", value, CODE)
    return Outcome(edits={"stops.txt": edits}, changes=[change], cases=[case]), {}


@pytest.fixture
def detect(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_detect.calls = 0  # type: ignore[attr-defined]
    monkeypatch.setattr(graph_module, "detect", fake_detect)
    monkeypatch.setattr(graph_module, "EARLY", ())


def build(
    root: Path, check: Check, job: JobInput | None = None, chooser: Chooser | None = None
) -> Graph:
    blobs = BlobStore(root / "blobs")
    nodes = NodeRunner("j_graph", LocalLedger(Database(root / "a.db"), blobs), blobs)
    if job is None:
        job = JobInput("j_graph", upload_sha256=blobs.put(make_feed(root / "feed.zip")))
    return Graph(job, nodes, blobs, chooser or NoKeyChooser(), check)


@pytest.mark.usefixtures("detect")
def test_every_round_runs_while_errors_fall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graph_module, "MAX_ROUNDS", 2)
    graph = build(tmp_path, reports({CODE: 3}, {CODE: 2}, {CODE: 1}))
    result = graph.run()
    assert result.errors_after == {CODE: 1}
    assert graph.nodes.ran.count("claude_choose(" + graph_module._short("same") + ")") == 1
    assert "revalidate" in graph.nodes.ran


@pytest.mark.usefixtures("detect")
def test_a_worse_round_is_not_kept(tmp_path: Path) -> None:
    graph = build(tmp_path, reports({CODE: 1}, {CODE: 2}))
    assert graph.run().errors_after == {CODE: 1}


@pytest.mark.usefixtures("detect")
def test_a_round_that_does_not_help_ends_the_rounds(tmp_path: Path) -> None:
    graph = build(tmp_path, reports({CODE: 1}, {CODE: 1}))
    assert graph.run().errors_after == {CODE: 1}
    assert graph.nodes.ran.count("revalidate") == 1


@pytest.mark.usefixtures("detect")
def test_a_broken_invariant_ends_the_rounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lost(*args: object) -> dict[str, Any]:
        del args
        return {"pass": False, "trips": [3, 2]}

    monkeypatch.setattr(graph_module, "no_loss", lost)
    graph = build(tmp_path, reports({CODE: 1}))
    result = graph.run()
    assert "revalidate" not in graph.nodes.ran
    assert result.trips == [3, 2]


def test_a_feed_from_a_url_with_no_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    feed = make_feed(tmp_path / "feed.zip")

    def fetched(url: str, target: Path, max_bytes: int) -> Path:
        del url, max_bytes
        shutil.copyfile(feed, target)
        return target

    monkeypatch.setattr(graph_module, "download", fetched)
    graph = build(tmp_path, reports({}), JobInput("j_graph", feed_url="https://feeds.test/a"))
    result = graph.run()
    assert result.verdict == "already_valid"
    assert graph.explain() == {}
    assert "plan" in graph.nodes.ran


def test_a_feed_with_another_hash_is_refused(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    digest = blobs.put(make_feed(tmp_path / "feed.zip"))
    job = JobInput("j_graph", upload_sha256=digest, sha256="0" * 64)
    with pytest.raises(FeedHashMismatchError):
        build(tmp_path, reports(), job).run()


class Picker:
    """A chooser that picks the second candidate and leaves a note."""

    def choose(self, case: dict[str, Any], job_id: str) -> tuple[Answer, Usage]:
        del case, job_id
        return Answer(1, "fits", note="picked B"), Usage()

    def explain(self, groups: list[dict[str, Any]], job_id: str) -> tuple[dict[str, str], Usage]:
        del job_id
        return {group["change_id"]: "why" for group in groups}, Usage()


@pytest.mark.usefixtures("detect")
def test_a_picked_candidate_is_applied_and_its_note_shown(tmp_path: Path) -> None:
    graph = build(tmp_path, reports({CODE: 1}, {}), chooser=Picker())
    result = graph.run()
    assert (result.verdict, result.agency_decisions) == ("repaired", 0)
    assert result.changes == 2
    assert set(graph.explain().values()) == {"why"}


def test_a_family_that_changes_nothing_ends_the_rounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graph_module, "detect", lambda name, context: (Outcome(), {}))
    graph = build(tmp_path, reports({CODE: 1}))
    assert graph.run().verdict == "unchanged"
    assert "invariants" not in graph.nodes.ran


# remote -------------------------------------------------------------------------------------


def test_claim_shakes_hands_first(tmp_path: Path) -> None:
    seen: list[str] = []

    def box(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path.rsplit("/", 1)[-1])
        if request.url.path.endswith("/hello"):
            return httpx.Response(200, json={"nonce": "n1"})
        return httpx.Response(200, json={"request": {"upload": "abc"}})

    client = httpx.Client(transport=httpx.MockTransport(box))
    blobs = BlobStore(tmp_path / "blobs")
    ledger = HttpLedger("http://box.test", "s", "j1", blobs, client)
    assert ledger.claim() == {"request": {"upload": "abc"}}
    assert seen == ["hello", "claim"]


def test_check_blob(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    digest = blobs.put_bytes(b"data")
    assert check_blob(blobs.path(digest), digest)
    assert not check_blob(blobs.path(digest), "0" * 64)


# queue --------------------------------------------------------------------------------------


class FakeDispatcher:
    """Records what would be sent to GitHub."""

    def __init__(self, run: str = "") -> None:
        self.started: list[str] = []
        self.cancelled: list[str] = []
        self.run = run

    def start(self, job_id: str) -> None:
        self.started.append(job_id)

    def find_run(self, job_id: str) -> str:
        del job_id
        return self.run

    def cancel(self, run_id: str) -> None:
        self.cancelled.append(run_id)


class FakeProcess:
    """A worker process that is already gone or still running."""

    def __init__(self, code: int | None) -> None:
        self.code = code
        self.pid = 4242
        self.killed = False
        self.waited = False

    def poll(self) -> int | None:
        return self.code

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float) -> int:
        del timeout
        self.waited = True
        return -9


def box_settings(root: Path, dispatch: bool = False) -> Settings:
    if dispatch:
        return Settings(root, "token", "secret", "https://box.test", "o/r", 4, "c", "i")
    return Settings(root, "", "", "", "o/r", 4, "c", "i")


def make_queue(root: Path, dispatch: bool = False) -> tuple[Queue, Database, FakeDispatcher]:
    db = Database(root / "q.db")
    queue = Queue(box_settings(root, dispatch), db)
    fake = FakeDispatcher()
    queue.dispatcher = cast("Dispatcher", fake)
    return queue, db, fake


def as_process(process: FakeProcess) -> Any:
    return process


def test_start_requeues_box_jobs_only(tmp_path: Path) -> None:
    queue, db, _ = make_queue(tmp_path)
    db.add_job("j_box", "o", {})
    db.add_job("j_run", "o", {}, place="runner")
    for job_id in ("j_box", "j_run"):
        db.set_job(job_id, status=JobStatus.RUNNING)
    queue.stopping.set()
    queue.start()
    assert db.job("j_box")["status"] == JobStatus.QUEUED
    assert db.job("j_run")["status"] == JobStatus.RUNNING


def test_the_loop_logs_a_failed_tick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    queue, _, _ = make_queue(tmp_path)
    ticks: list[int] = []

    def tick() -> None:
        ticks.append(1)
        if len(ticks) == 2:
            queue.stop()
        raise OSError

    monkeypatch.setattr(queue_module, "TICK_S", 0.001)
    monkeypatch.setattr(queue_module, "IDLE_S", 0.001)
    monkeypatch.setattr(queue, "tick", tick)
    queue._loop()
    assert ticks == [1, 1]


def test_a_worker_that_died_marks_its_job_killed(tmp_path: Path) -> None:
    queue, db, _ = make_queue(tmp_path)
    db.add_job("j_dead", "o", {})
    db.set_job("j_dead", status=JobStatus.RUNNING)
    queue.workers["j_dead"] = as_process(FakeProcess(1))
    queue.tick()
    assert queue.workers == {}
    assert db.job("j_dead")["status"] == JobStatus.KILLED


def test_runner_jobs_wait_for_a_free_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, db, fake = make_queue(tmp_path, dispatch=True)
    db.add_job("j_r", "o", {}, place="runner")
    monkeypatch.setattr(queue_module, "MAX_RUNNERS", 0)
    queue.send_to_runner("j_r")
    assert db.job("j_r")["status"] == JobStatus.QUEUED
    assert fake.started == []
    monkeypatch.setattr(queue_module, "MAX_RUNNERS", 20)
    queue.tick()
    assert fake.started == ["j_r"]
    assert db.job("j_r")["status"] == JobStatus.RUNNING


def test_the_dispatcher_needs_a_host_that_can_dispatch(tmp_path: Path) -> None:
    with pytest.raises(BadRequestError):
        Queue(box_settings(tmp_path), Database(tmp_path / "a.db"))._dispatcher()
    made = Queue(box_settings(tmp_path, dispatch=True), Database(tmp_path / "b.db"))
    first = made._dispatcher()
    assert made._dispatcher() is first


def test_a_runner_job_without_a_run_is_only_marked_killed(tmp_path: Path) -> None:
    queue, db, fake = make_queue(tmp_path)
    db.add_job("j_r", "o", {}, place="runner")
    db.set_job("j_r", status=JobStatus.RUNNING)
    queue.kill("j_r")
    assert fake.cancelled == []
    assert db.job("j_r")["status"] == JobStatus.KILLED


def test_a_box_job_without_a_worker_is_marked_killed(tmp_path: Path) -> None:
    queue, db, _ = make_queue(tmp_path)
    db.add_job("j_b", "o", {})
    db.set_job("j_b", status=JobStatus.RUNNING, pid=1)
    queue.kill("j_b")
    assert db.job("j_b")["status"] == JobStatus.KILLED


def test_kill_process_on_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    queue, _, _ = make_queue(tmp_path)
    process = FakeProcess(None)
    queue.workers["j"] = as_process(process)
    monkeypatch.setattr(sys, "platform", "win32")
    queue._kill_process("j", process.pid)
    assert process.killed
    assert process.waited


def test_kill_process_on_linux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    queue, _, _ = make_queue(tmp_path)
    process = FakeProcess(None)
    queue.workers["j"] = as_process(process)
    groups: list[tuple[int, int]] = []

    def killpg(pid: int, number: int) -> None:
        groups.append((pid, number))

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "killpg", killpg, raising=False)
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    queue._kill_process("j", process.pid)
    assert groups == [(process.pid, 9)]
    assert not process.killed
    assert process.waited


# worker -------------------------------------------------------------------------------------


class Lease:
    """A database that counts lease renewals."""

    def __init__(self, stop: threading.Event) -> None:
        self.stop = stop
        self.renewed = 0
        self.closed = False

    def take_lease(self, job_id: str, owner: str, seconds: float) -> bool:
        del job_id, owner, seconds
        self.renewed += 1
        self.stop.set()
        return True

    def close(self) -> None:
        self.closed = True


def test_keep_lease_renews_until_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "LEASE_S", 0.003)
    stop = threading.Event()
    db = Lease(stop)
    worker.keep_lease(cast("Database", db), "j", "me", stop)
    assert (db.renewed, db.closed) == (1, True)


class ExitedError(Exception):
    """Stands in for os._exit."""


def test_kill_after_stops_after_the_first_repair_of_round_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def leave(code: int) -> None:
        raise ExitedError(code)

    monkeypatch.setattr(os, "_exit", leave)
    blobs = BlobStore(tmp_path / "blobs")
    db = Database(tmp_path / "a.db")
    db.add_job("j", "o", {})
    nodes = NodeRunner("j", LocalLedger(db, blobs), blobs)
    worker.kill_after(nodes)
    nodes.after_node(1, "fetch")
    nodes.after_node(2, "repair(duplicates)")
    with pytest.raises(ExitedError) as stopped:
        nodes.after_node(1, "repair(duplicates)")
    assert stopped.value.args == (worker.KILLED_EXIT,)
    assert "press Resume" in db.events("j")[-1].text


class Result:
    """What Graph.run returns, as far as the worker reads it."""

    def model_dump(self) -> dict[str, Any]:
        return {"verdict": "repaired"}


class FakeGraph:
    """Records how the worker built it; fails when `error` is set."""

    error: Exception | None = None
    made: list[FakeGraph] = []  # noqa: RUF012 - shared record of the test

    def __init__(self, job: JobInput, nodes: NodeRunner, blobs: BlobStore, chooser: Any) -> None:
        del blobs, chooser
        self.job = job
        self.nodes = nodes
        self.delivered = {"output.zip": "d1", "changes.json": "d2"}
        FakeGraph.made.append(self)

    def run(self) -> Result:
        if self.error is not None:
            raise self.error
        return Result()

    def explain(self) -> dict[str, str]:
        return {"c1": "text"}


@pytest.fixture
def fake_graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[FakeGraph]]:
    FakeGraph.error = None
    FakeGraph.made = []
    monkeypatch.setattr(worker, "Graph", FakeGraph)
    monkeypatch.setattr(worker, "make_chooser", lambda db, fault="": NoKeyChooser())
    yield FakeGraph


def test_a_box_job_another_worker_holds_is_left_alone(tmp_path: Path) -> None:
    settings = box_settings(tmp_path)
    db = Database(tmp_path / "gtfsrepair.db")
    db.add_job("j", "o", {})
    assert db.take_lease("j", "other", 60)
    assert worker.run_box_job("j", settings) == 1


def test_a_box_job_with_the_kill_fault(tmp_path: Path, fake_graph: type[FakeGraph]) -> None:
    db = Database(tmp_path / "gtfsrepair.db")
    db.add_job("j", "o", {"fault": "kill_mid_job", "upload": "u"})
    assert worker.run_box_job("j", box_settings(tmp_path)) == 0
    made = fake_graph.made[-1]
    assert made.job.upload_sha256 == "u"
    assert not made.nodes.owns_job()  # the lease ends with the job
    assert db.job("j")["result"]["explanations"] == {"c1": "text"}
    assert db.lease_owner("j") == ""


def test_a_box_job_out_of_memory_goes_to_a_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_graph: type[FakeGraph]
) -> None:
    sent: list[str] = []

    class SendingQueue:
        def __init__(self, settings: Settings, db: Database) -> None:
            del settings, db

        def send_to_runner(self, job_id: str) -> None:
            sent.append(job_id)

    monkeypatch.setattr(worker, "Queue", SendingQueue)
    fake_graph.error = ValidatorOutOfMemoryError()
    db = Database(tmp_path / "gtfsrepair.db")
    db.add_job("j", "o", {})
    assert worker.run_box_job("j", box_settings(tmp_path, dispatch=True)) == 0
    assert sent == ["j"]
    assert db.job("j")["status"] == JobStatus.FAILED


class FakeLedger:
    """The box, as far as a runner talks to it."""

    def __init__(self, request: dict[str, Any]) -> None:
        self.request = request
        self.fetched: list[str] = []
        self.sent: list[str] = []
        self.finished: list[tuple[JobStatus, dict[str, Any]]] = []
        self.events: list[str] = []

    def claim(self) -> dict[str, Any]:
        return {"request": self.request}

    def fetch_blob(self, digest: str) -> None:
        self.fetched.append(digest)

    def send_blob(self, digest: str) -> None:
        self.sent.append(digest)

    def finish(self, status: JobStatus, result: dict[str, Any]) -> None:
        self.finished.append((status, result))

    def event(self, job_id: str, node: str, text: str) -> None:
        del job_id, node
        self.events.append(text)


def remote(monkeypatch: pytest.MonkeyPatch, request: dict[str, Any]) -> FakeLedger:
    ledger = FakeLedger(request)
    monkeypatch.setattr(worker, "HttpLedger", lambda *args: ledger)
    return ledger


@pytest.mark.usefixtures("fake_graph")
def test_a_runner_job_sends_its_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = remote(monkeypatch, {"upload": "u1"})
    assert worker.run_remote_job("j", box_settings(tmp_path)) == 0
    assert ledger.fetched == ["u1"]
    assert ledger.sent == ["d1", "d2"]
    assert [status for status, _ in ledger.finished] == [JobStatus.DONE, JobStatus.DONE]
    assert ledger.finished[-1][1]["explanations"] == {"c1": "text"}


def test_a_failed_runner_job_reports_its_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_graph: type[FakeGraph]
) -> None:
    ledger = remote(monkeypatch, {"feed_url": "https://feeds.test/a"})
    fake_graph.error = ValidatorOutOfMemoryError()
    assert worker.run_remote_job("j", box_settings(tmp_path)) == 0
    assert ledger.fetched == []
    assert ledger.events == [ValidatorOutOfMemoryError().user_message]
    assert ledger.finished[0][0] == JobStatus.FAILED


@pytest.mark.parametrize(
    ("argv", "expected"), [(["j", "--remote"], 5), (["j"], 6), (["killed"], worker.KILLED_EXIT)]
)
def test_main_picks_the_job_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str], expected: int
) -> None:
    def box(job_id: str, settings: Settings) -> int:
        del settings
        if job_id == "killed":
            raise JobKilledError
        return 6

    monkeypatch.setenv("GTFSREPAIR_DATA", str(tmp_path))
    monkeypatch.setattr(worker, "setup_logging", lambda: None)
    monkeypatch.setattr(worker, "run_remote_job", lambda job_id, settings: 5)
    monkeypatch.setattr(worker, "run_box_job", box)
    monkeypatch.setattr(sys, "argv", ["worker", *argv])
    assert worker.main() == expected


def test_data_folder_reads_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GTFSREPAIR_DATA", str(tmp_path))
    assert worker.data_folder() == tmp_path


def test_a_host_with_no_worker_slots_queues_jobs_without_reading_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, db, _ = make_queue(tmp_path)
    db.add_job("j_wait", "o", {})
    monkeypatch.setattr(queue_module, "SMALL_SLOTS", 0)
    queue.tick()
    assert queue.workers == {}
    assert db.job("j_wait")["status"] == JobStatus.QUEUED


def test_the_log_is_folded_at_most_once_a_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, db, _ = make_queue(tmp_path)
    folds: list[int] = []
    monkeypatch.setattr(db, "fold_log", lambda: folds.append(1))
    queue.start()
    for _ in range(5):
        queue.wake.set()
        threading.Event().wait(0.05)
    queue.stop()
    assert len(folds) == 1


def test_the_kill_fault_stops_after_a_repair_found_early_or_in_the_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Nodes:
        after_node: Any = None

        def __init__(self) -> None:
            self.said: list[str] = []

        def say(self, node: str, text: str) -> None:
            self.said.append(f"{node}: {text}")

    def stop(code: int) -> None:
        raise SystemExit(code)

    monkeypatch.setattr(os, "_exit", stop)
    nodes = Nodes()
    worker.kill_after(cast("NodeRunner", nodes))
    nodes.after_node(1, "fetch")
    nodes.after_node(2, "repair(blocks)")
    for node in ("early repair(duplicates)", "repair(blocks)"):
        with pytest.raises(SystemExit):
            nodes.after_node(1, node)
    assert len(nodes.said) == 2
