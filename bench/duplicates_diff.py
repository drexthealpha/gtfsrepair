"""Exact diff of two duplicates modules on real feeds: edits, changes, cases and decisions.

usage: duplicates_diff.py <old duplicates.py> <feed.zip>...
"""

import importlib.util
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType

from gtfsrepair.repairs import duplicates
from gtfsrepair.repairs.base import RepairContext
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report


def load(path: str) -> ModuleType:
    """Import a module from a file."""
    spec = importlib.util.spec_from_file_location("duplicates_old", path)
    if spec is None or spec.loader is None:
        raise SystemExit(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["duplicates_old"] = module
    spec.loader.exec_module(module)
    return module


def outcome(module: ModuleType, blobs: BlobStore, feed: FeedState) -> tuple[float, list[str]]:
    """Run one module on a feed with the code and no samples, as the early round does."""
    started = time.perf_counter()
    report = Report(errors={duplicates.CODE: 1})
    found = module.repair(RepairContext(FeedState(blobs, feed.files), report))
    seconds = time.perf_counter() - started
    cases = [case.case_id for case in found.cases]
    return seconds, [repr(found.edits), repr(found.changes), repr(cases), repr(found.decisions)]


def main() -> None:
    old = load(sys.argv[1])
    blobs = BlobStore(Path(tempfile.mkdtemp()))
    differ = 0
    for name in sys.argv[2:]:
        feed = FeedState.unpack(Path(name), blobs)
        (was, a), (now, b) = outcome(old, blobs, feed), outcome(duplicates, blobs, feed)
        differ += a != b
        count = a[1].count("ChangeRow(")
        verdict = "same" if a == b else "DIFFERENT"
        line = f"{Path(name).name} {verdict} changes {count} old {was:.2f} s new {now:.2f} s"
        sys.stdout.write(line + chr(10))
    sys.stdout.write(f"feeds {len(sys.argv) - 2} different {differ}" + chr(10))


if __name__ == "__main__":
    main()
