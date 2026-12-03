"""The edge paths of the validator runner, the stream reader, the no-loss checks and the feed."""

import ctypes
import io
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import ClassVar

import pytest

from gtfsrepair import browser
from gtfsrepair.browser import BrowserJob
from gtfsrepair.errors import (
    FeedNotZipError,
    FeedTooLargeError,
    FeedUnsafeError,
    JavaMissingError,
    ValidatorFailedError,
    ValidatorOutOfMemoryError,
    ValidatorTimeoutError,
)
from gtfsrepair.store import feed
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState, _check_size
from gtfsrepair.validator import runner
from gtfsrepair.validator.invariants import (
    FeedFacts,
    clock,
    count_records,
    feed_counts,
    feed_facts,
    no_loss,
)
from gtfsrepair.validator.runner import (
    OOM_TEXT,
    Report,
    ValidatorLimits,
    limits_for,
    read_report,
    release_memory,
    validate,
)
from gtfsrepair.validator.stream import FileEdits, count_rows, header_of, lines_of, select
from tests.feeds import make_feed

# --- invariants ---------------------------------------------------------------------------------


def test_clock_refuses_bad_text() -> None:
    assert clock("08:00") is None
    assert clock("aa:bb:cc") is None
    assert clock("01:00:01") == 3601


def test_facts_without_trips_or_stop_times(tmp_path: Path) -> None:
    stops = tmp_path / "stops.txt"
    stops.write_text("stop_id\nS1\nS1\n\nS2\n", encoding="utf-8")
    facts = feed_facts(lambda name: stops if name == "stops.txt" else None)
    assert facts.counts() == {"trips": 0, "stops": 2, "routes": 0, "stop_times": 0}
    assert facts.service_seconds == {}


def test_spans_skip_bad_times_and_widen_both_ways(tmp_path: Path) -> None:
    times = tmp_path / "stop_times.txt"
    rows = ["trip_id,arrival_time,departure_time", "T1,09:00:00,09:00:00", "T1,,bad"]
    rows += ["T1,08:00:00,08:00:00", "T1,10:00:00,10:00:00"]
    times.write_text("\n".join(rows) + "\n", encoding="utf-8")
    facts = feed_facts(lambda name: times if name == "stop_times.txt" else None)
    assert facts.stop_times == 4
    assert facts.service_seconds == {"": 7200}
    fewer = FeedFacts(0, 0, 0, 3, {})
    assert no_loss(facts, fewer, 1)["exact_copies_of_stop_times_dropped"] == 1


# --- runner -------------------------------------------------------------------------------------


def test_report_counts_errors_and_skips_info(tmp_path: Path) -> None:
    assert Report(errors={"a": 2, "b": 3}).error_total == 5
    notices = [
        {"code": "e", "severity": "ERROR", "totalNotices": 2},
        {"code": "w", "severity": "WARNING", "totalNotices": 1},
        {"code": "i", "severity": "INFO", "totalNotices": 9},
    ]
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"notices": notices}), encoding="utf-8")
    report = read_report(path)
    assert report.errors == {"e": 2}
    assert report.warnings == {"w": 1}
    assert report.peak_mb == 0


def test_heap_by_size_and_by_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GTFSREPAIR_HEAP", raising=False)
    assert limits_for(1).heap == "768m"
    assert limits_for(100_000_000).heap == "3g"
    assert limits_for(400_000_000).heap == "5g"
    monkeypatch.setenv("GTFSREPAIR_HEAP", "7g")
    assert limits_for(1) == ValidatorLimits("7g", threads=4)


def test_a_downloaded_jar_with_another_hash_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fetch(_url: str, target: Path, _limit: int) -> None:
        target.write_bytes(b"not the validator")

    jar = tmp_path / "cache" / "validator.jar"
    monkeypatch.setenv("GTFSREPAIR_JAR", str(jar))
    monkeypatch.setattr(runner, "download", fetch)
    with pytest.raises(ValidatorFailedError):
        runner.jar_path()
    assert jar.read_bytes() == b"not the validator"


class FakeLibc:
    """Stands in for libc so malloc_trim runs on any system."""

    trims: ClassVar[list[int]] = []

    def __init__(self, name: str) -> None:
        self.name = name

    def malloc_trim(self, pad: int) -> int:
        """Record the call."""
        self.trims.append(pad)
        return 1


def test_release_memory_trims_only_on_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ctypes, "CDLL", FakeLibc)
    monkeypatch.setattr(sys, "platform", "win32")
    release_memory()
    assert FakeLibc.trims == []
    monkeypatch.setattr(sys, "platform", "linux")
    release_memory()
    assert FakeLibc.trims == [0]


