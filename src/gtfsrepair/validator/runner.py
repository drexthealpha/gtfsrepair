"""Runs MobilityData gtfs-validator v9.0.0, pinned by sha256, and reads its report."""

from __future__ import annotations

import ctypes
import gc
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gtfsrepair.errors import (
    JavaMissingError,
    ValidatorFailedError,
    ValidatorOutOfMemoryError,
    ValidatorTimeoutError,
)
from gtfsrepair.http.client import TIMEOUT_S, download
from gtfsrepair.validator import warm

VERSION = "9.0.0"
JAR_URL = (
    "https://github.com/MobilityData/gtfs-validator/releases/download/"
    f"v{VERSION}/gtfs-validator-{VERSION}-cli.jar"
)
JAR_SHA256 = "80aaf4d745058c77e67307565048a40d42c521a55887f2c8f197481af3e14350"
JAR_MAX_BYTES = 100_000_000
JAR_LOCK = threading.Lock()
"""Two validations of one job start together; one download serves both."""
JAR_CHECKED: set[tuple[str, int, int]] = set()
"""Files whose hash matched, by path, size and time written; a file written again is hashed."""
KILLED = 137
OOM_TEXT = "java.lang.OutOfMemoryError"
THREADS = 2
"""The validator's -t, as in the BEAT-rev7 command: 4 threads gave no gain in the controls of
bench/results/line13-2026-12-02.json and leave less CPU for the rest of the job."""
SMALL_FEED_BYTES = 10_000_000
"""Below this size the C1 compiler and serial GC win; above it the default compilers win.

From the controls of bench/results/line13-2026-12-02.json (validator alone, same runner): C1,
serial GC and the class archive took the mean of 61 feeds from 2.06 s to 1.32 s, but the
22 MB feed from 7.65 s to 10.46 s; a 2 GB heap with the archive took it to 7.40 s."""


def sha256_file(path: Path) -> str:
    """Return the sha256 of a file, read in 1 MiB blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def jar_path() -> Path:
    """Return the pinned JAR, downloading it once; refuse any other file."""
    path = Path(os.environ.get("GTFSREPAIR_JAR", Path.home() / ".cache/gtfsrepair/validator.jar"))
    with JAR_LOCK:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(f".{os.getpid()}.part")
            download(JAR_URL, part, JAR_MAX_BYTES)
            part.replace(path)
    state = path.stat()
    seen = (str(path), state.st_size, state.st_mtime_ns)
    if seen in JAR_CHECKED:
        return path
    if sha256_file(path) != JAR_SHA256:
        detail = f"{path} is not gtfs-validator {VERSION}"
        raise ValidatorFailedError(detail)
    JAR_CHECKED.add(seen)
    return path


@dataclass(frozen=True)
class Report:
    """The parts of report.json this system uses."""

    errors: dict[str, int] = field(default_factory=dict)
    warnings: dict[str, int] = field(default_factory=dict)
    samples: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    version: str = VERSION
    seconds: float = 0.0
    peak_mb: int = 0

    @property
    def error_total(self) -> int:
        """Return the number of ERROR notices."""
        return sum(self.errors.values())


def read_report(path: Path) -> Report:
    """Read report.json written by the validator."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    errors: dict[str, int] = {}
    warnings: dict[str, int] = {}
    samples: dict[str, list[dict[str, Any]]] = {}
    for notice in raw.get("notices", []):
        code, total = notice["code"], int(notice["totalNotices"])
        if notice["severity"] == "ERROR":
            errors[code] = errors.get(code, 0) + total
            samples[code] = notice.get("sampleNotices", [])
        elif notice["severity"] == "WARNING":
            warnings[code] = warnings.get(code, 0) + total
    summary = raw.get("summary", {})
    memory = [int(m.get("usedMemory", 0)) for m in summary.get("memoryUsageRecords", [])]
    return Report(
        errors=errors,
        warnings=warnings,
        samples=samples,
        version=str(summary.get("validatorVersion", "")),
        seconds=float(summary.get("validationTimeSeconds", 0.0)),
        peak_mb=max(memory, default=0) >> 20,
    )


