"""Round 1 from the early families: kept only when it lowers the ERRORs the input had."""

from __future__ import annotations

import multiprocessing
import os
import sqlite3
import zipfile
from concurrent.futures import Future
from pathlib import Path
from typing import Any, cast

import pytest

from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.api.web import web_folder
from gtfsrepair.orchestrator import graph as graph_module
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeRunner
from gtfsrepair.orchestrator.graph import Check, Graph, JobInput
from gtfsrepair.orchestrator.refine import Progress
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator import warm as warm_jvm
from gtfsrepair.validator.runner import Report, ValidatorLimits, start_options
from tests.feeds import BASE, BROKEN, OVERLAP, make_feed, stop_times

BLOCK = "block_trips_with_overlapping_stop_times"
Errors = dict[str, int]


def by_content(before: Errors, after: Errors) -> Check:
    """Stand in for the validator: the input gets one report, the moved block the other."""

    def check(feed: FeedState, limits: ValidatorLimits) -> Report:
        del limits
        moved = "B1-2" in feed.path("trips.txt").read_text(encoding="utf-8")
        return Report(errors=after if moved else before)

    return check


def build(root: Path, check: Check) -> Graph:
    blobs = BlobStore(root / "blobs")
    nodes = NodeRunner("j_early", LocalLedger(Database(root / "a.db"), blobs), blobs)
    feed = make_feed(root / "feed.zip", **OVERLAP)
    return Graph(
        JobInput("j_early", upload_sha256=blobs.put(feed)), nodes, blobs, NoKeyChooser(), check
    )


def test_the_early_round_is_kept_when_errors_fall(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({BLOCK: 1}, {}))
    result = graph.run()
    assert result.verdict == "repaired"
    assert "early repair(blocks)" in graph.nodes.ran
    assert graph.nodes.ran.count("revalidate") == 1


def test_a_resumed_job_loads_the_early_round(tmp_path: Path) -> None:
    build(tmp_path, by_content({BLOCK: 1}, {})).run()
    again = build(tmp_path, by_content({BLOCK: 1}, {}))
    again.run()
    assert again.nodes.ran == []
    assert "early repair(blocks)" in again.nodes.skipped


def test_a_lost_early_node_is_worked_out_again(tmp_path: Path) -> None:
    first = build(tmp_path, by_content({BLOCK: 1}, {}))
    first.run()
    with sqlite3.connect(tmp_path / "a.db") as db:
        db.execute("DELETE FROM checkpoints WHERE node IN ('early apply(blocks)', 'revalidate')")
    again = build(tmp_path, by_content({BLOCK: 1}, {}))
    assert again.run().verdict == "repaired"
    assert "early apply(blocks)" in again.nodes.ran


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({}, {}),
        ({"duplicate_key": 1}, {}),
        ({BLOCK: 1}, {BLOCK: 1}),
        ({BLOCK: 1}, {BLOCK: 2}),
        ({"decreasing_shape_distance": 1}, {}),
    ],
)
def test_the_early_round_is_dropped(tmp_path: Path, before: Errors, after: Errors) -> None:
    graph = build(tmp_path, by_content(before, after))
    graph.run()
    assert not any(node.startswith("early") for node in graph.nodes.ran)


def test_a_broken_invariant_drops_the_early_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lost(*args: object) -> dict[str, Any]:
        del args
        return {"pass": False, "trips": [3, 2]}

    monkeypatch.setattr(graph_module, "no_loss", lost)
    graph = build(tmp_path, by_content({BLOCK: 1}, {}))
    graph.run()
    assert not any(node.startswith("early") for node in graph.nodes.ran)


def test_small_feeds_start_the_jvm_fast(tmp_path: Path) -> None:
    jar = tmp_path / "v.jar"
    assert start_options(jar, fast=False) == []
    first = start_options(jar, fast=True)
    assert first[:2] == ["-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC"]
    assert first[2] == f"-XX:ArchiveClassesAtExit={jar.with_suffix('.jsa')}"
    jar.with_suffix(".jsa").write_bytes(b"x")
    assert start_options(jar, fast=True)[2] == f"-XX:SharedArchiveFile={jar.with_suffix('.jsa')}"
    assert start_options(jar, fast=False) == [f"-XX:SharedArchiveFile={jar.with_suffix('.jsa')}"]


