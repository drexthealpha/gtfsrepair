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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gtfsrepair.errors import (
    JavaMissingError,
    ValidatorFailedError,
    ValidatorOutOfMemoryError,
    ValidatorTimeoutError,
)
from gtfsrepair.http.client import download

VERSION = "9.0.0"
JAR_URL = (
    "https://github.com/MobilityData/gtfs-validator/releases/download/"
    f"v{VERSION}/gtfs-validator-{VERSION}-cli.jar"
)
JAR_SHA256 = "80aaf4d745058c77e67307565048a40d42c521a55887f2c8f197481af3e14350"
JAR_MAX_BYTES = 100_000_000
KILLED = 137
OOM_TEXT = "java.lang.OutOfMemoryError"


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
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(f".{os.getpid()}.part")
        download(JAR_URL, part, JAR_MAX_BYTES)
        part.replace(path)
    if sha256_file(path) != JAR_SHA256:
        detail = f"{path} is not gtfs-validator {VERSION}"
        raise ValidatorFailedError(detail)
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
    """Heap and wall clock limit for one size class."""

    heap: str = "768m"
    seconds: int = 180
    threads: int = 2


def limits_for(zip_bytes: int) -> ValidatorLimits:
    """Pick heap and time limit by zip size: 3 times the measured time of the size class.

    GTFSREPAIR_HEAP sets the heap of a large worker, such as a runner.
    """
    heap = os.environ.get("GTFSREPAIR_HEAP")
    if heap:
        return ValidatorLimits(heap, 900 * 3, 4)
    small, national = 40_000_000, 320_000_000
    if zip_bytes < small:
        return ValidatorLimits("768m", 180)
    if zip_bytes < national:
        return ValidatorLimits("3g", 300 * 3)
    return ValidatorLimits("5g", 900 * 3)


def release_memory() -> None:
    """Give this process's free memory back before Java starts beside it."""
    gc.collect()
    if sys.platform == "linux":
        ctypes.CDLL("libc.so.6").malloc_trim(0)


def validate(feed_zip: Path, out_dir: Path, limits: ValidatorLimits | None = None) -> Report:
    """Validate a zip or a folder; raise a typed error on memory, time or crash."""
    limits = limits or limits_for(feed_zip.stat().st_size)
    java = shutil.which("java")
    if java is None:
        raise JavaMissingError
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [java, f"-Xmx{limits.heap}", "-XX:-UseBASE64Intrinsics", "-jar", str(jar_path())]
    command += ["-i", str(feed_zip), "-o", str(out_dir), "-t", str(limits.threads), "-svu"]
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
