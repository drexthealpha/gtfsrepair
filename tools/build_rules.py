"""Builds rules/reference.json and rules/notices.json from the two official pages.

python -m tools.build_rules [--reference ref.html] [--notices rules.html]
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gtfsrepair.http.client import get_text

REFERENCE_URL = "https://gtfs.org/documentation/schedule/reference/"
NOTICES_URL = "https://gtfs-validator.mobilitydata.org/rules.html"
HEADING = re.compile(r'<h[234] id="([^"]+)"')
ROW = re.compile(
    r"<tr>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>",
    re.S,
)
FOREIGN = re.compile(r"referencing\s+(.*)")
REF_FIELD = re.compile(r"([a-z_]+)\.([a-z_]+)")
NOTICE = re.compile(r'<div id="([a-z0-9_]+)-rule"(.*?)(?=<div id="[a-z0-9_]+-rule"|\Z)', re.S)


def plain(fragment: str) -> str:
    """Strip tags and entities and collapse white space, the same way every quote is stored."""
    broken = re.sub(r"<br\s*/?>|<hr\s*/?>|</p>|</li>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", broken))).strip()


def field_row(match: re.Match[str]) -> tuple[str, dict[str, Any]]:
    """Turn one field table row into (name, {type, presence, text, references})."""
    name, kind, presence, text = (plain(match.group(i)) for i in range(1, 5))
    found = FOREIGN.search(kind)
    targets = REF_FIELD.findall(found.group(1)) if found else []
    references = [[f"{table}.txt", column] for table, column in targets]
    return name, {"type": kind, "presence": presence, "text": text, "references": references}


def build_reference(page: str) -> dict[str, Any]:
    """Return sections by anchor: plain text, primary key and fields."""
    marks = list(HEADING.finditer(page))
    sections: dict[str, Any] = {}
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(page)
        body = page[mark.start() : end]
        anchor = mark.group(1)
        text = plain(body[body.find(">") + 1 :])
        key = re.search(r"Primary key \(([^)]*)\)", text)
        fields = dict(field_row(row) for row in ROW.finditer(body))
        sections[anchor] = {
            "text": text,
            "primary_key": [part.strip() for part in key.group(1).split(",")] if key else [],
            "fields": {name: row for name, row in fields.items() if re.match(r"[a-z_]+$", name)},
        }
    revised = re.search(r"Revised ([A-Z][a-z]+ \d+, \d{4})", plain(page))
    return {
        "url": REFERENCE_URL,
        "revised": revised.group(1) if revised else "",
        "read_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "page_sha256": hashlib.sha256(page.encode()).hexdigest(),
        "sections": sections,
    }


def build_notices(page: str) -> dict[str, Any]:
    """Return every notice code with its link and its summary sentence."""
    notices: dict[str, Any] = {}
    for match in NOTICE.finditer(page):
        quote = re.search(r"</div>\s*<blockquote>(.*?)</blockquote>", match.group(2), re.S)
        notices[match.group(1)] = {
            "url": f"{NOTICES_URL}#{match.group(1)}-rule",
            "summary": plain(quote.group(1)) if quote else "",
        }
    return {"url": NOTICES_URL, "notices": notices}


def main() -> int:
    """Build both files; local HTML copies can be given instead of the live pages."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--notices", type=Path)
    args = parser.parse_args()
    ref = args.reference.read_text("utf-8") if args.reference else get_text(REFERENCE_URL)
    rules = args.notices.read_text("utf-8") if args.notices else get_text(NOTICES_URL)
    out = Path(__file__).parents[1] / "rules"
    for name, data in (
        ("reference.json", build_reference(ref)),
        ("notices.json", build_notices(rules)),
    ):
        body = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        (out / name).write_text(body, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
