"""Circulation pump start delay and run-on. Pure logic, no Home Assistant imports."""

from __future__ import annotations

from datetime import datetime, timedelta


class PumpLogic:
    def __init__(self, start_delay: timedelta, run_on: timedelta) -> None:
        self._start_delay = start_delay
        self._run_on = run_on
        self._running = False
        self._last_open: datetime | None = None

    def desired(self, open_since: datetime | None, now: datetime) -> bool:
        if open_since is not None:
            self._last_open = now
            if self._running or now - open_since >= self._start_delay:
                self._running = True
                return True
            return False
        if self._running and now < self._last_open + self._run_on:
            return True
        self._running = False
        return False

    def next_check(self, open_since: datetime | None, now: datetime) -> datetime | None:
        if open_since is not None:
            return None if self._running else open_since + self._start_delay
        if self._running:
            return self._last_open + self._run_on
        return None
