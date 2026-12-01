"""Prints, in this order: citation-correct, choice accuracy, notice-resolved and schema-valid rate.

A citation is correct when the quoted sentence is on the GTFS reference page, in the section the
link names, and that section belongs to the edited file. Reads committed results only.

python -m eval.citations [--live] also fetches the reference page today and checks the quotes on it
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from gtfsrepair.http.client import get_text
from tools.build_rules import REFERENCE_URL, build_reference

RESULTS = Path(__file__).resolve().parent / "results"


def newest(prefix: str) -> dict[str, Any] | None:
    """Return the newest committed result with a prefix."""
    paths = sorted(RESULTS.glob(f"{prefix}-*.json"))
    if not paths:
        return None
    data: dict[str, Any] = json.loads(paths[-1].read_text(encoding="utf-8"))
    return data


def rules_on_page(summary: dict[str, Any]) -> tuple[int, int]:
    """Return (rules found on today's page, rules)."""
    page = build_reference(get_text(REFERENCE_URL))["sections"]
    rules = summary["rules"]
    found = sum(
        rule["rule_quote"]
        in page.get(rule["gtfs_reference_url"].partition("#")[2], {"text": ""})["text"]
        for rule in rules
    )
    return found, len(rules)


def main() -> int:
    """Print the four rates."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    summary, choices = newest("repair"), newest("choices")
    write = sys.stdout.write
    if summary is None:
        write("no committed repair results\n")
        return 1
    cited, total = summary["changes_cited"], summary["changes"]
    write(f"citation-correct rate: {cited:,} of {total:,} changes\n")
    if args.live:
        found, rules = rules_on_page(summary)
        write(f"  quotes found on {REFERENCE_URL} today: {found} of {rules} rules\n")
    if choices:
        for name, variants in choices["tables"][0].items():
            row = variants["product"]
            write(f"choice accuracy, {name}: {row['right']} of {row['value_labels']}\n")
    before, left = summary["in_scope_notices_before"], summary["in_scope_notices_after"]
    write(f"notice-resolved rate: {before - left:,} of {before:,} in-scope notices\n")
    if choices:
        for name, variants in choices["tables"][0].items():
            write(f"schema-valid replies, {name}: {variants['product']['schema_valid_rate']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
