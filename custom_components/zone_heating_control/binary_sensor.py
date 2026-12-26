"""Per-zone problem sensor."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
        async_add_entities([ZoneProblem(system, zone)], config_subentry_id=subentry_id)


class ZoneProblem(ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "problem"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "problem")

    @property
    def is_on(self) -> bool:
        return bool(self.zone.problems)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        problems = self.zone.problems
        return {
            "reasons": sorted(problems),
            "relays": sorted({r for relays in problems.values() for r in relays}),
        }
