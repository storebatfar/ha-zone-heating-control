"""Simple on/off control: a hysteresis band with minimum on and off times."""

from __future__ import annotations

from datetime import datetime, timedelta


class OnOffLogic:
    def __init__(
        self, hysteresis: float, min_on: timedelta, min_off: timedelta
    ) -> None:
        self._hysteresis = hysteresis
        self._min_on = min_on
        self._min_off = min_off

    def decide(
        self,
        temp: float | None,
        target: float | None,
        is_open: bool,
        changed_at: datetime | None,
        now: datetime,
    ) -> bool:
        # Zone off and heating season off are safety states: min_on never delays them.
        if target is None:
            return False
        if not self._wants_switch(temp, target, is_open):
            return is_open
        if changed_at is not None and now < changed_at + self._hold(is_open):
            return is_open
        return not is_open

    def next_check(
        self,
        temp: float | None,
        target: float | None,
        is_open: bool,
        changed_at: datetime | None,
        now: datetime,
    ) -> datetime | None:
        if target is None or changed_at is None:
            return None
        if not self._wants_switch(temp, target, is_open):
            return None
        expiry = changed_at + self._hold(is_open)
        return expiry if expiry > now else None

    def _wants_switch(self, temp: float | None, target: float, is_open: bool) -> bool:
        if temp is None:
            return False
        if is_open:
            return temp >= target
        return temp < target - self._hysteresis

    def _hold(self, is_open: bool) -> timedelta:
        return self._min_on if is_open else self._min_off
