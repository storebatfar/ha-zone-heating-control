"""Effective target per zone. Pure logic, no Home Assistant imports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .const import FROST_HYSTERESIS


class Mode(StrEnum):
    OFF = "off"
    FROST = "frost"
    VACATION = "vacation"
    HOLD = "hold"
    INTERVAL = "interval"
    PREHEAT = "preheat"
    NORMAL = "normal"


@dataclass(frozen=True)
class TargetInputs:
    now: datetime
    season_on: bool
    zone_on: bool
    zone_target: float
    current_temp: float | None
    frost_temp: float | None
    frost_latched: bool
    vacation_on: bool
    vacation_target: float
    vacation_return: datetime | None
    interval_temp: float | None
    hold_temp: float | None
    upcoming: tuple[datetime, float] | None
    preheat: timedelta


@dataclass(frozen=True)
class TargetResult:
    target: float | None
    mode: Mode
    frost_latched: bool


def _inactive_zone(i: TargetInputs) -> TargetResult:
    if i.frost_temp is None:
        return TargetResult(None, Mode.OFF, False)
    latched = i.frost_latched
    if i.current_temp is not None:
        if i.current_temp < i.frost_temp:
            latched = True
        elif i.current_temp >= i.frost_temp + FROST_HYSTERESIS:
            latched = False
    if latched:
        return TargetResult(i.frost_temp + FROST_HYSTERESIS, Mode.FROST, True)
    return TargetResult(None, Mode.OFF, False)


def _scheduled_target(i: TargetInputs) -> TargetResult:
    if i.hold_temp is not None:
        return TargetResult(i.hold_temp, Mode.HOLD, False)
    if i.interval_temp is not None:
        current, mode = i.interval_temp, Mode.INTERVAL
    else:
        current, mode = i.zone_target, Mode.NORMAL
    if i.upcoming is not None:
        at, temp = i.upcoming
        if temp > current and at - i.now <= i.preheat:
            return TargetResult(temp, Mode.PREHEAT, False)
    return TargetResult(current, mode, False)


def effective_target(i: TargetInputs) -> TargetResult:
    if not (i.season_on and i.zone_on):
        return _inactive_zone(i)

    if i.vacation_on:
        returning = (
            i.vacation_return is not None and i.now >= i.vacation_return - i.preheat
        )
        if not returning:
            floor = i.frost_temp if i.frost_temp is not None else float("-inf")
            return TargetResult(max(i.vacation_target, floor), Mode.VACATION, False)
        result = _scheduled_target(i)
        if result.mode is Mode.NORMAL:
            return TargetResult(result.target, Mode.PREHEAT, False)
        return result

    return _scheduled_target(i)
