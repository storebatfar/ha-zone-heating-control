"""Entities: one device per zone under the system device."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.zone_heating_control.const import DOMAIN

from .common import MAC, SYSTEM_ENTRY_ID, add_shelly_switch, set_temp, zone_data

SYSTEM_ENTITIES = (
    "switch.gulvvarme_heating_season",
    "switch.gulvvarme_watch_only",
    "switch.gulvvarme_vacation",
    "number.gulvvarme_vacation_temperature",
    "datetime.gulvvarme_vacation_ends",
)


async def setup_stue(make_system, hass, **runtime):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    return await make_system([zone_data(subentry_id="stue")], runtime=runtime)


async def test_setup_creates_entities_per_zone_and_system(hass, make_system):
    await setup_stue(make_system, hass)
    for entity_id in (
        "climate.stue",
        "sensor.stue_share",
        "binary_sensor.stue_problem",
        *SYSTEM_ENTITIES,
    ):
        assert hass.states.get(entity_id) is not None, entity_id

    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    system_device = devices.async_get_device({(DOMAIN, SYSTEM_ENTRY_ID)})
    zone_device = devices.async_get_device({(DOMAIN, "stue")})
    assert system_device.name == "Gulvvarme"
    assert zone_device.name == "Stue"
    assert zone_device.via_device_id == system_device.id

    climate = entities.async_get("climate.stue")
    assert climate.unique_id == "stue_climate"
    assert climate.config_subentry_id == "stue"
    assert climate.device_id == zone_device.id
    assert entities.async_get("sensor.stue_share").config_subentry_id == "stue"
    assert entities.async_get("binary_sensor.stue_problem").config_subentry_id == "stue"
    for entity_id in SYSTEM_ENTITIES:
        entry = entities.async_get(entity_id)
        assert entry.config_subentry_id is None
        assert entry.device_id == system_device.id


async def test_climate_reports_target_share_and_action(hass, make_system):
    await setup_stue(make_system, hass)
    state = hass.states.get("climate.stue")
    assert state.state == "heat"
    assert state.attributes["hvac_modes"] == ["heat", "off"]
    assert state.attributes["temperature"] == 21.0
    assert state.attributes["current_temperature"] == 20.0
    assert state.attributes["target_temp_step"] == 0.5
    assert state.attributes["min_temp"] == 5.0
    assert state.attributes["max_temp"] == 30.0
    assert state.attributes["hvac_action"] == "heating"
    assert state.attributes["effective_target"] == 21.0
    assert state.attributes["share"] == 40.0
    assert state.attributes["mode"] == "normal"
    assert state.attributes["setback_active"] is False
    assert state.attributes["preheating"] is False
    assert hass.states.get("sensor.stue_share").state == "40.0"
    assert hass.states.get("sensor.stue_share").attributes["unit_of_measurement"] == "%"


async def test_climate_off_closes_and_reports_off(hass, make_system, rpcs):
    _, system = await setup_stue(make_system, hass)
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    state = hass.states.get("climate.stue")
    assert state.state == "off"
    assert state.attributes["hvac_action"] == "off"
    assert not system.zones["stue"].is_open
    assert rpcs[MAC].calls[-1] == ("Switch.Set", {"id": 0, "on": False})


async def test_climate_idle_when_on_and_closed(hass, make_system):
    set_temp(hass, "sensor.stue", 23.0)
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    await make_system([zone_data(subentry_id="stue")])
    assert hass.states.get("climate.stue").attributes["hvac_action"] == "idle"


async def test_problem_sensor_lists_reasons_and_relays(hass, make_system):
    await setup_stue(make_system, hass)
    assert hass.states.get("binary_sensor.stue_problem").state == "off"
    hass.states.async_set("switch.stue", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_problem")
    assert state.state == "on"
    assert state.attributes["device_class"] == "problem"
    assert state.attributes["reasons"] == ["relay"]
    assert state.attributes["relays"] == ["switch.stue"]


async def test_vacation_entities_drive_the_system(hass, make_system):
    _, system = await setup_stue(make_system, hass)
    back = (dt_util.utcnow() + timedelta(days=3)).replace(microsecond=0)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.gulvvarme_vacation_temperature", "value": 14.5},
        blocking=True,
    )
    await hass.services.async_call(
        "datetime",
        "set_value",
        {"entity_id": "datetime.gulvvarme_vacation_ends", "datetime": back},
        blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    assert system.runtime.vacation_target == 14.5
    assert system.runtime.vacation_return == back
    assert system.runtime.vacation_on
    assert hass.states.get("number.gulvvarme_vacation_temperature").state == "14.5"
    assert (
        dt_util.parse_datetime(
            hass.states.get("datetime.gulvvarme_vacation_ends").state
        )
        == back
    )
    assert hass.states.get("switch.gulvvarme_vacation").state == "on"
    assert hass.states.get("climate.stue").attributes["mode"] == "vacation"
    assert hass.states.get("climate.stue").attributes["effective_target"] == 14.5
