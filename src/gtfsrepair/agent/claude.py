"""Claude's two jobs: pick one candidate from a closed list, and explain changes."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from gtfsrepair.agent.caller import Caller, classify_claude
from gtfsrepair.agent.spend import SpendLedger
from gtfsrepair.agent.tools import choose_tool, explain_tool
from gtfsrepair.errors import (
    GtfsRepairError,
    ModelReplyInvalidError,
    UpstreamRateLimitedError,
    UpstreamUnavailableError,
)
from gtfsrepair.http.client import RetryLog, call_with_retries
from gtfsrepair.orchestrator.checkpoint import Usage
from gtfsrepair.orchestrator.refine import Answer
from gtfsrepair.protocol import ChooseCandidate, ExplainChange
from gtfsrepair.repairs.rules import REFERENCE, lookup_rule, on_reference_page

log = logging.getLogger(__name__)
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"
MAX_TOKENS = 2_000
MAX_REASON = 400
LOW = 0.5
NOT_ON_PAGE = "quote"
"""Under this confidence the choice goes to the agency (BEAT-rev7 row 7)."""


@cache
def prompt(name: str) -> str:
    """Return a prompt file."""
    here = Path(__file__).resolve()
    for folder in (here.parents[1] / "prompts", here.parents[3] / "prompts"):
        if (folder / name).exists():
            return (folder / name).read_text(encoding="utf-8")
    raise FileNotFoundError(name)


def choose_request(
    case: dict[str, Any], model: str, *, notice_apart: bool = True
) -> dict[str, Any]:
    """Build the request for one case. Feed text appears only inside the JSON.

    The validator's notice goes apart from the reference sentences the reply may quote; with
    notice_apart False, as the baselines of the eval were recorded, it leads the rules.
    """
    candidates = [
        {"choice": at, "label": item["label"], "evidence": item["evidence"]}
        for at, item in enumerate(case["candidates"])
    ]
    found = lookup_rule(case["notice_code"], case["first"]["file"], case["column"])
    notice = [item for item in found if not item["url"].startswith(REFERENCE)]
    parts = {"notice": notice, "rules": [item for item in found if item not in notice]}
    problem = {
        "notice_code": case["notice_code"],
        **(parts if notice_apart else {"rules": found}),
        "question": case["question"],
        "file": case["first"]["file"],
        "field": case["column"],
        "wrong_value": case["old_value"],
        "rows_with_it": case["rows"],
        "facts": case["context"],
        "candidates": candidates,
    }
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": prompt("choose.md"),
        "output_config": {"effort": "low"},
        "tools": [choose_tool(len(candidates))],
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "messages": [{"role": "user", "content": json.dumps(problem, ensure_ascii=False)}],
    }


def read_choice(reply: dict[str, Any], count: int) -> ChooseCandidate:
    """Check a reply against the schema and the list; anything else is refused."""
    calls = [block for block in reply["content"] if block["type"] == "tool_use"]
    if len(calls) != 1 or calls[0]["name"] != "choose_candidate":
        detail = f"stop_reason {reply['stop_reason']}, {len(calls)} calls"
        raise ModelReplyInvalidError(detail)
    given = dict(calls[0]["input"])
    given["reason"] = str(given.get("reason", ""))[:MAX_REASON]
    try:
        choice = ChooseCandidate.model_validate(given)
    except ValidationError as exc:
        raise ModelReplyInvalidError("schema") from exc
    if choice.choice >= count:
        raise ModelReplyInvalidError("index")
    if not on_reference_page(choice.rule_quote):
        raise ModelReplyInvalidError(NOT_ON_PAGE)
    return choice


class ClaudeChooser:
    """Asks Sonnet; when Sonnet stays unavailable, asks Haiku once and says so."""

    def __init__(
        self, caller: Caller, ledger: SpendLedger, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self.caller = caller
        self.ledger = ledger
        self.sleep = sleep

    def _send(self, request: dict[str, Any], job_id: str, record: RetryLog) -> dict[str, Any]:
        """One request through the one retry layer, inside the caps."""
        model = request["model"]
        size = len(json.dumps(request))

        def attempt() -> dict[str, Any]:
            self.ledger.allow(model, size, request["max_tokens"])
            return self.caller.send(request)

        try:
            reply = call_with_retries(attempt, classify_claude, record, self.sleep)
        except GtfsRepairError:
            self.ledger.failed(job_id, model)
            raise
        record.request_id = reply["request_id"]
        log.info("claude", extra={"model": model, "request_id": reply["request_id"]})
        return reply

    def _usage(self, reply: dict[str, Any], model: str, job_id: str) -> Usage:
        counts = (int(reply["usage"][0]), int(reply["usage"][1]))
        dollars = self.ledger.add(job_id, model, counts, reply["request_id"])
        return Usage(model, sum(counts), dollars, reply["request_id"])

    def choose(self, case: dict[str, Any], job_id: str) -> tuple[Answer, Usage]:
        """Answer one case. Every failure ends as an agency decision, never as a guess."""
        record = RetryLog()
        note = ""
        try:
            try:
                reply = self._send(choose_request(case, SONNET), job_id, record)
                model = SONNET
            except (UpstreamRateLimitedError, UpstreamUnavailableError) as exc:
                note = _fallback_note(exc, record)
                reply = self._send(choose_request(case, HAIKU), job_id, RetryLog())
                model = HAIKU
            usage = self._usage(reply, model, job_id)
            choice = read_choice(reply, len(case["candidates"]))
        except GtfsRepairError as exc:
            return Answer(None, exc.user_message, note=note or exc.user_message), Usage()
        sure = f"{choice.confidence:.2f}"
        if choice.confidence < LOW:
            return Answer(None, choice.reason, sure, model, note), usage
        return Answer(choice.choice, choice.reason, sure, model, note), usage

    def explain(self, groups: list[dict[str, Any]], job_id: str) -> tuple[dict[str, str], Usage]:
        """Return one short text per change group; a failure returns no text."""
        request = {
            "model": HAIKU,
            "max_tokens": 4_000,
            "system": prompt("explain.md"),
            "output_config": {"effort": "low"},
            "tools": [explain_tool()],
            "messages": [{"role": "user", "content": json.dumps(groups, ensure_ascii=False)}],
        }
        try:
            reply = self._send(request, job_id, RetryLog())
        except GtfsRepairError:
            return {}, Usage()
        known = {group["change_id"] for group in groups}
        texts: dict[str, str] = {}
        for block in reply["content"]:
            if block["type"] != "tool_use" or block["name"] != "explain_change":
                continue
            given = dict(block["input"])
            try:
                item = ExplainChange.model_validate(given)
            except ValidationError:
                continue
            if item.change_id in known:
                texts[item.change_id] = item.text
        return texts, self._usage(reply, HAIKU, job_id)


def _fallback_note(exc: GtfsRepairError, record: RetryLog) -> str:
    """Say in words what happened before Haiku was used."""
    waited = sum(record.waits)
    limited = isinstance(exc, UpstreamRateLimitedError)
    what = "Claude was rate limited" if limited else "Claude Sonnet did not answer"
    return f"{what}; waited {waited:.0f} s; then used {HAIKU} for this choice"
