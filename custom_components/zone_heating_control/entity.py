"""Base entities: views over the system and zone controllers, pushed on change."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .system import SystemController
from .zone import ZoneController


class SystemEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, system: SystemController, key: str) -> None:
        self.system = system
        entry_id = system.entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.system.add_listener(self.async_write_ha_state))


def zone_device_fields(subentry_id: str, name: str) -> dict[str, Any]:
    return {
        "identifiers": {(DOMAIN, subentry_id)},
        "name": name,
        "manufacturer": "storebatfar",
        "model": "Heating zone",
    }


class ZoneEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, system: SystemController, zone: ZoneController, key: str
    ) -> None:
        self.system = system
        self.zone = zone
        subentry_id = zone.config.subentry_id
        self._attr_unique_id = f"{subentry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            **zone_device_fields(subentry_id, zone.config.name)
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.zone.add_listener(self.async_write_ha_state))
