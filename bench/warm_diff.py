"""Exact diff of the validator's notices: the command line in a new JVM against the warm JVM.

usage: warm_diff.py <feed.zip>...
Each feed is validated on the command line, then in the warm JVM twice at the same time, as a
job validates its input and output at once. The notices of the three reports must be equal.
"""

import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gtfsrepair.validator import warm
from gtfsrepair.validator.runner import jar_path, limits_for


def notices(folder: Path) -> object:
    """The notices of a report, the part of it a job reads."""
    return json.loads((folder / "report.json").read_text(encoding="utf-8"))["notices"]


def arguments(feed: Path, out: Path) -> list[str]:
    """The arguments of one run, as runner.validate passes them."""
    threads = str(limits_for(feed.stat().st_size).threads)
    return ["-i", str(feed), "-o", str(out), "-t", threads, "-svu"]


def main() -> None:
    jar = jar_path()
    if warm.start(jar) is None:
        sys.stdout.write("no warm JVM" + chr(10))
        raise SystemExit(1)
    differ = 0
    for name in sys.argv[1:]:
        feed = Path(name)
        with tempfile.TemporaryDirectory() as work:
            cold, one, two = (Path(work) / part for part in ("cold", "one", "two"))
            started = time.perf_counter()
            command = ["java", "-Xmx4g", "-jar", str(jar), *arguments(feed, cold)]
            subprocess.run(command, capture_output=True, check=False)  # noqa: S603
            was = time.perf_counter() - started
            started = time.perf_counter()
            with ThreadPoolExecutor(2) as pool:
                runs = [pool.submit(warm.run, arguments(feed, out), 600) for out in (one, two)]
                took = all(run.result() for run in runs)
            now = time.perf_counter() - started
            same = took and notices(cold) == notices(one) == notices(two)
            differ += not same
            verdict = "same" if same else "DIFFERENT"
            sys.stdout.write(f"{feed.name} {verdict} cold {was:.2f} s, warm pair {now:.2f} s\n")
            sys.stdout.flush()
    sys.stdout.write(f"feeds {len(sys.argv) - 1} different {differ}\n")


if __name__ == "__main__":
    main()
