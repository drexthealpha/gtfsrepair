"""Looks up the GTFS rule sentence, section anchor and notice link for every change."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

MAX_SENTENCES = 3
MIN_QUOTE = 20
GENERAL_ANCHOR = "file-requirements"


@cache
def _load(name: str) -> dict[str, Any]:
    here = Path(__file__).resolve()
    for folder in (here.parents[1] / "rules", here.parents[3] / "rules"):
        if (folder / name).exists():
            data: dict[str, Any] = json.loads((folder / name).read_text(encoding="utf-8"))
            return data
    raise FileNotFoundError(name)


def sections() -> dict[str, Any]:
    """Return the reference page sections by anchor."""
    found: dict[str, Any] = _load("reference.json")["sections"]
    return found


def on_reference_page(quote: str) -> bool:
    """Say whether a quote is on the GTFS reference page: its prose or its field tables.

    A quote of 20 or more characters may be any part of the page; a shorter one must be one
    whole sentence of it, such as the description of a field.
    """
    words = " ".join(quote.split())
    if not words:
        return False
    texts = _page_texts()
    if len(words) >= MIN_QUOTE:
        return any(words in text for text in texts)
    return words in _page_sentences()


@cache
def _page_texts() -> tuple[str, ...]:
    """The prose of every section and the description of every field, spaces made single."""
    found = []
    for section in sections().values():
        found.append(" ".join(section["text"].split()))
        found += [" ".join(row["text"].split()) for row in section.get("fields", {}).values()]
    return tuple(text for text in found if text)


@cache
def _page_sentences() -> frozenset[str]:
    """Every sentence of the page texts, ended by a full stop."""
    return frozenset(
        part.strip() for text in _page_texts() for part in re.split(r"(?<=\.)\s+", text)
    )


def notices() -> dict[str, Any]:
    """Return the notice codes of the validator rules page."""
    found: dict[str, Any] = _load("notices.json")["notices"]
    return found


def anchor_of(file: str) -> str:
    """Return the reference anchor of a file: stop_times.txt is #stop_timestxt."""
    return file.replace(".", "")


def primary_key(file: str) -> list[str]:
    """Return the primary key columns of a file; ['*'] means every column."""
    found: list[str] = sections().get(anchor_of(file), {}).get("primary_key", [])
    return found


def fields_of(file: str) -> dict[str, Any]:
    """Return the field table of a file."""
    found: dict[str, Any] = sections().get(anchor_of(file), {}).get("fields", {})
    return found


@dataclass(frozen=True)
class ForeignKey:
    """A field that must name a row of another file."""

    file: str
    field: str
    parents: tuple[tuple[str, str], ...]
    optional: bool


SAME_FILE_SERVICE = (("calendar.txt", "service_id"), ("calendar_dates.txt", "service_id"))
NOT_CHECKED = {
    ("calendar_dates.txt", "service_id"),
    ("stop_times.txt", "location_id"),
}


@cache
def foreign_keys() -> tuple[ForeignKey, ...]:
    """Return every foreign key named on the reference page."""
    found = []
    for anchor, section in sections().items():
        file = anchor.removesuffix("txt") + ".txt"
        for name, row in section["fields"].items():
            if not row["references"] or (file, name) in NOT_CHECKED:
                continue
            parents = tuple((table, column) for table, column in row["references"])
            if name == "service_id":
                parents = SAME_FILE_SERVICE
            found.append(ForeignKey(file, name, parents, row["presence"] != "Required"))
    return tuple(found)


@dataclass(frozen=True)
class Citation:
    """The links and the exact rule sentence one change satisfies."""

    notice_code: str
    notice_url: str
    gtfs_reference_url: str
    rule_quote: str


