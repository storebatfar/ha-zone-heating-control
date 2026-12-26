"""Shelly discovery and relay drivers."""

from __future__ import annotations

import asyncio
import logging

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.zone_heating_control.const import ACTUATOR_NC, ACTUATOR_NO
from custom_components.zone_heating_control.relays import (
    GenericRelay,
    ShellyRelay,
    open_on_for,
)
from custom_components.zone_heating_control.shelly_discovery import (
    ShellyOutput,
    find_power_sensor,
    find_shelly_output,
)

from .common import FakeShellyRpc, add_generic_switch, add_shelly_switch, set_temp

OUT = ShellyOutput("A1B2C3D4E5F6", 2, "10.0.0.5", 80, None)


async def test_find_shelly_output_reads_mac_channel_and_host(hass: HomeAssistant):
    add_shelly_switch(hass, "switch.g1", "A1B2C3D4E5F6", 2, host="10.0.0.50")
    assert find_shelly_output(hass, "switch.g1") == ShellyOutput(
        "A1B2C3D4E5F6", 2, "10.0.0.50", 80, None
    )


async def test_find_shelly_output_reads_port_and_password(hass: HomeAssistant):
    config_entry = MockConfigEntry(
        domain="shelly",
        data={"host": "10.0.0.9", "port": 8080, "password": "pw", "gen": 3},
    )
    config_entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "switch",
        "shelly",
        "AABBCCDDEEFF-switch:0",
        suggested_object_id="g9",
        config_entry=config_entry,
    )
    assert find_shelly_output(hass, "switch.g9") == ShellyOutput(
        "AABBCCDDEEFF", 0, "10.0.0.9", 8080, "pw"
    )


async def test_gen1_shelly_is_treated_as_generic(hass: HomeAssistant):
    add_shelly_switch(hass, "switch.g1", "A1B2C3D4E5F6", 0, gen=1)
    assert find_shelly_output(hass, "switch.g1") is None


async def test_generic_switch_is_not_shelly(hass: HomeAssistant):
    add_generic_switch(hass, "switch.plain")
    assert find_shelly_output(hass, "switch.plain") is None


async def test_unknown_unique_id_format_is_not_shelly(hass: HomeAssistant):
    config_entry = MockConfigEntry(domain="shelly", data={"host": "10.0.0.9", "gen": 2})
    config_entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "switch",
        "shelly",
        "A1B2C3D4E5F6-cover:0",
        suggested_object_id="cover",
        config_entry=config_entry,
    )
    assert find_shelly_output(hass, "switch.cover") is None


async def test_power_sensor_found_for_shelly(hass: HomeAssistant):
    add_shelly_switch(hass, "switch.g1", "A1B2C3D4E5F6", 2)
    assert find_power_sensor(hass, "switch.g1") == "sensor.g1_power"


async def test_shelly_without_power_sensor_gives_none(hass: HomeAssistant):
    add_shelly_switch(hass, "switch.g1", "A1B2C3D4E5F6", 2, with_power=False)
    assert find_power_sensor(hass, "switch.g1") is None


def _generic_device_with_switch(hass: HomeAssistant) -> tuple[str, MockConfigEntry]:
    config_entry = MockConfigEntry(domain="other")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id, identifiers={("other", "dev")}
    )
    er.async_get(hass).async_get_or_create(
        "switch",
        "other",
        "sw",
        suggested_object_id="plug",
        config_entry=config_entry,
        device_id=device.id,
    )
    return device.id, config_entry


async def test_power_sensor_on_same_device_for_generic(hass: HomeAssistant):
    device_id, config_entry = _generic_device_with_switch(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        "other",
        "pw",
        suggested_object_id="plug_power",
        config_entry=config_entry,
        device_id=device_id,
        original_device_class="power",
    )
    registry.async_get_or_create(
        "sensor",
        "other",
        "temp",
        suggested_object_id="plug_temp",
        config_entry=config_entry,
        device_id=device_id,
        original_device_class="temperature",
    )
    assert find_power_sensor(hass, "switch.plug") == "sensor.plug_power"


