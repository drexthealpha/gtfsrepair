"""Content-addressed files: every node output is stored once under its sha256."""

from __future__ import annotations

import contextlib
import os
import shutil
from pathlib import Path

from gtfsrepair.validator.runner import sha256_file


class BlobStore:
    """Stores files under <root>/<sha256>; storing the same bytes twice is a no-op."""

    def __init__(self, root: Path) -> None:
        self.root = root
        with contextlib.suppress(OSError):
            root.mkdir(parents=True, exist_ok=True)

    def path(self, digest: str) -> Path:
        """Return where a blob lives."""
        return self.root / digest

    def has(self, digest: str) -> bool:
        """Return True when the blob is stored."""
        return self.path(digest).exists()

    def put(self, source: Path, *, move: bool = False) -> str:
        """Store a file and return its sha256."""
        digest = sha256_file(source)
        target = self.path(digest)
        if target.exists():
            if move:
                source.unlink()
            return digest
        part = target.with_suffix(f".{os.getpid()}.part")
        if move:
            shutil.move(source, part)
        else:
            shutil.copyfile(source, part)
        part.replace(target)
        return digest

    def put_bytes(self, data: bytes) -> str:
        """Store bytes and return their sha256."""
        part = self.root / f"bytes.{os.getpid()}.{id(data)}.part"
        part.write_bytes(data)
        return self.put(part, move=True)

    def link(self, digest: str, target: Path) -> None:
        """Place a blob at `target`, by hard link when the disk allows it."""
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        try:
            os.link(self.path(digest), target)
        except OSError:
            shutil.copyfile(self.path(digest), target)
