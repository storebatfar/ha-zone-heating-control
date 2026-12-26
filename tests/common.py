"""Shared test helpers."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.zone_heating_control.shelly_rpc import ShellyRpcError


class FakeShellyRpc:
    """Stands in for ShellyRpc; records calls and serves canned responses."""

    def __init__(
        self,
        responses: dict[str, Any] | None = None,
        fail: set[str] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.responses: dict[str, Any] = responses or {}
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