async def test_two_power_sensors_on_device_gives_none(hass: HomeAssistant):
    device_id, config_entry = _generic_device_with_switch(hass)
    registry = er.async_get(hass)
    for unique_id in ("pw1", "pw2"):
        registry.async_get_or_create(
            "sensor",
            "other",
            unique_id,
            config_entry=config_entry,
            device_id=device_id,
            original_device_class="power",
        )
    assert find_power_sensor(hass, "switch.plug") is None


async def test_no_power_sensor_on_device_gives_none(hass: HomeAssistant):
    _generic_device_with_switch(hass)
    assert find_power_sensor(hass, "switch.plug") is None


async def test_switch_without_registry_entry_has_no_power_sensor(hass: HomeAssistant):
    add_generic_switch(hass, "switch.plain")
    assert find_power_sensor(hass, "switch.plain") is None


@pytest.mark.parametrize(
    ("actuator", "hydronic", "expected"),
    [
        (ACTUATOR_NC, True, True),
        (ACTUATOR_NO, True, False),
        (ACTUATOR_NO, False, True),
        (ACTUATOR_NC, False, True),
    ],
)
def test_open_on_for(actuator, hydronic, expected):
    assert open_on_for(actuator, hydronic) is expected


async def test_shelly_open_for_sends_toggle_after(hass: HomeAssistant):
    rpc = FakeShellyRpc()
    relay = ShellyRelay(hass, "switch.g1", True, OUT, rpc)
    await relay.open_for(600)
    assert rpc.calls == [("Switch.Set", {"id": 2, "on": True, "toggle_after": 600})]


async def test_shelly_no_head_open_turns_relay_off(hass: HomeAssistant):
    rpc = FakeShellyRpc()
    await ShellyRelay(hass, "switch.g1", False, OUT, rpc).open_for(600)
    assert rpc.calls[0][1]["on"] is False


async def test_shelly_close_sends_opposite_without_timer(hass: HomeAssistant):
    rpc = FakeShellyRpc()
    await ShellyRelay(hass, "switch.g1", True, OUT, rpc).close()
    assert rpc.calls == [("Switch.Set", {"id": 2, "on": False})]


async def test_shelly_rpc_failure_falls_back_to_switch_service(hass: HomeAssistant):
    calls = async_mock_service(hass, "switch", "turn_on")
    rpc = FakeShellyRpc(fail={"Switch.Set"})
    await ShellyRelay(hass, "switch.g1", True, OUT, rpc).open_for(600)
    assert calls[0].data["entity_id"] == "switch.g1"


async def test_shelly_close_failure_falls_back_to_opposite_service(
    hass: HomeAssistant,
):
    on_calls = async_mock_service(hass, "switch", "turn_on")
    off_calls = async_mock_service(hass, "switch", "turn_off")
    rpc = FakeShellyRpc(fail={"Switch.Set"})
    await ShellyRelay(hass, "switch.g1", True, OUT, rpc).close()
    assert [c.data["entity_id"] for c in off_calls] == ["switch.g1"]
    assert on_calls == []


async def test_shelly_warns_once_until_next_success(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
):
    async_mock_service(hass, "switch", "turn_on")
    rpc = FakeShellyRpc(fail={"Switch.Set"})
    relay = ShellyRelay(hass, "switch.g1", True, OUT, rpc)
    caplog.set_level(logging.WARNING)

    await relay.open_for(600)
    await relay.open_for(600)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1

    rpc.fail.clear()
    await relay.open_for(600)
    rpc.fail.add("Switch.Set")
    await relay.open_for(600)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2


