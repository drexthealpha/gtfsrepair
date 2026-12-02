"""Scores the choice step. Offline it replays cassettes; --live calls Claude with your key.

python -m eval.run                 replay recorded replies, print the table
python -m eval.run --live --runs 3 live, 3 times, prints the spread
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.choices import ROOT, VARIANTS, Asker, Given, load, score
from gtfsrepair.agent.caller import Caller, CassetteCaller, CassetteMissingError
from gtfsrepair.agent.live import LiveCaller
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.store.db import Database

SETS = ("real", "mutated", "mutated_heldout")
COLUMNS = (
    "accuracy",
    "accuracy_when_answered",
    "agency_rate",
    "silent_wrong",
    "removed_left_to_agency",
    "invalid_rate",
    "claude_calls",
    "dollars",
)


def run_once(
    caller: Caller, ledger: SpendLedger | None, variants: dict[str, Any]
) -> dict[str, Any]:
    """Score the variants on every set."""
    table: dict[str, Any] = {}
    for name in SETS:
        items = load(name)
        if not items:
            continue
        table[name] = {}
        for variant, answer in variants.items():
            ask = Asker(caller, ledger)
            answers: list[Given] = [answer(item["case"], ask) for item in items]
            table[name][variant] = score(items, answers)
    return table


def render(table: dict[str, Any]) -> str:
    """Return the table as text."""
    lines = []
    for name, variants in table.items():
        first = next(iter(variants.values()))
        lines.append(
            f"\n{name}: {first['cases']} cases, {first['value_labels']} with the agency's value, "
            f"{first['removed_labels']} the agency removed\n"
        )
        lines.append("| variant | " + " | ".join(COLUMNS) + " |")
        lines.append("|---|" + "---:|" * len(COLUMNS))
        for variant, row in variants.items():
            lines.append(f"| {variant} | " + " | ".join(str(row[c]) for c in COLUMNS) + " |")
        if "single_prompt" not in variants:
            continue
        gain = {
            base: round(
                (variants["product"]["accuracy"] or 0) - (variants[base]["accuracy"] or 0), 4
            )
            for base in ("tools_only", "single_prompt", "facts_prompt", "free_write")
        }
        lines.append(f"\ngain in accuracy over: {json.dumps(gain)}")
    return "\n".join(lines) + "\n"


def spread(tables: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the lowest and highest product accuracy over live runs."""
    return {
        name: {
            "low": min(t[name]["product"]["accuracy"] for t in tables),
            "high": max(t[name]["product"]["accuracy"] for t in tables),
            "silent_wrong": [t[name]["product"]["silent_wrong"] for t in tables],
        }
        for name in tables[0]
    }


def main() -> int:
    """Run the eval."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="call Claude instead of replaying")
    parser.add_argument("--record", action="store_true", help="call Claude for missing cassettes")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only-product", action="store_true", help="skip the baselines")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    ledger = None
    if args.live or args.record:
        ledger = SpendLedger(Database(Path(tempfile.mkdtemp()) / "eval.db"), Caps.from_env())
    cassettes = CassetteCaller(ROOT / "cassettes", LiveCaller() if args.record else None)
    caller: Caller = LiveCaller() if args.live else cassettes
    try:
        chosen = {"product": VARIANTS["product"]} if args.only_product else VARIANTS
        tables = [run_once(caller, ledger, chosen) for _ in range(args.runs if args.live else 1)]
    except CassetteMissingError as exc:
        sys.stdout.write(f"{exc.user_message} ({exc.detail})\n")
        return 1
    except GtfsRepairError as exc:
        sys.stdout.write(f"{exc.user_message} {exc.detail}\n")
        return 1
    sys.stdout.write(render(tables[0]))
    body: dict[str, Any] = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "mode": "live" if args.live else "cassettes",
        "tables": tables,
    }
    if args.live:
        body["spread"] = spread(tables)
        sys.stdout.write(json.dumps(body["spread"]) + "\n")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
