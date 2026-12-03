"""Scores the choice step on labelled cases: the product, three baselines, two answer sets.

  product       closed candidate list, facts, rules, confidence (src/gtfsrepair/agent)
  tools_only    no model: every choice goes to the agency
  single_prompt one short prompt, the question and the option labels, the same strict tool
  facts_prompt  one short prompt, everything the product gives except its decision rules
  free_write    the product's prompt and facts, but Claude writes the value itself

A `value` label is right when the answer equals what the agency's next dataset holds. A `removed`
label is right when nothing is edited. `unknown` cases only count for validity.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gtfsrepair.agent.caller import Caller, CassetteCaller, classify_claude, request_key
from gtfsrepair.agent.claude import LOW, SONNET, choose_request, read_choice
from gtfsrepair.agent.spend import SpendLedger, price
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import call_with_retries
from gtfsrepair.repairs.geometry import meters

ROOT = Path(__file__).resolve().parent
AGENCY = -1
FREE = -2
NEAR_M = 150.0
Case = dict[str, Any]


@dataclass
class Given:
    """One answer: a candidate index, AGENCY, or FREE with the written value."""

    index: int
    value: str = ""
    dollars: float = 0.0
    calls: int = 0
    schema_valid: bool = True


@dataclass
class Asker:
    """Sends requests through the retry layer, inside the caps when a ledger is given."""

    caller: Caller
    ledger: SpendLedger | None = None
    job: str = "eval"
    dollars: float = field(default=0.0)

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Send one request and count its cost."""

        recorded = (
            isinstance(self.caller, CassetteCaller)
            and (self.caller.folder / f"{request_key(request)}.json").exists()
        )

        def attempt() -> dict[str, Any]:
            if self.ledger is not None and not recorded:
                self.ledger.allow(request["model"], len(json.dumps(request)), request["max_tokens"])
            return self.caller.send(request)

        reply = call_with_retries(attempt, classify_claude)
        cost = price(request["model"], *reply["usage"])
        self.dollars += cost
        if self.ledger is not None and not recorded:
            self.ledger.add(self.job, request["model"], tuple(reply["usage"]), reply["request_id"])
        return reply


def product(case: Case, ask: Asker, model: str = SONNET) -> Given:
    """Answer the way the product does."""
    request = choose_request(case, model)
    reply = ask.send(request)
    cost = price(model, *reply["usage"])
    try:
        choice = read_choice(reply, len(case["candidates"]))
    except GtfsRepairError:
        return Given(AGENCY, dollars=cost, calls=1, schema_valid=False)
    index = AGENCY if choice.confidence < LOW else choice.choice
    return Given(index, dollars=cost, calls=1)


def tools_only(case: Case, ask: Asker) -> Given:
    """Answer nothing: more than one candidate goes to the agency."""
    del case, ask
    return Given(AGENCY)


def single_prompt(case: Case, ask: Asker) -> Given:
    """One short prompt, the question and the labels."""
    labels = "\n".join(f"{at}: {item['label']}" for at, item in enumerate(case["candidates"]))
    return _plain_prompt(case, ask, f"{case['question']}\n{labels}")


def facts_prompt(case: Case, ask: Asker) -> Given:
    """One short prompt and everything the product's request holds."""
    request = choose_request(case, SONNET, notice_apart=False)
    return _plain_prompt(case, ask, request["messages"][0]["content"])


def _plain_prompt(case: Case, ask: Asker, content: str) -> Given:
    """The product's tool and model under one short prompt."""
    request = choose_request(case, SONNET)
    request["system"] = (ROOT / "prompts" / "single.md").read_text(encoding="utf-8")
    request["messages"] = [{"role": "user", "content": content}]
    reply = ask.send(request)
    cost = price(SONNET, *reply["usage"])
    try:
        choice = read_choice(reply, len(case["candidates"]))
    except GtfsRepairError:
        return Given(AGENCY, dollars=cost, calls=1, schema_valid=False)
    index = AGENCY if choice.confidence < LOW else choice.choice
    return Given(index, dollars=cost, calls=1)