async def test_generic_open_for_nc_head_turns_on_and_ignores_seconds(
    hass: HomeAssistant,
):
    on_calls = async_mock_service(hass, "switch", "turn_on")
    off_calls = async_mock_service(hass, "switch", "turn_off")
    await GenericRelay(hass, "switch.g1", True).open_for(600)
    assert [c.data["entity_id"] for c in on_calls] == ["switch.g1"]
    assert off_calls == []


async def test_generic_open_for_no_head_turns_off(hass: HomeAssistant):
    on_calls = async_mock_service(hass, "switch", "turn_on")
    off_calls = async_mock_service(hass, "switch", "turn_off")
    await GenericRelay(hass, "switch.g1", False).open_for(600)
    assert [c.data["entity_id"] for c in off_calls] == ["switch.g1"]
    assert on_calls == []


async def test_generic_close_for_no_head_turns_on(hass: HomeAssistant):
    on_calls = async_mock_service(hass, "switch", "turn_on")
    off_calls = async_mock_service(hass, "switch", "turn_off")
    await GenericRelay(hass, "switch.g1", False).close()
    assert [c.data["entity_id"] for c in on_calls] == ["switch.g1"]
    assert off_calls == []


async def test_generic_close_for_nc_head_turns_off(hass: HomeAssistant):
    off_calls = async_mock_service(hass, "switch", "turn_off")
    await GenericRelay(hass, "switch.g1", True).close()
    assert [c.data["entity_id"] for c in off_calls] == ["switch.g1"]


async def test_relay_service_calls_are_blocking(hass: HomeAssistant):
    finished = []

    async def slow_handler(call):
        await asyncio.sleep(0.01)
        finished.append(call.data["entity_id"])

    hass.services.async_register("switch", "turn_on", slow_handler)
    await GenericRelay(hass, "switch.g1", True).open_for(60)
    assert finished == ["switch.g1"]


@pytest.mark.parametrize(
    ("state", "expected"),
    [("on", "on"), ("off", "off"), ("unavailable", None), ("unknown", None)],
)
async def test_relay_state(hass: HomeAssistant, state, expected):
    add_generic_switch(hass, "switch.g1", state)
    assert GenericRelay(hass, "switch.g1", True).state() == expected


async def test_relay_state_missing_entity_is_none(hass: HomeAssistant):
    assert GenericRelay(hass, "switch.missing", True).state() is None


async def test_relay_flags(hass: HomeAssistant):
    assert GenericRelay(hass, "switch.g1", True).is_shelly is False
    assert ShellyRelay(hass, "switch.g1", True, OUT, FakeShellyRpc()).is_shelly is True


async def test_set_temp_helper_writes_unit(hass: HomeAssistant):
    set_temp(hass, "sensor.t", 21.5)
    state = hass.states.get("sensor.t")
    assert state.state == "21.5"
    assert state.attributes["unit_of_measurement"] == "°C"


async def test_fake_rpc_responses_value_and_callable():
    rpc = FakeShellyRpc(
        responses={"A": {"x": 1}, "B": lambda params: {"echo": params["k"]}}
    )
    assert await rpc.call("A") == {"x": 1}
    assert await rpc.call("B", {"k": 3}) == {"echo": 3}
    assert await rpc.call("C") == {}


async def test_channels_of_one_shelly_share_its_config_entry_and_device(
    hass: HomeAssistant,
):
    add_shelly_switch(hass, "switch.g1", "A1B2C3D4E5F6", 0)
    add_shelly_switch(hass, "switch.g2", "A1B2C3D4E5F6", 1)
    registry = er.async_get(hass)
    first, second = registry.async_get("switch.g1"), registry.async_get("switch.g2")
    assert first.config_entry_id == second.config_entry_id
    assert first.device_id == second.device_id
    assert len(hass.config_entries.async_entries("shelly")) == 1
    assert find_shelly_output(hass, "switch.g2") == ShellyOutput(
        "A1B2C3D4E5F6", 1, "10.0.0.5", 80, None
    )
    assert find_power_sensor(hass, "switch.g2") == "sensor.g2_power"
