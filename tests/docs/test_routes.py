"""Every endpoint named in the docs exists, and every endpoint is named."""

import re
from pathlib import Path

from fastapi.routing import APIRoute

from gtfsrepair.api.app import make_app
from gtfsrepair.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_the_docs_list_the_route_table(tmp_path: Path) -> None:
    app = make_app(Settings(tmp_path, "", "", "", "o/r", 4, 5, "c", "i"))
    routes = {r.path for r in app.routes if isinstance(r, APIRoute)} - {"/favicon.ico"}
    text = (ROOT / "docs" / "PRODUCTION.md").read_text(encoding="utf-8")
    section = text.split("## 8. Every endpoint")[1].split("\n## ")[0]
    named = set(re.findall(r"`(/[^`?]*)`", section)) - {"/"}
    assert named == routes


def test_every_endpoint_in_every_doc_exists(tmp_path: Path) -> None:
    app = make_app(Settings(tmp_path, "", "", "", "o/r", 4, 5, "c", "i"))
    routes = {r.path for r in app.routes if isinstance(r, APIRoute)}
    for page in [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]:
        text = page.read_text(encoding="utf-8")
        for path in re.findall(r"`(?:GET |POST )?(/(?:health|api|internal)/[^`?*]*)", text):
            assert path in routes or path.endswith("/"), (page.name, path)