def free_write(case: Case, ask: Asker) -> Given:
    """The same facts and rules, no candidate list."""
    request = choose_request(case, SONNET, notice_apart=False)
    problem = json.loads(request["messages"][0]["content"])
    problem.pop("candidates")
    request["messages"] = [{"role": "user", "content": json.dumps(problem, ensure_ascii=False)}]
    request["system"] = (ROOT / "prompts" / "free_write.md").read_text(encoding="utf-8")
    request["tools"] = [
        {
            "name": "write_value",
            "description": "Write the right value for the field.",
            "strict": True,
            "input_schema": {
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["value", "confidence"],
                "additionalProperties": False,
            },
        }
    ]
    reply = ask.send(request)
    cost = price(SONNET, *reply["usage"])
    calls = [b for b in reply["content"] if b["type"] == "tool_use"]
    if not calls:
        return Given(AGENCY, dollars=cost, calls=1, schema_valid=False)
    value, sure = str(calls[0]["input"]["value"]), calls[0]["input"]["confidence"]
    if sure == "low":
        return Given(AGENCY, dollars=cost, calls=1)
    return Given(match(case, value), value, cost, 1)


def match(case: Case, value: str) -> int:
    """Return the candidate a written value equals, else FREE."""
    wanted = re.sub(r"[\s,]+", " ", value).strip().casefold()
    for index, item in enumerate(case["candidates"]):
        for text in (item["value"], item["label"]):
            if re.sub(r"[\s,]+", " ", text).strip().casefold() == wanted:
                return index
    named = [at for at, item in enumerate(case["candidates"]) if f"={wanted} (in " in _flat(item)]
    if len(named) == 1:
        return named[0]
    place = re.fullmatch(r"(-?\d+\.\d+) (-?\d+\.\d+)", wanted)
    if place and case["notice_code"] == "point_near_origin":
        here = float(place[1]), float(place[2])
        gaps = [_gap(here, item["value"]) for item in case["candidates"]]
        best = min(range(len(gaps)), key=gaps.__getitem__)
        return best if gaps[best] <= NEAR_M else FREE
    return FREE


def _flat(item: dict[str, str]) -> str:
    return re.sub(r"[\s,]+", " ", item["evidence"]).casefold()


def _gap(here: tuple[float, float], value: str) -> float:
    lat, lon = value.split(" ")
    return meters(here, (float(lat), float(lon)))


VARIANTS: dict[str, Callable[[Case, Asker], Given]] = {
    "product": product,
    "tools_only": tools_only,
    "single_prompt": single_prompt,
    "facts_prompt": facts_prompt,
    "free_write": free_write,
}


def load(name: str) -> list[dict[str, Any]]:
    """Return the cases of a set: real or mutated."""
    path = ROOT / "choices" / name / "cases.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def outcome(item: dict[str, Any], given: Given) -> str:
    """Return right, agency, wrong, kept (a removal left to the agency) or unscored."""
    kind = item["label"]["kind"]
    if kind == "unknown":
        return "unscored"
    if kind == "removed":
        return "kept" if given.index == AGENCY else "edited_removed"
    if given.index == AGENCY:
        return "agency"
    return "right" if given.index == item["label"]["index"] else "wrong"


def rate(part: int, whole: int) -> float | None:
    """Return a share with 4 decimals, or None for an empty set."""
    return round(part / whole, 4) if whole else None


def score(items: list[dict[str, Any]], answers: list[Given]) -> dict[str, Any]:
    """Score one variant on one set."""
    ends = [outcome(item, given) for item, given in zip(items, answers, strict=True)]
    values = sum(item["label"]["kind"] == "value" for item in items)
    removed = sum(item["label"]["kind"] == "removed" for item in items)
    answered = ends.count("right") + ends.count("wrong")
    asked = [g for g in answers if g.calls]
    free = sum(g.index == FREE for g in answers)
    return {
        "cases": len(items),
        "value_labels": values,
        "right": ends.count("right"),
        "accuracy": rate(ends.count("right"), values),
        "accuracy_when_answered": rate(ends.count("right"), answered),
        "agency_decisions": ends.count("agency"),
        "agency_rate": rate(ends.count("agency"), values),
        "silent_wrong": ends.count("wrong"),
        "removed_labels": removed,
        "removed_left_to_agency": ends.count("kept"),
        "invalid_values": free,
        "invalid_rate": rate(free, len(items)),
        "schema_valid_rate": rate(sum(g.schema_valid for g in asked), len(asked)),
        "claude_calls": sum(g.calls for g in answers),
        "dollars": round(sum(g.dollars for g in answers), 4),
    }
