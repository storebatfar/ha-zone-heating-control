"""A zone's resolved configuration: subentry data merged with its heating preset."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from .const import (
    CONF_CYCLE,
    CONF_HEATING_TYPE,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_NAME,
    CONF_PREHEAT,
    CONF_RELAYS,
    CONF_SCHEDULE,
    CONF_SENSORS,
    CONF_SETBACK,
    PRESETS,
    ZONE_DEFAULTS,
)
from .control import Gains


@dataclass(frozen=True)
class ZoneConfig:
    subentry_id: str
    name: str
    heating_type: str
    sensors: tuple[str, ...]
    relays: tuple[str, ...]
    min_temp: float
    max_temp: float
    schedule: str | None
    setback: float
    cycle_s: int
    min_pulse_s: int
    preheat: timedelta
    gains: Gains
    hydronic: bool

    @classmethod
    def from_subentry(cls, subentry_id: str, data: Mapping[str, Any]) -> ZoneConfig:
        preset = PRESETS[data[CONF_HEATING_TYPE]]

        def value(key: str, default: Any) -> Any:
            found = data.get(key)
            return default if found is None else found

        return cls(
            subentry_id=subentry_id,
            name=data[CONF_NAME],
            heating_type=data[CONF_HEATING_TYPE],
            sensors=tuple(data[CONF_SENSORS]),
            relays=tuple(data[CONF_RELAYS]),
            min_temp=float(value(CONF_MIN_TEMP, ZONE_DEFAULTS[CONF_MIN_TEMP])),
            max_temp=float(value(CONF_MAX_TEMP, ZONE_DEFAULTS[CONF_MAX_TEMP])),
            schedule=value(CONF_SCHEDULE, ZONE_DEFAULTS[CONF_SCHEDULE]) or None,
            setback=float(value(CONF_SETBACK, ZONE_DEFAULTS[CONF_SETBACK])),
            cycle_s=round(float(value(CONF_CYCLE, preset.cycle_min)) * 60),
            min_pulse_s=round(float(value(CONF_MIN_PULSE, preset.min_pulse_min)) * 60),
            preheat=timedelta(minutes=value(CONF_PREHEAT, preset.preheat_min)),
            gains=Gains(
                float(value(CONF_KP, preset.kp)), float(value(CONF_KI, preset.ki))
            ),
            hydronic=preset.hydronic,
        )
