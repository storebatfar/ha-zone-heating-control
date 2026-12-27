"""Built-in heating intervals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any


@dataclass(frozen=True)
class Interval:
    start: time
    end: time
    temperature: float
    days: frozenset[int]


def parse_intervals(raw: Any) -> tuple[Interval, ...]:
    return ()
