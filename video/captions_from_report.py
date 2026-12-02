"""Writes the captions of a take from its own step file, so no number is typed by hand.

python video/captions_from_report.py demo out/demo.steps.json out/
Writes <name>.srt and <name>-<date>.json (seconds, tasks, numbers on screen, mismatches).
"""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PURPOSE = (
    "Paste a transit feed URL; get it back passing the official validator, "
    "every trip kept, every change cited."
)
Step = dict[str, Any]
ROOT = Path(__file__).resolve().parents[1]
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
COMMITTED = (
    "web/recorded",
    "web/demo_feeds.json",
    "eval/results",
    "eval/choices",
    "bench/results",
)


def errors(count: str) -> str:
    """Return the count with the right noun."""
    return f"{count} error" if count == "1" else f"{count} errors"


def captions(steps: list[Step]) -> list[tuple[float, str]]:
    """Return (start, text). Every number is read from the steps."""
    out = [(0.0, PURPOSE)]
    for step in steps:
        at, kind = float(step["at"]), step["step"]
        if kind == "paste":
            out.append((at, "1. Paste the address of a real feed"))
        elif kind == "repair":
            out.append((at, "2. Repair. Python and the official validator run in this tab"))
        elif kind == "before":
            out.append((at, f"Official validator v9.0.0: {errors(step['errors'])}"))
        elif kind == "after":
            out.append((at, f"{errors(step['errors'])}. {step['trips']}"))
        elif kind == "download":
            out.append((at, "3. Download the repaired feed"))
        elif kind == "verify":
            out.append((at, "Verify: replay every change, run the official validator again"))
        elif kind == "verified":
            out.append((at, "PASS. " + step["output"].splitlines()[-2]))
        elif kind == "choice run":
            out.append((at, step["start"]))
        elif kind == "choice":
            out.append((at, step["caption"]))
        elif kind == "national numbers":
            text = (
                f"Netherlands: {step['before']} errors to {step['after']}. "
                f"{step['trips']}. {step['agency']}"
            )
            out.append((at, text))
    return out


def clock(seconds: float) -> str:
    """Return an SRT time."""
    whole, part = divmod(round(seconds * 1000), 1000)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02},{part:03}"


def committed() -> set[str]:
    """Return every number in the committed run results, without commas."""
    held: set[str] = set()
    for name in COMMITTED:
        path = ROOT / name
        for file in [path] if path.is_file() else path.rglob("*.json*"):
            held |= set(re.findall(r"\d+(?:\.\d+)?", file.read_text(encoding="utf-8")))
    return held


def mismatches(lines: list[tuple[float, str]], held: set[str]) -> tuple[int, int]:
    """Count numbers on screen and those no committed run holds.

    The captions are read from the screen of the take; the check is against
    the committed results, not against the take itself.
    """
    numbers = [n.strip(",").replace(",", "") for _, t in lines for n in NUMBER.findall(t)]
    known = held | {"1", "2", "3", "9", "0"}
    return len(numbers), sum(n not in known for n in numbers)


def main() -> int:
    """Write the two files."""
    name, steps_path, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    data = json.loads(steps_path.read_text(encoding="utf-8"))
    steps = data["steps"]
    lines = captions(steps)
    end = float(steps[-1]["at"])
    blocks = []
    for index, (start, text) in enumerate(lines):
        stop = lines[index + 1][0] if index + 1 < len(lines) else end
        blocks.append(f"{index + 1}\n{clock(start)} --> {clock(stop)}\n{text}\n")
    (out / f"{name}.srt").write_text("\n".join(blocks), encoding="utf-8")
    numbers, wrong = mismatches(lines, committed())
    tasks = sum(step["step"] in {"paste", "choice run", "national"} for step in steps)
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    body = {
        "site": data["site"],
        "seconds": end,
        "tasks": tasks,
        "numbers": numbers,
        "mismatches": wrong,
        "steps": steps,
    }
    (out / f"{name}-{today}.json").write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
