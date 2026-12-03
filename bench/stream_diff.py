"""Exact diff of two stream modules on real feeds: select of every column of every file.

usage: stream_diff.py <old stream.py> <feed.zip>...
"""

import importlib.util
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from types import ModuleType

from gtfsrepair.validator import stream


def load(path: str) -> ModuleType:
    """Import a module from a file."""
    spec = importlib.util.spec_from_file_location("stream_old", path)
    if spec is None or spec.loader is None:
        raise SystemExit(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["stream_old"] = module
    spec.loader.exec_module(module)
    return module


def picked(module: ModuleType, path: Path, header: list[str]) -> tuple[float, list[object]]:
    """Read a file with select of every header column and one missing column."""
    started = time.perf_counter()
    rows = list(module.select(path, [*header, "no_such_column"]))
    return time.perf_counter() - started, rows


def main() -> None:
    old = load(sys.argv[1])
    differ = files = 0
    was = now = 0.0
    for name in sys.argv[2:]:
        with tempfile.TemporaryDirectory() as work, zipfile.ZipFile(name) as archive:
            for member in archive.namelist():
                if not member.endswith(".txt") or "/" in member:
                    continue
                path = Path(archive.extract(member, work))
                header = old.header_of(path)
                (a_s, a), (b_s, b) = picked(old, path, header), picked(stream, path, header)
                was, now, files = was + a_s, now + b_s, files + 1
                if b_s > 2 * a_s + 0.5:
                    slow = f"SLOWER {Path(name).name} {member} {a_s:.2f} s to {b_s:.2f} s"
                    sys.stdout.write(slow + "\n")
                if a != b:
                    differ += 1
                    sys.stdout.write(f"DIFFERENT {Path(name).name} {member}\n")
    line = f"feeds {len(sys.argv) - 2} files {files} different {differ}"
    sys.stdout.write(f"{line} old {was:.1f} s new {now:.1f} s\n")


if __name__ == "__main__":
    main()
