"""Shared test helpers."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.zone_heating_control.shelly_rpc import ShellyRpcError

SAFE_SWITCH_CONFIG = {"initial_state": "off", "auto_on": False, "auto_off": False}


class FakeShellyRpc:
    """Stands in for ShellyRpc; records calls and serves canned responses."""

    def __init__(
        self,
        responses: dict[str, Any] | None = None,
        fail: set[str] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.responses: dict[str, Any] = {
            "Switch.GetConfig": SAFE_SWITCH_CONFIG,
            **(responses or {}),
        }
        self.fail: set[str] = fail or set()

    async def call(self, method: str, params: dict | None = None) -> dict:
        params = params or {}
        self.calls.append((method, params))
        if method in self.fail:
            raise ShellyRpcError(None, f"{method} failed")
        response = self.responses.get(method, {})
        if callable(response):
            return response(params)
        return response


def add_shelly_switch(
    hass: HomeAssistant,
    entity_id: str,
    mac: str,
    channel: int,
    host: str = "10.0.0.5",
    with_power: bool = True,
    gen: int = 2,
) -> None:
    config_entry = hass.config_entries.async_entry_for_domain_unique_id("shelly", mac)
    if config_entry is None:
        config_entry = MockConfigEntry(
            domain="shelly", data={"host": host, "gen": gen}, unique_id=mac
        )
        config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={("shelly", mac)},
        name=f"Shelly {mac}",
    )
    registry = er.async_get(hass)
    unique_id = f"{mac}-switch:{channel}"
    object_id = entity_id.split(".", 1)[1]
    registry.async_get_or_create(
        "switch",
        "shelly",
        unique_id,
        suggested_object_id=object_id,
        config_entry=config_entry,
        device_id=device.id,
    )
    hass.states.async_set(entity_id, "off")
    if with_power:
        power = registry.async_get_or_create(
            "sensor",
            "shelly",
            f"{unique_id}-power",
            suggested_object_id=f"{object_id}_power",
            config_entry=config_entry,
            device_id=device.id,
            original_device_class="power",
        )
        hass.states.async_set(power.entity_id, "0", {"unit_of_measurement": "W"})


def add_generic_switch(hass: HomeAssistant, entity_id: str, state: str = "off") -> None:
    hass.states.async_set(entity_id, state)


def set_temp(
    hass: HomeAssistant, entity_id: str, value: float, unit: str = "°C"
) -> None:
    hass.states.async_set(
        entity_id,
        str(value),
        {"unit_of_measurement": unit, "device_class": "temperature"},
    )


SYSTEM_ENTRY_ID = "sys1"
MAC = "A1B2C3D4E5F6"


def zone_data(
    name: str = "Stue",
    relays: tuple[str, ...] = ("switch.stue",),
    sensors: tuple[str, ...] = ("sensor.stue",),
    heating_type: str = "floor_concrete",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "name": name,
        "heating_type": heating_type,
        "sensors": list(sensors),
        "relays": list(relays),
        **extra,
    }


def make_entry(
    hass: HomeAssistant,
    zones: list[dict[str, Any]],
    entry_id: str = SYSTEM_ENTRY_ID,
    version: int = 2,
    **data: Any,
) -> MockConfigEntry:
    subentries = []
    for zone in zones:
        zone = dict(zone)
        subentry: dict[str, Any] = {
            "data": zone,
            "subentry_type": "zone",
            "title": zone["name"],
            "unique_id": None,
        }
        if "subentry_id" in zone:
            subentry["subentry_id"] = zone.pop("subentry_id")
        subentries.append(subentry)
    entry = MockConfigEntry(
        domain="zone_heating_control",
        entry_id=entry_id,
        version=version,
        title="Gulvvarme",
        data={
            "name": "Gulvvarme",
            "actuator_type": "nc",
            "pump_switch": None,
            **data,
        },
        subentries_data=subentries,
    )
    entry.add_to_hass(hass)
    return entry


async def register_switch_services(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Record switch service calls and mirror them into the entity state.

    The switch component is set up first so it can't replace these handlers later.
    """
    await async_setup_component(hass, "switch", {})
    calls: list[tuple[str, str]] = []

    async def handle(call) -> None:
        on = call.service == "turn_on"
        entity_ids = call.data["entity_id"]
        if isinstance(entity_ids, str):
            entity_ids = [entity_ids]
        for entity_id in entity_ids:
            calls.append((call.service, entity_id))
            hass.states.async_set(entity_id, "on" if on else "off")

    hass.services.async_register("switch", "turn_on", handle)
    hass.services.async_register("switch", "turn_off", handle)
    return calls
