"""Exact diff of two shape_dist modules on real feeds: both families, every code in the report.

usage: shape_dist_diff.py <old shape_dist.py> <feed.zip>...
"""

import importlib.util
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType

from gtfsrepair.repairs import shape_dist
from gtfsrepair.repairs.base import RepairContext
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report

CODES = (shape_dist.STOP_TIMES, shape_dist.EXCEEDS, shape_dist.EQUAL, shape_dist.DECREASE)


def load(path: str) -> ModuleType:
    """Import a module from a file."""
    spec = importlib.util.spec_from_file_location("shape_dist_old", path)
    if spec is None or spec.loader is None:
        raise SystemExit(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["shape_dist_old"] = module
    spec.loader.exec_module(module)
    return module


def outcomes(module: ModuleType, blobs: BlobStore, feed: FeedState) -> tuple[float, list[str]]:
    """Run both families and return their edits, changes, cases and decisions."""
    started = time.perf_counter()
    out = []
    runs = [
        (module.repair_shapes, CODES),
        (module.repair_stop_times, CODES),
        (module.repair_stop_times, (shape_dist.STOP_TIMES,)),
    ]
    for family, codes in runs:
        context = RepairContext(
            FeedState(blobs, feed.files), Report(errors=dict.fromkeys(codes, 1))
        )
        found = family(context)
        cases = [case.case_id for case in found.cases]
        out += [repr(found.edits), repr(found.changes), repr(cases), repr(found.decisions)]
    return time.perf_counter() - started, out


def main() -> None:
    old = load(sys.argv[1])
    blobs = BlobStore(Path(tempfile.mkdtemp()))
    differ = 0
    was = now = 0.0
    for name in sys.argv[2:]:
        feed = FeedState.unpack(Path(name), blobs)
        (a_s, a), (b_s, b) = outcomes(old, blobs, feed), outcomes(shape_dist, blobs, feed)
        was, now = was + a_s, now + b_s
        if a != b:
            differ += 1
            sys.stdout.write(f"DIFFERENT {Path(name).name}\n")
        count = a[1].count("ChangeRow(") + a[5].count("ChangeRow(")
        sys.stdout.write(f"{Path(name).name} changes {count} old {a_s:.2f} s new {b_s:.2f} s\n")
    sys.stdout.write(
        f"feeds {len(sys.argv) - 2} different {differ} old {was:.1f} s new {now:.1f} s\n"
    )


if __name__ == "__main__":
    main()
