"""Vacation return date and time."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZoneHeatingConfigEntry
from .entity import SystemEntity
from .system import SystemController


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZoneHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([VacationReturnDateTime(entry.runtime_data)])


class VacationReturnDateTime(SystemEntity, DateTimeEntity):
    def __init__(self, system: SystemController) -> None:
        super().__init__(system, "vacation_return")

    @property
    def native_value(self) -> datetime | None:
        return self.system.runtime.vacation_return

    async def async_set_value(self, value: datetime) -> None:
        await self.system.async_set_vacation_return(value)
