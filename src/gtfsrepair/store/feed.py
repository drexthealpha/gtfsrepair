"""A feed as a list of immutable files: unpack guard, edits, and the output zip."""

from __future__ import annotations

import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from gtfsrepair.errors import (
    FeedMissingFileError,
    FeedNotZipError,
    FeedTooLargeError,
    FeedUnsafeError,
)
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.validator.stream import FileEdits, header_of, rewrite

MAX_ENTRIES = 2_000
MAX_UNPACKED = 12_000_000_000
MAX_RATIO = 200
RATIO_FLOOR = 50_000_000
FIXED_TIME = (2026, 12, 1, 0, 0, 0)


def _check_entry(entry: zipfile.ZipInfo) -> None:
    """Refuse unsafe paths and zip bombs before any byte is written."""
    name = PurePosixPath(entry.filename)
    if name.is_absolute() or ".." in name.parts or "\\" in entry.filename:
        raise FeedUnsafeError(entry.filename)
    packed = max(entry.compress_size, 1)
    if entry.file_size > RATIO_FLOOR and entry.file_size / packed > MAX_RATIO:
        raise FeedUnsafeError(entry.filename)


def _open(feed_zip: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(feed_zip)
    except (zipfile.BadZipFile, OSError) as exc:
        raise FeedNotZipError(str(feed_zip)) from exc


def _entries(archive: zipfile.ZipFile, feed_zip: Path) -> list[zipfile.ZipInfo]:
    """Return the files of a zip after every check on its directory."""
    entries = [entry for entry in archive.infolist() if not entry.is_dir()]
    if len(entries) > MAX_ENTRIES:
        raise FeedUnsafeError("too many files")  # noqa: TRY003 - short detail for the log
    if sum(entry.file_size for entry in entries) > MAX_UNPACKED:
        raise FeedTooLargeError(str(feed_zip))
    for entry in entries:
        _check_entry(entry)
    if not any(entry.filename.endswith(".txt") for entry in entries):
        raise FeedMissingFileError(str(feed_zip))
    return entries


@dataclass(frozen=True)
class FeedState:
    """File name to sha256 of its bytes, plus the store that holds them."""

    blobs: BlobStore
    files: dict[str, str]

    @staticmethod
    def guard(feed_zip: Path) -> None:
        """Read only the zip's directory and refuse it on any limit; nothing is written."""
        with _open(feed_zip) as archive:
            _entries(archive, feed_zip)

    @classmethod
    def unpack(cls, feed_zip: Path, blobs: BlobStore) -> FeedState:
        """Unpack a zip into the store, entry by entry, inside the limits."""
        files: dict[str, str] = {}
        with _open(feed_zip) as archive:
            for entry in _entries(archive, feed_zip):
                files[entry.filename] = _extract(archive, entry, blobs)
        return cls(blobs, files)

    def has(self, name: str) -> bool:
        """Return True when the feed holds the file."""
        return name in self.files

    def path(self, name: str) -> Path:
        """Return the stored bytes of a file. Never write to it."""
        return self.blobs.path(self.files[name])

    def header(self, name: str) -> list[str]:
        """Return the column names of a file, empty when absent."""
        return header_of(self.path(name)) if self.has(name) else []

    def apply(self, edits: dict[str, FileEdits]) -> FeedState:
        """Return a new state with the edits applied; the old state stays intact."""
        files = dict(self.files)
        for name, edit in edits.items():
            if edit.empty:
                continue
            handle, part = tempfile.mkstemp(dir=self.blobs.root, suffix=".part")
            os.close(handle)
            rewrite(self.path(name), Path(part), edit)
            files[name] = self.blobs.put(Path(part), move=True)
        return FeedState(self.blobs, files)

    def materialize(self, folder: Path) -> Path:
        """Place every file in a folder for the validator."""
        for name, digest in self.files.items():
            self.blobs.link(digest, folder / name)
        return folder

    def write_zip(self, target: Path) -> Path:
        """Write the output zip with fixed times, so equal content gives equal bytes."""
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name in sorted(self.files):
                entry = zipfile.ZipInfo(name, FIXED_TIME)
                entry.compress_type = zipfile.ZIP_DEFLATED
                size = self.path(name).stat().st_size
                big = size >= zipfile.ZIP64_LIMIT
                with (
                    self.path(name).open("rb") as source,
                    archive.open(entry, "w", force_zip64=big) as sink,
                ):
                    while block := source.read(1 << 20):
                        sink.write(block)
        return target


def _check_size(entry: zipfile.ZipInfo, written: int) -> None:
    if written > entry.file_size:
        raise FeedUnsafeError(entry.filename)


def _extract(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, blobs: BlobStore) -> str:
    """Stream one entry into the store, refusing more bytes than it declared."""
    handle, name = tempfile.mkstemp(dir=blobs.root, suffix=".part")
    part = Path(name)
    written = 0
    try:
        with os.fdopen(handle, "wb") as sink, archive.open(entry) as source:
            while block := source.read(1 << 20):
                written += len(block)
                _check_size(entry, written)
                sink.write(block)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        part.unlink(missing_ok=True)
        raise FeedNotZipError(entry.filename) from exc
    except FeedUnsafeError:
        part.unlink(missing_ok=True)
        raise
    return blobs.put(part, move=True)
