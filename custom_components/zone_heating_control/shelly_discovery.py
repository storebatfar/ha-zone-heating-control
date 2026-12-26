"""Find the Shelly output behind a Home Assistant switch using public registry data."""

from __future__ import annotations

import re
from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

SHELLY_DOMAIN = "shelly"
_SWITCH_UNIQUE_ID = re.compile(r"^([0-9A-F]{12})-switch:(\d+)$")


@dataclass(frozen=True)
class ShellyOutput:
    mac: str
    channel: int
    host: str
    port: int
    password: str | None


def find_shelly_output(
    hass: HomeAssistant, switch_entity_id: str
) -> ShellyOutput | None:
    entry = er.async_get(hass).async_get(switch_entity_id)
    if entry is None or entry.platform != SHELLY_DOMAIN or entry.unique_id is None:
        return None
    match = _SWITCH_UNIQUE_ID.match(entry.unique_id)
    if match is None or entry.config_entry_id is None:
        return None
    config_entry = hass.config_entries.async_get_entry(entry.config_entry_id)
    return _output_from_entry(config_entry, match.group(1), int(match.group(2)))


def find_shelly_device(hass: HomeAssistant, mac: str) -> ShellyOutput | None:
    """Reach a Shelly by MAC even when none of its relays is in a zone any more."""
    config_entry = hass.config_entries.async_entry_for_domain_unique_id(
        SHELLY_DOMAIN, mac
    )
    return _output_from_entry(config_entry, mac, 0)


def _output_from_entry(
    config_entry: ConfigEntry | None, mac: str, channel: int
) -> ShellyOutput | None:
    if config_entry is None or config_entry.domain != SHELLY_DOMAIN:
        return None
    data = config_entry.data
    host = data.get("host")
    if not host or data.get("gen", 1) < 2:
        return None
    return ShellyOutput(
        mac=mac,
        channel=channel,
        host=host,
        port=data.get("port", 80),
        password=data.get("password"),
    )


def find_power_sensor(hass: HomeAssistant, switch_entity_id: str) -> str | None:
    registry = er.async_get(hass)
    entry = registry.async_get(switch_entity_id)
    if entry is None:
        return None
    if entry.platform == SHELLY_DOMAIN and entry.unique_id:
        power_unique_id = f"{entry.unique_id}-power"
        return registry.async_get_entity_id("sensor", SHELLY_DOMAIN, power_unique_id)
    if entry.device_id is None:
        return None
    candidates = [
        other.entity_id
        for other in er.async_entries_for_device(registry, entry.device_id)
        if other.domain == "sensor"
        and SensorDeviceClass.POWER in (other.device_class, other.original_device_class)
    ]
    return candidates[0] if len(candidates) == 1 else None
