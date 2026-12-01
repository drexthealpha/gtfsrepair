"""Picks the chooser: Claude when a key is set, otherwise none."""

from __future__ import annotations

from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.orchestrator.graph import Chooser
from gtfsrepair.store.db import Database


def make_chooser(db: Database) -> Chooser:
    """Return the chooser for this host."""
    del db
    return NoKeyChooser()
