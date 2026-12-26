"""System switches: heating season, watch-only and vacation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZoneHeatingConfigEntry
from .entity import SystemEntity
from .storage import SystemRuntime
from .system import SystemController


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZoneHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    system = entry.runtime_data
    async_add_entities(
        [
            SystemSwitch(
                system,
                "heating_season",
                lambda r: r.season_on,
                system.async_set_season,
            ),
            SystemSwitch(
                system,
                "watch_only",
                lambda r: r.watch_only,
                system.async_set_watch_only,
            ),
            SystemSwitch(
                system,
                "vacation",
                lambda r: r.vacation_on,
                system.async_set_vacation,
            ),
        ]
    )


class SystemSwitch(SystemEntity, SwitchEntity):
    def __init__(
        self,
        system: SystemController,
        key: str,
        read: Callable[[SystemRuntime], bool],
        write: Callable[[bool], Awaitable[None]],
    ) -> None:
        super().__init__(system, key)
        self._read = read
        self._write = write

    @property
    def is_on(self) -> bool:
        return self._read(self.system.runtime)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._write(False)
