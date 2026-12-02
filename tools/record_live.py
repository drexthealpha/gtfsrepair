"""Copy one live.yml run into the repo: rows 8, 18 and 21, and the two uncut takes.

usage: record_live.py <downloaded artifact folder> <run id> <date>
A shown number disagrees when the errors before differ from the count in the demo feed's name.
"""

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source, run, day = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
named = {}
for feed in json.loads((ROOT / "web" / "demo_feeds.json").read_text(encoding="utf-8")):
    label, _, rest = feed["name"].partition(", ")
    found = re.match(r"([\d,]+) errors", rest)
    named[label] = found.group(1) if found else None
results = ROOT / "measure" / "results" / day
for name in ("08-ours.txt", "18-ours.txt", "21-ours.txt"):
    text = (source / name).read_text(encoding="utf-8")
    (results / name).write_text(
        f"run https://github.com/drexthealpha/gtfsrepair/actions/runs/{run}\n{text}",
        encoding="utf-8",
    )
for mode, row in (("walk", "18-ours.txt"), ("demo", "21-ours.txt")):
    lines = [
        json.loads(line)
        for line in (source / row).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    tasks, summary = lines[:-1], lines[-1]
    wrong = sum(1 for item in tasks if named.get(item["feed"]) not in (None, item["before"]))
    name = "walkthrough" if mode == "walk" else "demo"
    shutil.copyfile(source / f"{mode}.mp4", ROOT / "video" / f"{name}-live.mp4")
    record = summary | {
        "live": True,
        "mismatches": wrong,
        "numbers": len(tasks) * 2,
        "video": f"video/{name}-live.mp4",
        "run": f"https://github.com/drexthealpha/gtfsrepair/actions/runs/{run}",
        "steps": tasks,
    }
    (ROOT / "video" / f"{name}-{day}-live.json").write_text(
        json.dumps(record, indent=1) + "\n", encoding="utf-8"
    )
    sys.stdout.write(
        f"{name} {record['seconds']} s {record['tasks']} tasks, {wrong} mismatches" + chr(10)
    )
