"""Config flow, options flow and zone subentries."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.zone_heating_control.const import (
    CONF_ACTUATOR,
    CONF_CYCLE,
    CONF_FALLBACK_SHARE,
    CONF_FROST_TEMP,
    CONF_HEARTBEAT_TIMEOUT,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_PREHEAT,
    CONF_PUMP,
    CONF_PUMP_RUN_ON,
    CONF_PUMP_START_DELAY,
    CONF_RELAYS,
    CONF_SCHEDULE,
    CONF_SENSORS,
    CONF_USE_WATCHDOG,
    DOMAIN,
)
from custom_components.zone_heating_control.system import SystemSettings

from .common import MAC, add_shelly_switch, make_entry, set_temp, zone_data

SAFETY = {
    CONF_USE_WATCHDOG: True,
    CONF_FALLBACK_SHARE: 30,
    CONF_HEARTBEAT_TIMEOUT: 15,
}


def zone_input(**overrides: Any) -> dict[str, Any]:
    advanced = overrides.pop("advanced", {})
    return {
        "name": "Stue",
        "heating_type": "floor_concrete",
        "sensors": ["sensor.stue"],
        "relays": ["switch.r1"],
        "min_temp": 5,
        "max_temp": 30,
        "setback_degrees": 2,
        **overrides,
        "advanced": advanced,
    }


async def start_zone_flow(hass, entry, source="user", subentry_id=None):
    context: dict[str, Any] = {"source": source}
    if subentry_id:
        context["subentry_id"] = subentry_id
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "zone"), context=context
    )


async def submit_zone(hass, flow_id, **overrides):
    return await hass.config_entries.subentries.async_configure(
        flow_id, zone_input(**overrides)
    )


async def test_full_flow_with_pump_creates_entry(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "Gulvvarme", CONF_ACTUATOR: "no", "has_pump": True},
    )
    assert result["step_id"] == "pump"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_PUMP: "switch.pump", CONF_PUMP_START_DELAY: 4, CONF_PUMP_RUN_ON: 6},
    )
    assert result["step_id"] == "safety"

    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**SAFETY, CONF_FROST_TEMP: 6}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Gulvvarme"
    assert result["data"] == {
        "name": "Gulvvarme",
        CONF_ACTUATOR: "no",
        CONF_PUMP: "switch.pump",
        CONF_PUMP_START_DELAY: 4,
        CONF_PUMP_RUN_ON: 6,
        CONF_USE_WATCHDOG: True,
        CONF_FALLBACK_SHARE: 30,
        CONF_HEARTBEAT_TIMEOUT: 15,
        CONF_FROST_TEMP: 6,
    }
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    settings = SystemSettings.from_entry(entry)
    assert settings.pump_switch == "switch.pump"
    assert settings.frost_temp == 6.0


async def test_flow_without_pump_skips_pump_step(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "Radiatorer", CONF_ACTUATOR: "nc", "has_pump": False},
    )
    assert result["step_id"] == "safety"

    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], SAFETY
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PUMP] is None
    assert result["data"][CONF_FROST_TEMP] is None
    assert result["data"][CONF_PUMP_START_DELAY] == 3
    assert "has_pump" not in result["data"]


async def test_options_flow_saves_to_options(hass):
    entry = make_entry(
        hass,
        [],
        pump_switch="switch.pump",
        pump_start_delay=3,
        pump_run_on=5,
        use_watchdog=True,
        fallback_share=30,
        heartbeat_timeout=15,
        frost_temp=None,
    )
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        defaults = {str(key): key.default() for key in result["data_schema"].schema}
        assert defaults["has_pump"] is True
        assert defaults[CONF_ACTUATOR] == "nc"

        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ACTUATOR: "no", "has_pump": True}
        )
        assert result["step_id"] == "pump"
        suggested = {
            str(key): (key.description or {}).get("suggested_value")
            for key in result["data_schema"].schema
        }
        assert suggested[CONF_PUMP] == "switch.pump"

        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_PUMP: "switch.pump2", CONF_PUMP_START_DELAY: 2, CONF_PUMP_RUN_ON: 8},
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_USE_WATCHDOG: False,
                CONF_FALLBACK_SHARE: 40,
                CONF_HEARTBEAT_TIMEOUT: 20,
                CONF_FROST_TEMP: 7.5,
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_ACTUATOR: "no",
        CONF_PUMP: "switch.pump2",
        CONF_PUMP_START_DELAY: 2,
        CONF_PUMP_RUN_ON: 8,
        CONF_USE_WATCHDOG: False,
        CONF_FALLBACK_SHARE: 40,
        CONF_HEARTBEAT_TIMEOUT: 20,
        CONF_FROST_TEMP: 7.5,
    }
    assert entry.data[CONF_PUMP] == "switch.pump"
    settings = SystemSettings.from_entry(entry)
    assert settings.pump_switch == "switch.pump2"
    assert settings.actuator == "no"


async def test_options_flow_can_remove_the_pump(hass):
    entry = make_entry(hass, [], pump_switch="switch.pump")
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ACTUATOR: "nc", "has_pump": False}
        )
        assert result["step_id"] == "safety"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], SAFETY
        )
    assert entry.options[CONF_PUMP] is None
    assert SystemSettings.from_entry(entry).pump_switch is None


async def test_add_zone_subentry(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await submit_zone(
        hass,
        result["flow_id"],
        relays=["switch.r1", "switch.r2"],
        sensors=["sensor.a", "sensor.b"],
        setback_schedule="schedule.natten",
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Stue"
    assert result["data"]["relays"] == ["switch.r1", "switch.r2"]
    assert result["data"]["sensors"] == ["sensor.a", "sensor.b"]
    assert result["data"]["setback_schedule"] == "schedule.natten"
    (subentry,) = entry.subentries.values()
    assert subentry.title == "Stue"
    assert subentry.subentry_type == "zone"


async def test_relay_in_two_zones_is_rejected(hass):
    entry = make_entry(hass, [zone_data(name="A", relays=("switch.r1",))])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], name="B")
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_RELAYS: "relay_in_use"}
    assert len(entry.subentries) == 1

    result = await submit_zone(hass, result["flow_id"], name="B", relays=["switch.r2"])
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_pump_as_zone_relay_is_rejected(hass):
    entry = make_entry(hass, [], pump_switch="switch.r1")
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"])
    assert result["errors"] == {CONF_RELAYS: "relay_is_pump"}


async def test_pump_from_options_is_respected(hass):
    entry = make_entry(hass, [], pump_switch="switch.old")
    hass.config_entries.async_update_entry(entry, options={CONF_PUMP: "switch.r1"})
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"])
    assert result["errors"] == {CONF_RELAYS: "relay_is_pump"}


async def test_empty_lists_are_rejected(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], sensors=[], relays=[])
    assert result["errors"] == {CONF_SENSORS: "no_sensors", CONF_RELAYS: "no_relays"}


async def test_reconfigure_keeps_own_relays(hass):
    entry = make_entry(
        hass,
        [
            zone_data(name="A", relays=("switch.r1", "switch.r2"), subentry_id="a"),
            zone_data(name="B", relays=("switch.r3",), subentry_id="b"),
        ],
    )
    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    assert result["step_id"] == "reconfigure"
    prefilled = {
        str(key): key.default()
        for key in result["data_schema"].schema
        if key.default is not None and callable(key.default)
    }
    assert prefilled["relays"] == ["switch.r1", "switch.r2"]

    result = await submit_zone(
        hass,
        result["flow_id"],
        name="A2",
        relays=["switch.r1", "switch.r2", "switch.r4"],
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    updated = entry.subentries["a"]
    assert updated.title == "A2"
    assert updated.data["relays"] == ["switch.r1", "switch.r2", "switch.r4"]

    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    result = await submit_zone(hass, result["flow_id"], relays=["switch.r3"])
    assert result["errors"] == {CONF_RELAYS: "relay_in_use"}


async def test_reconfigure_prefills_advanced_values(hass):
    entry = make_entry(
        hass,
        [zone_data(subentry_id="a", cycle_minutes=25, kp=33, setback_schedule=None)],
    )
    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    (advanced_key,) = [k for k in result["data_schema"].schema if k == "advanced"]
    section_schema = result["data_schema"].schema[advanced_key].schema.schema
    suggested = {
        str(key): (key.description or {}).get("suggested_value")
        for key in section_schema
    }
    assert suggested[CONF_CYCLE] == 25
    assert suggested[CONF_KP] == 33
    assert suggested[CONF_MIN_PULSE] is None


async def test_min_above_max_rejected(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], min_temp=25, max_temp=25)
    assert result["errors"] == {CONF_MIN_TEMP: "min_above_max"}
    result = await submit_zone(hass, result["flow_id"], min_temp=26, max_temp=20)
    assert result["errors"] == {CONF_MIN_TEMP: "min_above_max"}


async def test_pulse_too_long_rejected(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(
        hass, result["flow_id"], advanced={CONF_CYCLE: 10, CONF_MIN_PULSE: 5}
    )
    assert result["errors"] == {CONF_MIN_PULSE: "pulse_too_long"}

    result = await submit_zone(
        hass, result["flow_id"], advanced={CONF_CYCLE: 10, CONF_MIN_PULSE: 4}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_pulse_check_uses_preset_for_blank_fields(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced={CONF_MIN_PULSE: 8}
    )
    assert result["errors"] == {CONF_MIN_PULSE: "pulse_too_long"}
    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced={CONF_CYCLE: 20}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_blank_advanced_fields_store_none(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    for key in (CONF_CYCLE, CONF_MIN_PULSE, CONF_PREHEAT, CONF_KP, CONF_KI):
        assert data[key] is None
    assert data[CONF_SCHEDULE] is None
    assert "advanced" not in data


async def test_filled_advanced_fields_are_stored_flat(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(
        hass,
        result["flow_id"],
        advanced={
            CONF_CYCLE: 40,
            CONF_MIN_PULSE: 6,
            CONF_PREHEAT: 90,
            CONF_KP: 35,
            CONF_KI: 3,
        },
    )
    data = result["data"]
    assert (data[CONF_CYCLE], data[CONF_MIN_PULSE], data[CONF_PREHEAT]) == (40, 6, 90)
    assert (data[CONF_KP], data[CONF_KI]) == (35, 3)
    assert data[CONF_MAX_TEMP] == 30


async def test_adding_and_removing_a_zone_reloads_the_entry(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    add_shelly_switch(hass, "switch.kok", MAC, 1)
    set_temp(hass, "sensor.stue", 20.0)
    set_temp(hass, "sensor.kok", 20.0)
    entry, _ = await make_system([zone_data(subentry_id="stue")])
    assert hass.states.get("climate.stue") is not None
    assert hass.states.get("climate.kok") is None

    result = await start_zone_flow(hass, entry)
    result = await submit_zone(
        hass,
        result["flow_id"],
        name="Køkken",
        sensors=["sensor.kok"],
        relays=["switch.kok"],
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    (new_id,) = [sid for sid in entry.subentries if sid != "stue"]
    kitchen = [e for e in registry.entities.values() if e.config_subentry_id == new_id]
    assert {e.domain for e in kitchen} >= {"climate", "sensor", "binary_sensor"}
    assert hass.states.get(kitchen[0].entity_id) is not None
    assert hass.states.get("climate.stue") is not None
    assert new_id in entry.runtime_data.zones

    hass.config_entries.async_remove_subentry(entry, new_id)
    await hass.async_block_till_done()
    assert new_id not in entry.runtime_data.zones
    assert not [e for e in registry.entities.values() if e.config_subentry_id == new_id]
    assert all(hass.states.get(e.entity_id) is None for e in kitchen)
    assert dr.async_get(hass).async_get_device({(DOMAIN, new_id)}) is None
    assert hass.states.get("climate.stue") is not None


def _field_names(schema) -> set[str]:
    return {str(key) for key in schema.schema}


async def test_every_form_field_has_a_label_and_description(hass):
    import json
    from pathlib import Path

    strings = json.loads(
        (
            Path(__file__).parent.parent
            / "custom_components/zone_heating_control/strings.json"
        ).read_text()
    )

    def check(step_strings, schema):
        for name in _field_names(schema):
            if name == "advanced":
                continue
            assert name in step_strings["data"], name
            assert name in step_strings["data_description"], name
        advanced = schema.schema.get("advanced")
        if advanced is not None:
            inner = _field_names(advanced.schema)
            assert inner == set(step_strings["sections"]["advanced"]["data"])
            assert inner == set(
                step_strings["sections"]["advanced"]["data_description"]
            )

    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    check(strings["config"]["step"]["user"], flow["data_schema"])
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "X", CONF_ACTUATOR: "nc", "has_pump": True}
    )
    check(strings["config"]["step"]["pump"], flow["data_schema"])
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {CONF_PUMP: "switch.p", CONF_PUMP_START_DELAY: 1, CONF_PUMP_RUN_ON: 1},
    )
    check(strings["config"]["step"]["safety"], flow["data_schema"])

    entry = make_entry(hass, [])
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    check(strings["options"]["step"]["init"], flow["data_schema"])

    for source, step in (("user", "user"), ("reconfigure", "reconfigure")):
        entry = make_entry(hass, [zone_data(subentry_id="z")], entry_id=f"e_{source}")
        flow = await start_zone_flow(hass, entry, source, "z")
        check(strings["config_subentries"]["zone"]["step"][step], flow["data_schema"])


async def test_options_flow_rejects_a_pump_that_is_a_zone_relay(hass):
    entry = make_entry(hass, [zone_data(relays=("switch.r1",))])
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ACTUATOR: "nc", "has_pump": True}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_PUMP: "switch.r1", CONF_PUMP_START_DELAY: 3, CONF_PUMP_RUN_ON: 5},
        )
        assert result["step_id"] == "pump"
        assert result["errors"] == {CONF_PUMP: "pump_is_zone_relay"}

        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_PUMP: "switch.pump", CONF_PUMP_START_DELAY: 3, CONF_PUMP_RUN_ON: 5},
        )
        assert result["step_id"] == "safety"
