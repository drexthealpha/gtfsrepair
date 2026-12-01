"""Finds the folder of the static pages."""

from __future__ import annotations

from pathlib import Path


def web_folder() -> Path:
    """Return the folder of the static pages."""
    here = Path(__file__).resolve()
    for folder in (here.parents[1] / "web", here.parents[3] / "web"):
        if (folder / "index.html").exists():
            return folder
    raise FileNotFoundError("web")
