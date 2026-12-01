"""Liveness, readiness of local parts, and the state of each Claude model."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any

from gtfsrepair.agent.spend import PER_MTOK, Caps, SpendLedger
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.store.db import Database
from gtfsrepair.validator.runner import JAR_SHA256, VERSION, jar_path

MIN_FREE = 2_000_000_000
CACHE_S = 300.0


@dataclass
class Health:
    """The checks behind /health/*. Slow ones are cached for five minutes."""

    db: Database
    stopping: bool = False
    cached: dict[str, tuple[float, str]] = field(default_factory=dict)

    def _slow(self, name: str, text: str | None) -> str | None:
        """Read or write the cache of a slow check."""
        if text is None:
            at, known = self.cached.get(name, (0.0, ""))
            return known if known and time.monotonic() - at < CACHE_S else None
        self.cached[name] = (time.monotonic(), text)
        return text

    def _jar(self) -> str:
        known = self._slow("jar", None)
        if known:
            return known
        try:
            jar_path()
        except GtfsRepairError as exc:
            return exc.code
        return self._slow("jar", "ok") or "ok"

    def _java(self) -> str:
        known = self._slow("java", None)
        if known:
            return known
        java = shutil.which("java")
        if java is None:
            return "not installed"
        try:
            done = subprocess.run(  # noqa: S603 - fixed program
                [java, "-version"], capture_output=True, timeout=20, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return "does not run"
        return self._slow("java", "ok") or "ok" if done.returncode == 0 else "does not run"

    def _sqlite(self) -> str:
        try:
            with self.db.write() as db:
                db.execute("SELECT 1")
        except sqlite3.Error as exc:
            return str(exc)
        return "ok"

    def _disk(self) -> str:
        free = shutil.disk_usage(self.db.path.parent).free
        return "ok" if free > MIN_FREE else f"{free // 1_000_000} MB free"

    def readiness(self) -> dict[str, Any]:
        """Check local parts only, so a Claude outage never marks the app down."""
        checks = {
            "sqlite": self._sqlite(),
            "validator_jar": self._jar(),
            "java": self._java(),
            "disk": self._disk(),
        }
        failed = [name for name, state in checks.items() if state != "ok"]
        return {"ready": not failed, "failed": failed, "checks": checks}

    def models(self) -> dict[str, Any]:
        """Report each model from its last real call, and the state of the caps."""
        models: dict[str, Any] = {}
        for model in PER_MTOK:
            last = self.db.last_call(model)
            if last is None:
                models[model] = {"state": "no call yet"}
            else:
                state = "healthy" if last["ok"] else "unhealthy"
                models[model] = {"state": state, "request_id": last["request_id"]}
        key = "set" if os.environ.get("ANTHROPIC_API_KEY") else "not set"
        spend = SpendLedger(self.db, Caps.from_env()).state()
        return {"models": models, "spend": spend, "key": key}

    def validator(self) -> dict[str, str]:
        """Return the pinned validator."""
        return {"version": VERSION, "jar_sha256": JAR_SHA256}