def test_an_early_process_that_died_found_nothing(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    feed = FeedState.unpack(make_feed(tmp_path / "feed.zip", **OVERLAP), blobs)
    ahead = graph_module.EarlyProcess(blobs.root, Progress(files=feed.files), 1)
    ahead.process.kill()
    ahead.process.join()
    assert ahead.result(lambda _text: None) is None


def test_once_the_report_is_known_only_its_families_run(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({BLOCK: 1}, {}))
    feed = FeedState.unpack(make_feed(tmp_path / "f.zip", **OVERLAP), graph.blobs)
    progress = Progress(files=feed.files)
    assert graph._early(progress, lambda: frozenset({"duplicate_key"})).moved == []
    assert graph._early(progress, lambda: frozenset({BLOCK})).moved == ["blocks"]


def test_a_pinned_feed_already_stored_is_not_downloaded_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = build(tmp_path, by_content({}, {}))
    digest = graph.job.upload_sha256

    def no_download(*_args: object) -> None:
        raise AssertionError

    monkeypatch.setattr(graph_module, "download", no_download)
    graph.job.upload_sha256, graph.job.sha256 = "", digest
    graph.job.feed_url = "https://example.com/feed.zip"
    assert graph._fetch().data["zip"] == digest


def test_the_first_cited_change_shows_before_the_verdict(tmp_path: Path) -> None:
    build(tmp_path, by_content({BLOCK: 1}, {})).run()
    lines = Database(tmp_path / "a.db").events("j_early")
    nodes = [line.node for line in lines]
    said = lines[nodes.index("found")].text
    assert said.startswith("1 cited changes, first trips.txt row ")
    assert said.endswith(f"({BLOCK})")
    assert nodes.index("found") < nodes.index("deliver")


def test_the_warm_up_runs_on_the_bundled_tiny_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Path] = []
    monkeypatch.setattr(warm_jvm, "start", started.append)
    monkeypatch.setattr(graph_module, "WARM_ROUNDS", 1)
    monkeypatch.setattr(graph_module, "WARM_COPIES", 2)
    graph_module.warm(web_folder() / "warm.zip")
    assert len(started) == 1


def test_before_the_report_duplicates_reads_only_small_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = build(tmp_path, by_content({}, {}))
    feed = FeedState.unpack(make_feed(tmp_path / "b.zip", **BROKEN), graph.blobs)
    progress = Progress(files=feed.files)
    assert "duplicates" in graph._early(progress, lambda: None).moved
    monkeypatch.setattr(graph_module, "GUESS_BYTES", 1)
    assert "duplicates" not in graph._early(progress, lambda: None).moved
    assert "duplicates" in graph._early(progress, lambda: frozenset({"duplicate_key"})).moved


