"""The two tools Claude may call. Their schemas come from the Pydantic models in protocol.py."""

from __future__ import annotations

from typing import Any

from gtfsrepair.protocol import ChooseCandidate, ExplainChange


def _strict(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop the keywords strict tool use does not take; code checks those limits itself."""
    fields = {
        name: {
            k: v for k, v in field.items() if k not in {"maxLength", "minimum", "maximum", "title"}
        }
        for name, field in schema["properties"].items()
    }
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def choose_tool(count: int) -> dict[str, Any]:
    """Return the choose_candidate tool for a list of `count` candidates."""
    schema = _strict(ChooseCandidate.model_json_schema())
    schema["properties"]["choice"] = {
        "type": "integer",
        "enum": list(range(count)),
        "description": "Index of the chosen candidate.",
    }
    return {
        "name": "choose_candidate",
        "description": (
            "Pick the one candidate the agency most likely means, and quote word for word the "
            "one sentence of the given GTFS rules that it follows. The choice and the quote are "
            "checked before any row is edited. Give a confidence under 0.5 when the facts do not "
            "tell the candidates apart; the agency then decides."
        ),
        "strict": True,
        "input_schema": schema,
    }


def explain_tool() -> dict[str, Any]:
    """Return the explain_change tool."""
    return {
        "name": "explain_change",
        "description": "Give one change group its explanation in one or two plain sentences.",
        "strict": True,
        "input_schema": _strict(ExplainChange.model_json_schema()),
    }
