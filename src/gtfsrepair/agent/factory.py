"""Picks the chooser: Claude when a key is set, otherwise none."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from gtfsrepair.agent.caller import Caller, CassetteCaller, FaultCaller, NoKeyCaller
from gtfsrepair.agent.claude import SONNET, ClaudeChooser
from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.orchestrator.graph import Chooser
from gtfsrepair.store.db import Database

CALL_FAULTS = frozenset({"429", "529", "timeout"})
FAULT_CALLS = 3


def make_chooser(db: Database, fault: str = "") -> Chooser:
    """Return the chooser for this host. Only checks that a key exists, never its value."""
    folder = os.environ.get("GTFSREPAIR_CASSETTES")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        if folder:
            return _wrap(CassetteCaller(Path(folder)), db, fault)
        if fault not in CALL_FAULTS:
            return NoKeyChooser()
        caller: Caller = NoKeyCaller()
    else:
        caller = FirstUseCaller()
        if folder:
            caller = CassetteCaller(Path(folder), caller)
    return _wrap(caller, db, fault)


class FirstUseCaller:
    """The live caller, built at the first call: a job that asks Claude nothing never loads the SDK.

    Loading the Anthropic SDK is most of a worker's start-up time.
    """

    def __init__(self) -> None:
        self.live: Caller | None = None

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Make one attempt with the SDK."""
        if self.live is None:
            from gtfsrepair.agent.live import LiveCaller  # noqa: PLC0415 - loaded at first use

            self.live = LiveCaller()
        return self.live.send(request)


def _wrap(caller: Caller, db: Database, fault: str) -> ClaudeChooser:
    if fault in CALL_FAULTS:
        caller = FaultCaller(caller, fault, SONNET, FAULT_CALLS)
    return ClaudeChooser(caller, SpendLedger(db, Caps.from_env()))
