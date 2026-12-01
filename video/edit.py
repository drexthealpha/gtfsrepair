"""Burns captions and speed labels into a take.

The demo stays uncut at 1x. In the walkthrough only the waits are sped up, and the picture says so.

python video/edit.py demo out/
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

WAITS = {
    ("choice run", "before"),
    ("repair", "before"),
    ("before", "after"),
    ("verify", "verified"),
}
LIMIT = {"demo": 60.0, "walkthrough": 88.0}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
STYLE = (
    "FontName=DejaVu Sans,FontSize=15,Bold=1,PrimaryColour=&H00FFFFFF,BackColour=&H10000000,"
    "BorderStyle=4,Outline=0,Shadow=0,MarginV=26,Alignment=2"
)
Segment = tuple[float, float, int]


def segments(steps: list[dict[str, Any]], name: str) -> list[Segment]:
    """Return (start, end, speed) for the whole take."""
    marks = [(float(s["at"]), s["step"]) for s in steps]
    spans: list[tuple[float, float, bool]] = []
    start = 0.0
    for index, (at, kind) in enumerate(marks[1:], 1):
        before = [k for _, k in marks[:index]]
        wait = any(kind == end and first in before[-3:] for first, end in WAITS)
        spans.append((start, at, wait and name != "demo"))
        start = at
    active = sum(b - a for a, b, wait in spans if not wait)
    waiting = sum(b - a for a, b, wait in spans if wait)
    room = max(LIMIT[name] - active, 5.0)
    speed = max(1, math.ceil(waiting / room)) if waiting else 1
    return [(a, b, speed if wait else 1) for a, b, wait in spans if b > a]


def moved(at: float, parts: list[Segment]) -> float:
    """Return a time of the take on the edited timeline."""
    total = 0.0
    for start, end, speed in parts:
        if at >= end:
            total += (end - start) / speed
        elif at > start:
            return total + (at - start) / speed
        else:
            break
    return total


def seconds_of(clock: str) -> float:
    """Read an SRT time."""
    hours, minutes, rest = clock.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest.replace(",", "."))


def clock_of(seconds: float) -> str:
    """Write an SRT time."""
    whole, part = divmod(round(seconds * 1000), 1000)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02},{part:03}"


def retime(path: Path, parts: list[Segment]) -> None:
    """Move every caption to the edited timeline; none is shorter than 1.2 s where there is room."""
    lines = path.read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        if " --> " in line:
            a, b = (moved(seconds_of(text), parts) for text in line.split(" --> "))
            out.append(f"{clock_of(a)} --> {clock_of(max(b, a + 0.2))}")
        else:
            out.append(line)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> int:
    """Edit one take."""
    name, folder = sys.argv[1], Path(sys.argv[2])
    data = json.loads((folder / f"{name}.steps.json").read_text(encoding="utf-8"))
    parts = segments(data["steps"], name)
    retime(folder / f"{name}.srt", parts)
    chains = []
    for index, (start, end, speed) in enumerate(parts):
        label = "1x" if speed == 1 else f"sped up {speed}x"
        chains.append(
            f"[0:v]trim={start}:{end},setpts=(PTS-STARTPTS)/{speed},fps=20,"
            f"drawtext=fontfile={FONT}:text='{label}':x=w-tw-30:y=h-th-30:fontsize=30:"
            f"fontcolor=white:box=1:boxcolor=0x14181fcc:boxborderw=10[v{index}]"
        )
    joined = "".join(f"[v{index}]" for index in range(len(parts)))
    chains.append(f"{joined}concat=n={len(parts)}:v=1:a=0[all]")
    chains.append(f"[all]subtitles={folder / f'{name}.srt'}:force_style='{STYLE}'[out]")
    command = ["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.5", "-i"]
    command += [str(folder / f"{name}.raw.mp4"), "-filter_complex", ";".join(chains)]
    command += ["-map", "[out]", "-c:v", "libx264", "-crf", "21", "-preset", "slow"]
    command += ["-pix_fmt", "yuv420p", "-movflags", "+faststart", str(folder / f"{name}.mp4")]
    subprocess.run(command, check=True)  # noqa: S603 - fixed program, our own files
    total = round(sum((end - start) / speed for start, end, speed in parts), 1)
    for path in folder.glob(f"{name}-*.json"):
        body = json.loads(path.read_text(encoding="utf-8"))
        body["seconds"] = total
        body["fastest"] = max(speed for _, _, speed in parts)
        path.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
