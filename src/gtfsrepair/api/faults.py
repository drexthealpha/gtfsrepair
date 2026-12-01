"""The live fault switch. It works only on the pinned demo feeds."""

from __future__ import annotations

import json
from functools import cache

from gtfsrepair.api.web import web_folder
from gtfsrepair.errors import BadRequestError
from gtfsrepair.protocol import JobRequest


@cache
def demo_hashes() -> frozenset[str]:
    """Return the sha256 of every demo feed."""
    path = web_folder() / "demo_feeds.json"
    return frozenset(item["sha256"] for item in json.loads(path.read_text(encoding="utf-8")))


def check_fault(request: JobRequest) -> None:
    """Refuse a fault on any feed that is not a demo feed."""
    if request.fault and request.sha256 not in demo_hashes():
        detail = "a fault can only be forced on a demo feed"
        raise BadRequestError(detail)
