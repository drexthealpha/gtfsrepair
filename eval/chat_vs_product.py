"""Prints the bare chat against the product from the newest committed run of eval.bare_model."""

from __future__ import annotations

import sys

from eval.citations import newest

HEAD = "| feed | errors | chat: left, trips lost, s | product: left, trips lost, s |"


def main() -> int:
    """Print the table."""
    data = newest("bare")
    if data is None:
        sys.stdout.write("no committed run; python -m eval.bare_model makes one\n")
        return 1
    sys.stdout.write(f"{HEAD}\n|---|---:|---|---|\n")
    for row in data["results"]:
        chat, ours = row["bare"], row["product"]
        left = f"{chat.get('errors_left')}, {chat.get('trips_lost')}, {chat.get('seconds')}"
        mine = f"{ours['errors_left']}, {ours['trips_lost']}, {ours['seconds']}"
        sys.stdout.write(f"| {row['feed_id']} | {row['errors_before']:,} | {left} | {mine} |\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