@dataclass(frozen=True)
class ValidatorLimits:
    """Heap and wall clock limit for one size class. The clock is the OpenAI SDK default."""

    heap: str = "768m"
    seconds: int = int(TIMEOUT_S)
    threads: int = 2
    fast_start: bool = False
    parallel_gc: bool = False


def limits_for(zip_bytes: int) -> ValidatorLimits:
    """Pick the heap by zip size. GTFSREPAIR_HEAP sets the heap of a large worker."""
    heap = os.environ.get("GTFSREPAIR_HEAP")
    if heap:
        return ValidatorLimits(heap, threads=4)
    small, national = 40_000_000, 320_000_000
    if zip_bytes < SMALL_FEED_BYTES:
        return ValidatorLimits("768m", threads=THREADS, fast_start=True)
    if zip_bytes < small:
        return ValidatorLimits("2g", threads=THREADS, parallel_gc=True)
    if zip_bytes < national:
        return ValidatorLimits("3g")
    return ValidatorLimits("5g")


def start_options(jar: Path, fast: bool) -> list[str]:
    """A class-data archive of the JAR for every feed; for a small one also C1 and serial GC.

    The first small run writes the archive when it exits; later runs load it. Same report either
    way.
    """
    archive = jar.with_suffix(".jsa")
    if not fast:
        return [f"-XX:SharedArchiveFile={archive}"] if archive.exists() else []
    share = (
        f"-XX:SharedArchiveFile={archive}"
        if archive.exists()
        else f"-XX:ArchiveClassesAtExit={archive}"
    )
    return ["-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC", share]


def release_memory() -> None:
    """Give this process's free memory back before Java starts beside it."""
    gc.collect()
    if sys.platform == "linux":
        ctypes.CDLL("libc.so.6").malloc_trim(0)


WARM_HEAPS = ("768m", "2g")
"""The size classes the warm JVM takes; a larger feed gets a JVM of its own."""


def _warm_report(
    arguments: list[str], out_dir: Path, limits: ValidatorLimits, feed_zip: Path
) -> Report | None:
    """Run in the warm JVM when there is one and the feed is in its size classes."""
    if limits.heap not in WARM_HEAPS:
        return None
    try:
        took = warm.run(arguments, limits.seconds)
    except TimeoutError as exc:
        raise ValidatorTimeoutError(str(feed_zip)) from exc
    report = out_dir / "report.json"
    return read_report(report) if took and report.exists() else None


def validate(feed_zip: Path, out_dir: Path, limits: ValidatorLimits | None = None) -> Report:
    """Validate a zip or a folder; raise a typed error on memory, time or crash."""
    limits = limits or limits_for(feed_zip.stat().st_size)
    java = shutil.which("java")
    if java is None:
        raise JavaMissingError
    out_dir.mkdir(parents=True, exist_ok=True)
    jar = jar_path()
    arguments = ["-i", str(feed_zip), "-o", str(out_dir), "-t", str(limits.threads), "-svu"]
    found = _warm_report(arguments, out_dir, limits, feed_zip)
    if found is not None:
        return found
    command = [java, f"-Xmx{limits.heap}", "-XX:-UseBASE64Intrinsics"]
    if limits.parallel_gc:
        command += ["-XX:+UseParallelGC", f"-Xms{limits.heap}"]
    command += [*start_options(jar, limits.fast_start), "-jar", str(jar)]
    command += arguments
    log_file = out_dir / "validator.log"
    release_memory()
    with log_file.open("wb") as sink:
        try:
            done = subprocess.run(  # noqa: S603 - fixed program, paths made by this system
                command, stdout=sink, stderr=sink, timeout=limits.seconds, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise ValidatorTimeoutError(str(feed_zip)) from exc
    report = out_dir / "report.json"
    tail = log_file.read_text(encoding="utf-8", errors="replace")[-20000:]
    if OOM_TEXT in tail or done.returncode == KILLED:
        raise ValidatorOutOfMemoryError(limits.heap)
    if not report.exists():
        raise ValidatorFailedError(tail[-400:])
    return read_report(report)