@pytest.fixture
def fake_java(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Make validate find java and the JAR without starting either."""
    monkeypatch.setattr(shutil, "which", lambda _name: "java")
    monkeypatch.setattr(runner, "jar_path", lambda: tmp_path / "validator.jar")
    monkeypatch.setattr(runner, "release_memory", lambda: None)
    feed_zip = tmp_path / "feed.zip"
    feed_zip.write_bytes(b"PK")
    return feed_zip


def test_validate_without_java(monkeypatch: pytest.MonkeyPatch, fake_java: Path) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(JavaMissingError):
        validate(fake_java, fake_java.parent / "out")


def test_validate_timeout(monkeypatch: pytest.MonkeyPatch, fake_java: Path) -> None:
    def late(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(subprocess, "run", late)
    with pytest.raises(ValidatorTimeoutError):
        validate(fake_java, fake_java.parent / "out", ValidatorLimits("512m", 1))


def test_validate_out_of_memory(monkeypatch: pytest.MonkeyPatch, fake_java: Path) -> None:
    def oom(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        sink = kwargs["stdout"]
        assert isinstance(sink, io.BufferedWriter)
        sink.write(f"Exception {OOM_TEXT}: heap\n".encode())
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(subprocess, "run", oom)
    with pytest.raises(ValidatorOutOfMemoryError):
        validate(fake_java, fake_java.parent / "out")


def test_validate_killed(monkeypatch: pytest.MonkeyPatch, fake_java: Path) -> None:
    def killed(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, runner.KILLED)

    monkeypatch.setattr(subprocess, "run", killed)
    with pytest.raises(ValidatorOutOfMemoryError):
        validate(fake_java, fake_java.parent / "out")


def test_validate_without_report(monkeypatch: pytest.MonkeyPatch, fake_java: Path) -> None:
    def crash(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(subprocess, "run", crash)
    with pytest.raises(ValidatorFailedError):
        validate(fake_java, fake_java.parent / "out")


# --- stream -------------------------------------------------------------------------------------


def test_an_open_quote_at_the_end_is_one_record(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_bytes(b'a,b\n1,"open\n')
    assert list(lines_of(path)) == ["a,b\n", '1,"open\n']


def test_an_empty_file_has_no_header_and_no_rows(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_text("", encoding="utf-8")
    assert header_of(path) == []
    assert list(select(path, ("a",))) == []


def test_count_rows_with_and_without_a_filter(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_text("a\n1\n2\n3\n", encoding="utf-8")
    assert count_rows(path) == 3
    assert count_rows(path, lambda row: row.cells[0] != "2") == 2


# --- browser ------------------------------------------------------------------------------------


def test_feedback_is_logged(tmp_path: Path) -> None:
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    job.create(str(make_feed(tmp_path / "feed.zip")), "feed.zip")
    job.feedback("c1")
    rows = job.db.rows("SELECT change_id FROM feedback WHERE job_id = ?", "j_tab")
    assert [row["change_id"] for row in rows] == ["c1"]


def test_changes_stop_at_the_shown_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    source = tmp_path / "changes.json"
    source.write_text('{"rules":[\n],"changes":[\n{"id":"c1"}\n]}\n', encoding="utf-8")
    digest = job.blobs.put(source)
    monkeypatch.setattr(browser, "SHOWN", 0)
    assert job._changes(digest, {}) == []


# --- feed ---------------------------------------------------------------------------------------


def stored_zip(path: Path, text: str = "a\n1\n") -> Path:
    """Write a zip of one stored file, so its bytes can be broken in place."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("x.txt", text)
    return path


def test_too_many_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(feed, "MAX_ENTRIES", 0)
    with pytest.raises(FeedUnsafeError):
        FeedState.unpack(stored_zip(tmp_path / "f.zip"), BlobStore(tmp_path / "blobs"))


def test_too_many_bytes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(feed, "MAX_UNPACKED", 0)
    with pytest.raises(FeedTooLargeError):
        FeedState.unpack(stored_zip(tmp_path / "f.zip"), BlobStore(tmp_path / "blobs"))


def test_a_broken_entry_is_not_a_zip(tmp_path: Path) -> None:
    path = stored_zip(tmp_path / "f.zip", "a\nUNIQUE-BYTES\n")
    data = path.read_bytes()
    path.write_bytes(data.replace(b"UNIQUE-BYTES", b"unique-bytes", 1))
    blobs = BlobStore(tmp_path / "blobs")
    with pytest.raises(FeedNotZipError):
        FeedState.unpack(path, blobs)
    assert list(blobs.root.glob("*.part")) == []


def test_more_bytes_than_declared_is_unsafe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(FeedUnsafeError):
        _check_size(zipfile.ZipInfo("x.txt"), 1)

    def over(entry: zipfile.ZipInfo, _written: int) -> None:
        raise FeedUnsafeError(entry.filename)

    monkeypatch.setattr(feed, "_check_size", over)
    blobs = BlobStore(tmp_path / "blobs")
    with pytest.raises(FeedUnsafeError):
        FeedState.unpack(stored_zip(tmp_path / "f.zip"), blobs)
    assert list(blobs.root.glob("*.part")) == []


def test_an_empty_edit_keeps_the_file(tmp_path: Path) -> None:
    state = FeedState.unpack(stored_zip(tmp_path / "f.zip"), BlobStore(tmp_path / "blobs"))
    assert state.apply({"x.txt": FileEdits()}).files == state.files
    folder = state.materialize(tmp_path / "folder")
    assert (folder / "x.txt").read_bytes() == b"a\n1\n"


def test_a_feed_between_10_and_40_mb_gets_parallel_gc_and_its_heap_at_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GTFSREPAIR_HEAP", raising=False)
    limits = limits_for(30_000_000)
    assert limits == ValidatorLimits("2g", threads=runner.THREADS, parallel_gc=True)
    assert limits_for(1_000_000).fast_start
    assert not limits_for(1_000_000).parallel_gc


def test_records_are_counted_as_select_reads_them(tmp_path: Path) -> None:
    plain = tmp_path / "plain.txt"
    plain.write_text("\na,b\n1,2\n\n3,4\n", encoding="utf-8")
    quoted = tmp_path / "quoted.txt"
    quoted.write_text('a,b\n"x\ny",2\n3,4\n', encoding="utf-8")
    for path in (plain, quoted):
        assert count_records(path) == sum(1 for _ in select(path, ()))
    assert feed_counts(lambda _name: None) == FeedFacts(0, 0, 0, 0, {})


def test_a_clean_file_is_counted_by_its_line_ends(tmp_path: Path) -> None:
    for text in ("a,b\n1,2\n3,4\n", "a,b\r\n1,2\r\n3,4", "a,b\n"):
        path = tmp_path / "t.txt"
        path.write_bytes(text.encode())
        assert count_records(path) == sum(1 for _ in select(path, ()))
    (tmp_path / "e.txt").write_bytes(b"")
    assert count_records(tmp_path / "e.txt") == 0


@pytest.mark.parametrize(
    "text",
    [
        b"\na,b\n1,2\n\n3\n",
        b'a,b\r\n"x,\r\ny",2\r\n,,\r\n',
        b"a,b\n \nx\n",
        b"a,b\r1,2\r",
        b'a\n"open\nx',
        b" a,b\n 1,2",
    ],
)
def test_every_kind_of_file_is_counted_as_select_reads_it(tmp_path: Path, text: bytes) -> None:
    path = tmp_path / "t.txt"
    path.write_bytes(text)
    assert count_records(path) == sum(1 for _ in select(path, ()))


def test_the_jar_is_hashed_once_until_it_is_written_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jar = tmp_path / "validator.jar"
    jar.write_bytes(b"one")
    monkeypatch.setenv("GTFSREPAIR_JAR", str(jar))
    hashed: list[Path] = []

    def pinned(path: Path) -> str:
        hashed.append(path)
        return runner.JAR_SHA256 if path.read_bytes() == b"one" else "other"

    monkeypatch.setattr(runner, "sha256_file", pinned)
    assert runner.jar_path() == jar
    assert runner.jar_path() == jar
    assert len(hashed) == 1
    jar.write_bytes(b"other file")
    with pytest.raises(ValidatorFailedError):
        runner.jar_path()
    assert len(hashed) == 2


def test_parallel_gc_starts_the_jvm_with_its_heap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake(command: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
        seen.append(command)
        raise subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(runner, "jar_path", lambda: tmp_path / "validator.jar")
    monkeypatch.setattr(shutil, "which", lambda _name: "java")
    with pytest.raises(ValidatorTimeoutError):
        runner.validate(
            tmp_path / "feed.zip", tmp_path / "out", ValidatorLimits("2g", parallel_gc=True)
        )
    assert {"-XX:+UseParallelGC", "-Xms2g", "-Xmx2g"} <= set(seen[0])