def test_a_stopped_early_process_ends(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    feed = FeedState.unpack(make_feed(tmp_path / "feed.zip", **OVERLAP), blobs)
    ahead = graph_module.EarlyProcess(blobs.root, Progress(files=feed.files), 1)
    ahead.stop()
    assert not ahead.process.is_alive()


def test_an_early_process_past_its_time_found_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    feed = FeedState.unpack(make_feed(tmp_path / "feed.zip", **OVERLAP), blobs)
    monkeypatch.setattr(graph_module, "EARLY_WAIT_S", -1.0)
    ahead = graph_module.EarlyProcess(blobs.root, Progress(files=feed.files), 1)
    assert ahead.result(lambda _text: None) is None
    assert not ahead.process.is_alive()


class Ended:
    """A process that has ended."""

    def is_alive(self) -> bool:
        return False

    def join(self) -> None:
        """Nothing to wait for."""


def quiet_process(sent: list[object]) -> graph_module.EarlyProcess:
    """An EarlyProcess whose process has ended, with these messages waiting on its pipe."""
    ahead = object.__new__(graph_module.EarlyProcess)
    ahead.final = None
    ahead.pipe, writer = multiprocessing.Pipe(duplex=False)
    for message in sent:
        writer.send(message)
    ahead.process = cast(Any, Ended())
    ahead.writer = writer  # type: ignore[attr-defined]  # keeps the pipe open: no end of file
    return ahead


def test_an_empty_line_is_not_said_and_an_ended_process_found_nothing() -> None:
    said: list[str] = []
    ahead = quiet_process([("found", "")])
    ahead.heard(said.append)
    assert ahead.result(said.append) is None
    assert said == []


def test_a_thread_line_that_is_empty_is_not_said() -> None:
    said: list[str] = []
    graph_module.EarlyThread(Future(), [""]).heard(said.append)
    assert said == []


def test_no_change_rows_say_nothing(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({}, {}))
    feed = FeedState.unpack(make_feed(tmp_path / "f.zip", **OVERLAP), graph.blobs)
    assert graph._first_found(graph_module.Early([], Progress(files=feed.files), [])) == ""


def test_the_early_child_hears_the_codes_and_sends_its_line_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("nice", "setpgrp"):
        monkeypatch.setattr(os, name, lambda *_args: None, raising=False)
    blobs = BlobStore(tmp_path / "blobs")
    feed = FeedState.unpack(make_feed(tmp_path / "feed.zip", **OVERLAP), blobs)
    reader, pipe = multiprocessing.Pipe(duplex=False)
    inbox, outbox = multiprocessing.Pipe(duplex=False)
    outbox.send(frozenset({BLOCK}))
    progress = Progress(files=feed.files)
    start = {"root": str(blobs.root), "files": progress.to_json(), "size": 1}
    graph_module._early_child(pipe, inbox, start)
    kind, text = reader.recv()
    assert (kind, text.endswith(f"({BLOCK})")) == ("found", True)
    assert reader.recv()[0] == "done"


def test_rounds_go_on_after_a_kept_early_round(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({BLOCK: 1, "duplicate_key": 1}, {"duplicate_key": 1}))
    graph.run()
    assert "early repair(blocks)" in graph.nodes.ran
    assert "repair(duplicates)" in graph.nodes.ran


def test_the_zip_written_in_the_early_round_is_the_one_delivered(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({BLOCK: 1}, {}))
    graph.run()
    assert graph.delivered["output.zip"] in graph.zipped.values()


def test_a_stop_past_its_shape_waits_for_the_report(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({}, {}))
    stops = BASE["stops.txt"].replace("34.0300", "34.0310")
    past = stop_times({"T1": 8, "T2": 9, "T3": 8}, ("0", "1112", "2224", "3400"))
    feed = FeedState.unpack(
        make_feed(tmp_path / "p.zip", stop_times=past, stops=stops), graph.blobs
    )
    progress = Progress(files=feed.files)
    assert "stop_distances" not in graph._early(progress, lambda: None).moved
    exceeds = frozenset({"trip_distance_exceeds_shape_distance"})
    assert "stop_distances" in graph._early(progress, lambda: exceeds).moved


def test_after_a_change_the_early_round_guesses_no_more(tmp_path: Path) -> None:
    graph = build(tmp_path, by_content({}, {}))
    feed = FeedState.unpack(make_feed(tmp_path / "b.zip", **BROKEN), graph.blobs)
    progress = Progress(files=feed.files)
    assert graph._early(progress, lambda: None).moved == ["duplicates"]
    both = frozenset({"duplicate_key", "decreasing_or_equal_stop_time_distance"})
    assert graph._early(progress, lambda: both).moved == ["duplicates", "stop_distances"]


def test_the_warm_up_feed_repeats_the_trips_under_new_ids(tmp_path: Path) -> None:
    larger = graph_module._repeated(web_folder() / "warm.zip", tmp_path / "l.zip", 3)
    with zipfile.ZipFile(larger) as made:
        trips = made.read("trips.txt").decode().splitlines()
        times = made.read("stop_times.txt").decode().splitlines()
        stops = made.read("stops.txt").decode().splitlines()
    assert len(trips) == 1 + 3 * 3
    assert len(times) == 1 + 3 * 12
    assert trips[1].split(",")[2] == "T1-0"
    assert trips[-1].split(",")[5] == "B2-2"
    assert len(stops) == 5


def test_without_threads_the_job_runs_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graph_module, "THREADS", False)
    graph = build(tmp_path, by_content({BLOCK: 1}, {}))
    result = graph.run()
    assert result.verdict == "repaired"
    assert not any(name.startswith("early ") for name in graph.nodes.ran)
