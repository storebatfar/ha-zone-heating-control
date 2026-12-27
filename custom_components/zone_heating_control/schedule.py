"""Built-in heating intervals."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from itertools import combinations
from typing import Any

from homeassistant.util import dt as dt_util

_REFERENCE_MONDAY = datetime(2024, 1, 1, tzinfo=UTC)
_RESOLUTION = timedelta(microseconds=1)


@dataclass(frozen=True)
class Interval:
    start: time
    end: time
    temperature: float
    days: frozenset[int]


@dataclass(frozen=True)
class Occurrence:
    index: int
    start: datetime
    end: datetime
    temperature: float


def _parse_time(value: Any) -> time | None:
    if isinstance(value, time):
        return value
    if isinstance(value, str):
        return dt_util.parse_time(value)
    return None


def _parse_one(item: Any) -> Interval | None:
    if not isinstance(item, Mapping) or item.get("enabled", True) is False:
        return None
    start = _parse_time(item.get("start"))
    end = _parse_time(item.get("end"))
    if start is None or end is None:
        return None
    try:
        temperature = float(item["temperature"])
        days = frozenset(int(day) for day in item.get("days") or ())
    except (KeyError, TypeError, ValueError):
        return None
    if not days <= set(range(7)):
        return None
    return Interval(start, end, temperature, days)


def parse_intervals(raw: Sequence[Mapping] | None) -> tuple[Interval, ...]:
    return tuple(
        interval for interval in map(_parse_one, raw or ()) if interval is not None
    )


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _localize(day: date, wall: time, tz: tzinfo) -> datetime:
    naive = datetime.combine(day, wall)
    first = naive.replace(tzinfo=tz, fold=0)
    if _utc(first).astimezone(tz).replace(tzinfo=None) == naive:
        return _utc(first).astimezone(tz)
    # Spring-forward gap: start at the transition instant, the first moment the
    # wall clock passes this time.
    before = _utc(naive.replace(tzinfo=tz, fold=1))
    after = _utc(first)
    if before > after:
        before, after = after, before
    old_offset = before.astimezone(tz).utcoffset()
    while after - before > _RESOLUTION:
        middle = before + (after - before) / 2
        if middle.astimezone(tz).utcoffset() == old_offset:
            before = middle
        else:
            after = middle
    return after.astimezone(tz)


def occurrences(
    intervals: Sequence[Interval],
    around: datetime,
    days_back: int = 1,
    days_ahead: int = 8,
) -> list[Occurrence]:
    tz = around.tzinfo
    if tz is None:
        raise ValueError("around must be timezone-aware")
    found = []
    for offset in range(-days_back, days_ahead + 1):
        day = around.date() + timedelta(days=offset)
        for index, interval in enumerate(intervals, start=1):
            if day.weekday() not in interval.days:
                continue
            end_day = day + timedelta(days=1) if interval.end <= interval.start else day
            start = _localize(day, interval.start, tz)
            end = _localize(end_day, interval.end, tz)
            if _utc(end) > _utc(start):
                found.append(Occurrence(index, start, end, interval.temperature))
    return sorted(found, key=lambda occ: (_utc(occ.start), occ.index))


def _active_in(found: list[Occurrence], when: datetime) -> Occurrence | None:
    moment = _utc(when)
    for occ in found:
        if _utc(occ.start) <= moment < _utc(occ.end):
            return occ
    return None


def active(intervals: Sequence[Interval], now: datetime) -> Occurrence | None:
    return _active_in(occurrences(intervals, now, 1, 1), now)


def next_change(
    intervals: Sequence[Interval], now: datetime, normal: float
) -> tuple[datetime, float, Occurrence | None] | None:
    found = occurrences(intervals, now)
    current = _active_in(found, now)
    temperature = current.temperature if current else normal
    moment = _utc(now)
    boundaries = sorted(
        {edge for occ in found for edge in (occ.start, occ.end) if _utc(edge) > moment},
        key=_utc,
    )
    for boundary in boundaries:
        after = _active_in(found, boundary)
        new_temperature = after.temperature if after else normal
        if new_temperature != temperature:
            starting = after if after and _utc(after.start) == _utc(boundary) else None
            return boundary, new_temperature, starting
    return None


def overlap_day(first: Interval, second: Interval) -> int | None:
    week = occurrences((first, second), _REFERENCE_MONDAY, 1, 7)
    days = [
        max(a.start, b.start).weekday()
        for a, b in combinations(week, 2)
        if a.index != b.index and a.start < b.end and b.start < a.end
    ]
    return days[0] if days else None


def validate_intervals(
    intervals: Sequence[Interval], min_temp: float, max_temp: float
) -> list[tuple[int, str]]:
    errors: list[tuple[int, str]] = []
    checkable = []
    for number, interval in enumerate(intervals, start=1):
        valid = True
        if interval.start == interval.end:
            errors.append((number, "same_start_end"))
            valid = False
        if not interval.days:
            errors.append((number, "no_days"))
            valid = False
        if not min_temp <= interval.temperature <= max_temp:
            errors.append((number, "temp_out_of_range"))
        if valid:
            checkable.append((number, interval))
    overlapping = sorted(
        {
            later
            for (_, earlier), (later, other) in combinations(checkable, 2)
            if overlap_day(earlier, other) is not None
        }
    )
    errors.extend((number, "overlap") for number in overlapping)
    return errors
