"""Runtime state that must survive a restart."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_TARGET,
    DEFAULT_VACATION_TARGET,
    DOMAIN,
    STORAGE_VERSION,
)


def _dump_dt(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _load_dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    parsed = dt_util.parse_datetime(value)
    if parsed is None or parsed.tzinfo is None:
        return None
    return parsed


def _load_bool(data: Mapping[str, Any], key: str, default: bool) -> bool:
    value = data.get(key)
    return value if isinstance(value, bool) else default


def _load_float(data: Mapping[str, Any], key: str, default: float) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    return float(value)


def _load_optional_float(data: Mapping[str, Any], key: str) -> float | None:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _load_watchdog_macs(data: Mapping[str, Any]) -> set[str]:
    value = data.get("watchdog_macs")
    if not isinstance(value, list):
        return set()
    return {mac for mac in value if isinstance(mac, str)}


def _load_managed_relays(data: Mapping[str, Any]) -> dict[str, bool]:
    value = data.get("managed_relays")
    if not isinstance(value, Mapping):
        return {}
    return {
        entity_id: open_on
        for entity_id, open_on in value.items()
        if isinstance(entity_id, str) and isinstance(open_on, bool)
    }


@dataclass
class ZoneRuntime:
    target: float = DEFAULT_TARGET
    hvac_on: bool = True
    integral: float = 0.0
    integral_at: datetime | None = None
    hold_temp: float | None = None
    hold_until: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "hvac_on": self.hvac_on,
            "integral": self.integral,
            "integral_at": _dump_dt(self.integral_at),
            "hold_temp": self.hold_temp,
            "hold_until": _dump_dt(self.hold_until),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ZoneRuntime:
        default = cls()
        return cls(
            target=_load_float(data, "target", default.target),
            hvac_on=_load_bool(data, "hvac_on", default.hvac_on),
            integral=_load_float(data, "integral", default.integral),
            integral_at=_load_dt(data.get("integral_at")),
            hold_temp=_load_optional_float(data, "hold_temp"),
            hold_until=_load_dt(data.get("hold_until")),
        )


@dataclass
class SystemRuntime:
    season_on: bool = True
    # A new system calculates without switching anything until the user opts in.
    watch_only: bool = True
    vacation_on: bool = False
    vacation_target: float = DEFAULT_VACATION_TARGET
    vacation_return: datetime | None = None
    watchdog_macs: set[str] = field(default_factory=set)
    managed_relays: dict[str, bool] = field(default_factory=dict)
    zones: dict[str, ZoneRuntime] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "season_on": self.season_on,
            "watch_only": self.watch_only,
            "vacation_on": self.vacation_on,
            "vacation_target": self.vacation_target,
            "vacation_return": _dump_dt(self.vacation_return),
            "watchdog_macs": sorted(self.watchdog_macs),
            "managed_relays": dict(sorted(self.managed_relays.items())),
            "zones": {zid: zone.to_dict() for zid, zone in self.zones.items()},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SystemRuntime:
        default = cls()
        zones = data.get("zones")
        return cls(
            season_on=_load_bool(data, "season_on", default.season_on),
            watch_only=_load_bool(data, "watch_only", default.watch_only),
            vacation_on=_load_bool(data, "vacation_on", default.vacation_on),
            vacation_target=_load_float(
                data, "vacation_target", default.vacation_target
            ),
            vacation_return=_load_dt(data.get("vacation_return")),
            watchdog_macs=_load_watchdog_macs(data),
            managed_relays=_load_managed_relays(data),
            zones={
                zid: ZoneRuntime.from_dict(zone)
                for zid, zone in (zones.items() if isinstance(zones, Mapping) else ())
                if isinstance(zone, Mapping)
            },
        )


class RuntimeStore:
    """One storage file per config entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}"
        )

    async def load(self) -> SystemRuntime:
        data = await self._store.async_load()
        if not isinstance(data, Mapping):
            return SystemRuntime()
        return SystemRuntime.from_dict(data)

    def schedule_save(self, runtime: SystemRuntime) -> None:
        self._store.async_delay_save(runtime.to_dict, 1)

    async def save(self, runtime: SystemRuntime) -> None:
        await self._store.async_save(runtime.to_dict())

    async def remove(self) -> None:
        await self._store.async_remove()
