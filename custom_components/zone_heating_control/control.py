"""PI share calculation and pulse rounding. Pure logic, no Home Assistant imports."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Gains:
    kp: float
    ki: float


def compute_share(
    error: float, integral: float, gains: Gains, dt_hours: float
) -> tuple[float, float]:
    """Return (share_percent, new_integral). Error is target minus measured, in degrees C."""
    p = gains.kp * error
    candidate = integral + gains.ki * error * dt_hours
    raw = p + candidate
    if (raw > 100 and error > 0) or (raw < 0 and error < 0):
        candidate = integral
    candidate = min(max(candidate, 0.0), 100.0)
    share = min(max(p + candidate, 0.0), 100.0)
    return share, candidate


def open_seconds(share: float, cycle_s: int, min_pulse_s: int) -> int:
    s = round(share / 100 * cycle_s)
    if s < min_pulse_s:
        return 0
    if s > cycle_s - min_pulse_s:
        return cycle_s
    return s
