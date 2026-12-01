"""Picks the chooser: Claude when a key is set, otherwise none."""

from __future__ import annotations

import os

from gtfsrepair.agent.caller import LiveCaller
from gtfsrepair.agent.claude import ClaudeChooser
from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.orchestrator.graph import Chooser
from gtfsrepair.store.db import Database


def make_chooser(db: Database) -> Chooser:
    """Return the chooser for this host. Only checks that a key exists, never its value."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return NoKeyChooser()
    return ClaudeChooser(LiveCaller(), SpendLedger(db, Caps.from_env()))
