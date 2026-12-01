"""The chooser used when no Claude key is set: every choice goes to the agency."""

from __future__ import annotations

from typing import Any

from gtfsrepair.errors import ModelNotConfiguredError
from gtfsrepair.orchestrator.checkpoint import Usage
from gtfsrepair.orchestrator.refine import Answer


class NoKeyChooser:
    """Answers nothing, honestly."""

    def choose(self, case: dict[str, Any], job_id: str) -> tuple[Answer, Usage]:
        """List the case for the agency."""
        del case, job_id
        return Answer(None, ModelNotConfiguredError.sentence), Usage()

    def explain(self, groups: list[dict[str, Any]], job_id: str) -> tuple[dict[str, str], Usage]:
        """Explain nothing."""
        del groups, job_id
        return {}, Usage()
