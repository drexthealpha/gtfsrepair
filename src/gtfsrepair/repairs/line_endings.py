"""invalid_line_ending: rewrites CR and CRCRLF as CRLF or LF, whichever the file already uses."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from gtfsrepair.repairs.base import WHOLE_ROW, Cell, Outcome, RepairContext

CODE = "invalid_line_ending"
LONE = re.compile(rb"\r+\n|\r+|\n")


def files_named(context: RepairContext) -> list[str]:
    """Return the files the report names."""
    names = [str(item.get("filename", "")) for item in context.report.samples.get(CODE, [])]
    return sorted({name for name in names if context.feed.has(name)})


def repair(context: RepairContext) -> tuple[Outcome, dict[str, str]]:
    """Rewrite each named file; every other byte is kept."""
    outcome, feed = Outcome(), context.feed
    replaced: dict[str, str] = {}
    for file in files_named(context):
        data = feed.path(file).read_bytes()
        ending = b"\r\n" if data.count(b"\r\n") > data.count(b"\r\r\n") else b"\n"
        fixed = LONE.sub(ending, data)
        if fixed == data:
            continue
        handle, name = tempfile.mkstemp(dir=feed.blobs.root, suffix=".part")
        with os.fdopen(handle, "wb") as sink:
            sink.write(fixed)
        replaced[file] = feed.blobs.put(Path(name), move=True)
        cell = Cell(file, 1, {"filename": file}, WHOLE_ROW)
        bad = len(re.findall(rb"\r(?!\n)", data))
        new = "CRLF" if ending == b"\r\n" else "LF"
        outcome.record(cell, ("CR", new), CODE, f"{bad} carriage returns rewritten as {new}")
    return outcome, replaced
