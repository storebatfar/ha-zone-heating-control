"""Vacation target temperature."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.const import UnitOfTemperature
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
    async_add_entities([VacationTargetNumber(entry.runtime_data)])


class VacationTargetNumber(SystemEntity, NumberEntity):
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = 5.0
    _attr_native_max_value = 25.0
    _attr_native_step = 0.5

    def __init__(self, system: SystemController) -> None:
        super().__init__(system, "vacation_target")

    @property
    def native_value(self) -> float:
        return self.system.runtime.vacation_target

    async def async_set_native_value(self, value: float) -> None:
        await self.system.async_set_vacation_target(value)
