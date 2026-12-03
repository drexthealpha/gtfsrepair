"""Round 1 from the early families: kept only when it lowers the ERRORs the input had."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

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
from gtfsrepair.validator.runner import Report, ValidatorLimits, start_options
from tests.feeds import BROKEN, OVERLAP, make_feed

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


def test_the_warm_up_runs_on_the_bundled_tiny_feed() -> None:
    graph_module.warm(web_folder() / "warm.zip")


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
