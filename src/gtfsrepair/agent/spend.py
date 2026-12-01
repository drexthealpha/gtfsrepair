"""The spend ledger: a Claude call is refused before it is made when it could pass a cap."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime

from gtfsrepair.errors import SpendCapReachedError
from gtfsrepair.store.db import Database

PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
MONTH_SHARE = 0.9
CHARS_PER_TOKEN = 2.5


def price(model: str, tokens_in: int, tokens_out: int) -> float:
    """Return the dollars of one call."""
    rate_in, rate_out = PER_MTOK[model]
    return (tokens_in * rate_in + tokens_out * rate_out) / 1_000_000


@dataclass(frozen=True)
class Caps:
    """The two caps the app enforces. Unset means 0, which refuses every call."""

    monthly: float
    daily: float

    @classmethod
    def from_env(cls) -> Caps:
        """Read the caps. CLAUDE_CAP_SHARES splits them between parallel runners."""
        shares = float(os.environ.get("CLAUDE_CAP_SHARES") or 1)
        monthly = float(os.environ.get("CLAUDE_MONTHLY_CAP_USD") or 0)
        daily = float(os.environ.get("CLAUDE_DAILY_CAP_USD") or 0)
        return cls(monthly / shares, daily / shares)


class SpendLedger:
    """Adds up what was spent and refuses what would pass a cap."""

    def __init__(self, db: Database, caps: Caps) -> None:
        self.db = db
        self.caps = caps

    def spent(self) -> tuple[float, float]:
        """Return (this month, today) in UTC."""
        now = datetime.now(UTC)
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month = day.replace(day=1)
        return self.db.spent_since(month.timestamp()), self.db.spent_since(day.timestamp())

    def state(self) -> str:
        """Return ok, or which cap is reached."""
        month, day = self.spent()
        if month >= self.caps.monthly * MONTH_SHARE:
            return "degraded: monthly cap"
        return "degraded: daily cap" if day >= self.caps.daily else "ok"

    def allow(self, model: str, request_chars: int, max_tokens: int) -> None:
        """Raise SpendCapReachedError when the worst case of a call passes a cap."""
        worst = price(model, int(request_chars / CHARS_PER_TOKEN), max_tokens)
        month, day = self.spent()
        if month + worst > self.caps.monthly * MONTH_SHARE or day + worst > self.caps.daily:
            detail = f"{month:.4f} this month, {day:.4f} today"
            raise SpendCapReachedError(detail)

    def add(self, job_id: str, model: str, usage: tuple[int, int], request_id: str) -> float:
        """Add one answered call."""
        dollars = price(model, *usage)
        self.db.add_spend(job_id, model, dollars, request_id, ok=True)
        return dollars

    def failed(self, job_id: str, model: str) -> None:
        """Add one failed call, which costs nothing."""
        self.db.add_spend(job_id, model, 0.0, "", ok=False)
