"""Reads the Mobility Database catalog and each feed page's list of dated datasets."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from gtfsrepair.http.client import get_text

CATALOG_URL = "https://files.mobilitydatabase.org/feeds_v2.csv"
FEED_PAGE = "https://mobilitydatabase.org/feeds/gtfs/"
NO_AUTH = {"", "0"}
DATASET_START = re.compile(r'\{"id":"[a-z]+-[^"]+-\d{12}"')


@dataclass(frozen=True)
class Feed:
    """One active, no-sign-in GTFS feed in the catalog."""

    feed_id: str
    provider: str
    country: str
    subdivision: str
    mirrored: bool


@dataclass(frozen=True)
class Dataset:
    """One dated dataset of a feed, pinned by URL and sha256."""

    dataset_id: str
    url: str
    sha256: str
    errors: int
    report_url: str


def read_catalog(path: Path) -> list[Feed]:
    """Return every active GTFS feed that needs no authentication."""
    feeds = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["data_type"] != "gtfs" or row["status"] != "active":
                continue
            if row["urls.authentication_type"] not in NO_AUTH:
                continue
            feeds.append(
                Feed(
                    row["id"],
                    row["provider"],
                    row["location.country_code"],
                    row["location.subdivision_name"],
                    bool(row["urls.latest"]),
                )
            )
    return sorted(feeds, key=lambda feed: feed.feed_id)


def parse_datasets(feed_id: str, page: str) -> list[Dataset]:
    """Return the dated datasets embedded in a feed page, newest first."""
    text = page.replace('\\"', '"')
    decoder = json.JSONDecoder()
    found: dict[str, Dataset] = {}
    for match in DATASET_START.finditer(text):
        try:
            raw: dict[str, Any] = decoder.raw_decode(text, match.start())[0]
        except json.JSONDecodeError:
            continue
        name, url, digest = raw.get("id", ""), raw.get("hosted_url"), raw.get("hash")
        if not name.startswith(f"{feed_id}-") or not url or not digest:
            continue
        report = raw.get("validation_report") or {}
        entry = Dataset(
            name, url, digest, int(report.get("total_error") or 0), report.get("url_json") or ""
        )
        if name not in found or entry.report_url:
            found[name] = entry
    return sorted(found.values(), key=lambda item: item.dataset_id[-12:], reverse=True)


def datasets_of(feed_id: str) -> list[Dataset]:
    """Fetch a feed page and return its dated datasets, newest first."""
    return parse_datasets(feed_id, get_text(FEED_PAGE + feed_id))


def dataset_dict(item: Dataset) -> dict[str, Any]:
    """Return a dataset as plain data for JSON."""
    return asdict(item)