QUOTES: dict[tuple[str, str], str] = {
    ("stop_times.txt", "shape_dist_traveled"): (
        "Values used for shape_dist_traveled must increase along with stop_sequence; "
        "they must not be used to show reverse travel along a route."
    ),
    ("shapes.txt", "shape_dist_traveled"): (
        "Values must increase along with shape_pt_sequence; "
        "they must not be used to show reverse travel along a route."
    ),
    ("stop_times.txt", "stop_sequence"): (
        "The values must increase along the trip but do not need to be consecutive."
    ),
    ("stop_times.txt", "timepoint"): "0 - Times are considered approximate.",
    ("stop_times.txt", "arrival_time"): (
        "If there are not separate times for arrival and departure at a stop, "
        "arrival_time and departure_time should be the same."
    ),
    ("stop_times.txt", "departure_time"): "Required for timepoint=1.",
    ("trips.txt", "block_id"): (
        "A block consists of a single trip or many sequential trips made using the same vehicle, "
        "defined by shared service days and block_id."
    ),
    ("rider_categories.txt", "is_default_fare_category"): (
        "Category is not considered the default."
    ),
    ("fare_transfer_rules.txt", "transfer_count"): (
        "Required if fare_transfer_rules.from_leg_group_id equals "
        "fare_transfer_rules.to_leg_group_id."
    ),
    ("stops.txt", "stop_lat"): (
        "Required for locations which are stops (location_type=0), stations (location_type=1) "
        "or entrances/exits (location_type=2)."
    ),
    ("stops.txt", "stop_lon"): (
        "Required for locations which are stops (location_type=0), stations (location_type=1) "
        "or entrances/exits (location_type=2)."
    ),
    ("shapes.txt", "shape_pt_sequence"): (
        "Values must increase along the trip but do not need to be consecutive."
    ),
}
LINE_QUOTE = "Each line must end with a CRLF or LF linebreak character."
REFERENCE = "https://gtfs.org/documentation/schedule/reference/"


def type_sentence(file: str, field: str) -> str:
    """Return the field's own row on the page, up to its first sentence end."""
    row = fields_of(file).get(field)
    if row is None:
        return ""
    head = f"{field} {row['type']} {row['presence']}".strip()
    return head if head in sections()[anchor_of(file)]["text"] else str(row["type"])


def cite(code: str, file: str, field: str) -> Citation:
    """Return the citation of one change. Raises KeyError when the rules hold none."""
    url = str(notices()[code]["url"])
    if code == "invalid_line_ending":
        return Citation(code, url, f"{REFERENCE}#{GENERAL_ANCHOR}", LINE_QUOTE)
    anchor = anchor_of(file)
    section = sections()[anchor]
    quote = QUOTES.get((file, field), "")
    if code == "duplicate_key" and field == "*":
        key = ", ".join(section["primary_key"])
        quote = f"Primary key ({key})"
    if field == "*" and not quote:
        required = [n for n, row in section["fields"].items() if row["presence"] == "Required"]
        quote = type_sentence(file, required[0]) if required else ""
    if code in {"foreign_key_violation", "invalid_currency_amount"} or not quote:
        quote = type_sentence(file, field)
    if not quote or quote not in section["text"]:
        missing = f"{code} {file} {field}"
        raise KeyError(missing)
    return Citation(code, url, f"{REFERENCE}#{anchor}", quote)


def lookup_rule(notice_code: str, file: str, field: str) -> list[dict[str, str]]:
    """The retrieval tool: at most 3 rule sentences with anchors for a notice and a field.

    3 is max_num_results of the file search example of the OpenAI Agents SDK.
    """
    section = sections().get(anchor_of(file))
    found = []
    if notice_code in notices():
        entry = notices()[notice_code]
        found.append({"url": entry["url"], "text": entry["summary"]})
    if section is not None:
        url = f"{REFERENCE}#{anchor_of(file)}"
        row = section["fields"].get(field)
        if row is not None:
            found.append({"url": url, "text": row["text"][:600]})
        found.append({"url": url, "text": type_sentence(file, field)})
    return [item for item in found if item["text"]][:MAX_SENTENCES]
