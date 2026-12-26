"""Share of the cycle each zone is open for."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZoneHeatingConfigEntry
from .entity import ZoneEntity
from .system import SystemController
from .zone import ZoneController


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZoneHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    system = entry.runtime_data
    for subentry_id, zone in system.zones.items():
        async_add_entities(
            [ZoneShareSensor(system, zone)], config_subentry_id=subentry_id
        )


class ZoneShareSensor(ZoneEntity, SensorEntity):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "share"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "share")

    @property
    def native_value(self) -> float:
        return round(self.zone.share, 1)
