"""Per-user limits, the numbers of OpenRouter's free tier: 20 requests a minute, 50 a day.

Every POST of a user counts. Every API reply carries X-RateLimit-Limit, -Remaining and -Reset of
the window closest to full; a refusal is 429 with those headers and retry-after, and GET /api/limits
shows what is used, the limit and what remains. Counts live in memory.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from gtfsrepair.errors import TooManyJobsError

WINDOWS = {"minute": (60.0, 20), "day": (86_400.0, 50)}


@dataclass
class RateLimit:
    """Sliding windows of request times per user."""

    clock: Callable[[], float] = time.time
    seen: dict[str, deque[float]] = field(default_factory=dict)

    def _times(self, owner: str, now: float) -> deque[float]:
        times = self.seen.setdefault(owner, deque())
        longest = max(length for length, _ in WINDOWS.values())
        while times and now - times[0] >= longest:
            times.popleft()
        return times

    def state(self, owner: str) -> dict[str, Any]:
        """Return used, limit, remaining and reset (epoch ms) for each window."""
        now = self.clock()
        times = self._times(owner, now)
        out: dict[str, Any] = {}
        for name, (length, limit) in WINDOWS.items():
            inside = [at for at in times if now - at < length]
            reset = (inside[0] + length) if inside else now
            out[name] = {
                "used": len(inside),
                "limit": limit,
                "remaining": max(limit - len(inside), 0),
                "reset": int(reset * 1000),
            }
        return out

    def headers(self, owner: str) -> dict[str, str]:
        """Return the X-RateLimit headers of the window with the least left."""
        return _headers(self.state(owner).values())

    def take(self, owner: str) -> dict[str, str]:
        """Count one request, or refuse it with the headers of the window that is full.

        Returns the X-RateLimit headers as they stand once this request is counted.
        """
        state = self.state(owner)
        for name, window in state.items():
            if window["remaining"] == 0:
                wait = max(1, math.ceil(window["reset"] / 1000 - self.clock()))
                raise TooManyJobsError(
                    name,
                    headers={
                        "X-RateLimit-Limit": str(window["limit"]),
                        "X-RateLimit-Remaining": "0",
                        "X-RateLimit-Reset": str(window["reset"]),
                        "retry-after": str(wait),
                    },
                )
        now = self.clock()
        self._times(owner, now).append(now)
        after = {
            name: {
                "limit": window["limit"],
                "remaining": max(window["remaining"] - 1, 0),
                "reset": window["reset"]
                if window["used"]
                else int((now + WINDOWS[name][0]) * 1000),
            }
            for name, window in state.items()
        }
        return _headers(after.values())


def _headers(windows: Iterable[dict[str, Any]]) -> dict[str, str]:
    """The X-RateLimit headers of the window with the least left."""
    window = min(windows, key=lambda item: (item["remaining"], -item["limit"]))
    return {
        "X-RateLimit-Limit": str(window["limit"]),
        "X-RateLimit-Remaining": str(window["remaining"]),
        "X-RateLimit-Reset": str(window["reset"]),
    }
