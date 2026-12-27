"""Config flow, options flow and zone subentries."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import voluptuous as vol
import voluptuous_serialize
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.zone_heating_control.const import (
    CONF_ACTUATOR,
    CONF_CONTROL_MODE,
    CONF_CYCLE,
    CONF_DEFAULT_MODE,
    CONF_FALLBACK_SHARE,
    CONF_FROST_TEMP,
    CONF_HEARTBEAT_TIMEOUT,
    CONF_HEATING_TYPE,
    CONF_HYSTERESIS,
    CONF_INTERVALS,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_PREHEAT,
    CONF_PUMP,
    CONF_PUMP_RUN_ON,
    CONF_PUMP_START_DELAY,
    CONF_RELAYS,
    CONF_SENSORS,
    CONF_SYSTEM_HEATING_TYPE,
    CONF_USE_WATCHDOG,
    DOMAIN,
    PRESETS,
)
from custom_components.zone_heating_control.system import SystemSettings
from custom_components.zone_heating_control.zone_config import ZoneConfig

from .common import MAC, add_shelly_switch, make_entry, set_temp, zone_data

SAFETY = {
    CONF_USE_WATCHDOG: True,
    CONF_FALLBACK_SHARE: 30,
    CONF_HEARTBEAT_TIMEOUT: 15,
}

ADVANCED = (
    CONF_CYCLE,
    CONF_MIN_PULSE,
    CONF_PREHEAT,
    CONF_KP,
    CONF_KI,
    CONF_HYSTERESIS,
    CONF_MIN_ON,
    CONF_MIN_OFF,
)
ALL_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def zone_input(**overrides: Any) -> dict[str, Any]:
    advanced = overrides.pop("advanced", {})
    return {
        "name": "Stue",
        "heating_type": "floor_concrete",
        "control_mode": "default",
        "sensors": ["sensor.stue"],
        "relays": ["switch.r1"],
        "min_temp": 5,
        "max_temp": 30,
        **overrides,
        "advanced": advanced,
    }


def interval(**overrides: Any) -> dict[str, Any]:
    return {
        "enabled": True,
        "start": "16:00:00",
        "end": "05:00:00",
        "temperature": 22,
        "days": ALL_DAYS,
        **overrides,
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


async def submit_zone_and_schedule(hass, flow_id, schedule=None, **overrides):
    result = await submit_zone(hass, flow_id, **overrides)
    if result["type"] is not FlowResultType.FORM or result["step_id"] != "schedule":
        return result
    return await hass.config_entries.subentries.async_configure(flow_id, schedule or {})


def suggested(schema) -> dict[str, Any]:
    return {
        str(key): (key.description or {}).get("suggested_value")
        for key in schema.schema
    }


def defaults(schema) -> dict[str, Any]:
    return {
        str(key): key.default()
        for key in schema.schema
        if key.default is not vol.UNDEFINED
    }


def section_schema(result, name):
    (key,) = [k for k in result["data_schema"].schema if k == name]
    return result["data_schema"].schema[key].schema


async def run_system_flow(hass, heating_type, **steps):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Anlæg", CONF_SYSTEM_HEATING_TYPE: heating_type}
    )
    seen = ["user"]
    while result["type"] is FlowResultType.FORM:
        step = result["step_id"]
        assert not result["errors"], (step, result["errors"])
        seen.append(step)
        user_input = steps.get(step, SAFETY if step == "safety" else {})
        with patch(
            "custom_components.zone_heating_control.async_setup_entry",
            return_value=True,
        ):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], user_input
            )
    return seen, result


async def test_system_flow_asks_heating_type_first(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert _field_names(result["data_schema"]) == {"name", CONF_SYSTEM_HEATING_TYPE}
    (type_key,) = [
        k for k in result["data_schema"].schema if k == CONF_SYSTEM_HEATING_TYPE
    ]
    type_selector = result["data_schema"].schema[type_key]
    assert type_selector.config["options"] == [
        "floor_concrete",
        "floor_light",
        "radiator",
        "electric",
        "mix",
    ]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Gulvvarme", CONF_SYSTEM_HEATING_TYPE: "radiator"}
    )
    assert result["step_id"] == "valves"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACTUATOR: "no"}
    )
    assert result["step_id"] == "control"
    assert defaults(result["data_schema"])[CONF_DEFAULT_MODE] == "advanced"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEFAULT_MODE: "simple"}
    )
    assert result["step_id"] == "pump"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"has_pump": True}
    )
    assert result["step_id"] == "pump_settings"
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
        CONF_SYSTEM_HEATING_TYPE: "radiator",
        CONF_ACTUATOR: "no",
        CONF_DEFAULT_MODE: "simple",
        CONF_PUMP: "switch.pump",
        CONF_PUMP_START_DELAY: 4,
        CONF_PUMP_RUN_ON: 6,
        CONF_USE_WATCHDOG: True,
        CONF_FALLBACK_SHARE: 30,
        CONF_HEARTBEAT_TIMEOUT: 15,
        CONF_FROST_TEMP: 6,
    }
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.version == 2
    settings = SystemSettings.from_entry(entry)
    assert settings.pump_switch == "switch.pump"
    assert settings.frost_temp == 6.0
    assert settings.system_heating_type == "radiator"
    assert settings.default_mode == "simple"


async def test_electric_skips_valves_and_pump(hass):
    seen, result = await run_system_flow(hass, "electric")
    assert seen == ["user", "control", "safety"]
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ACTUATOR] == "nc"
    assert result["data"][CONF_PUMP] is None
    assert result["data"][CONF_DEFAULT_MODE] == "advanced"


async def test_flow_without_pump_skips_pump_settings(hass):
    seen, result = await run_system_flow(hass, "floor_concrete")
    assert seen == ["user", "valves", "control", "pump", "safety"]
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ACTUATOR] == "nc"
    assert result["data"][CONF_PUMP] is None
    assert result["data"][CONF_FROST_TEMP] is None
    assert result["data"][CONF_PUMP_START_DELAY] == 3
    assert "has_pump" not in result["data"]


async def test_control_step_advice_matches_type(hass):
    advice = {}
    for heating_type in (
        "floor_concrete",
        "floor_light",
        "radiator",
        "electric",
        "mix",
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"name": "X", CONF_SYSTEM_HEATING_TYPE: heating_type}
        )
        if result["step_id"] == "valves":
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_ACTUATOR: "nc"}
            )
        assert result["step_id"] == "control"
        advice[heating_type] = result["description_placeholders"]["advice"]
        hass.config_entries.flow.async_abort(result["flow_id"])

    strings = _strings()["exceptions"]
    assert advice == {key: strings[f"advice_{key}"]["message"] for key in advice}
    assert "recommended" in advice["floor_concrete"]
    assert "Simple" in advice["radiator"]
    assert len(set(advice.values())) == 5

    hass.config.language = "da"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "X", CONF_SYSTEM_HEATING_TYPE: "electric"}
    )
    assert (
        result["description_placeholders"]["advice"]
        == _strings("da")["exceptions"]["advice_electric"]["message"]
    )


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
        system_heating_type="floor_light",
        default_control_mode="advanced",
    )
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        assert defaults(result["data_schema"])[CONF_SYSTEM_HEATING_TYPE] == (
            "floor_light"
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SYSTEM_HEATING_TYPE: "radiator"}
        )
        assert result["step_id"] == "valves"
        assert defaults(result["data_schema"])[CONF_ACTUATOR] == "nc"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ACTUATOR: "no"}
        )
        assert result["step_id"] == "control"
        assert defaults(result["data_schema"])[CONF_DEFAULT_MODE] == "advanced"
        assert "Simple" in result["description_placeholders"]["advice"]
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_DEFAULT_MODE: "simple"}
        )
        assert result["step_id"] == "pump"
        assert defaults(result["data_schema"])["has_pump"] is True
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"has_pump": True}
        )
        assert result["step_id"] == "pump_settings"
        assert suggested(result["data_schema"])[CONF_PUMP] == "switch.pump"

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
        CONF_SYSTEM_HEATING_TYPE: "radiator",
        CONF_ACTUATOR: "no",
        CONF_DEFAULT_MODE: "simple",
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
    assert settings.system_heating_type == "radiator"
    assert settings.default_mode == "simple"


async def test_options_flow_electric_with_only_electric_zones_keeps_stored(hass):
    entry = make_entry(
        hass,
        [zone_data(heating_type="electric")],
        pump_switch="switch.pump",
        actuator_type="no",
    )
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SYSTEM_HEATING_TYPE: "electric"}
        )
        assert result["step_id"] == "control"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_DEFAULT_MODE: "advanced"}
        )
        assert result["step_id"] == "safety"
        await hass.config_entries.options.async_configure(result["flow_id"], SAFETY)
    assert entry.options[CONF_PUMP] == "switch.pump"
    assert entry.options[CONF_ACTUATOR] == "no"


async def test_options_flow_electric_with_a_water_zone_asks_for_valves_and_pump(
    hass,
):
    entry = make_entry(
        hass,
        [zone_data(), zone_data("Garage", ("switch.g",), heating_type="electric")],
        pump_switch="switch.pump",
        actuator_type="no",
    )
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SYSTEM_HEATING_TYPE: "electric"}
        )
        assert result["step_id"] == "valves"
        assert defaults(result["data_schema"])[CONF_ACTUATOR] == "no"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ACTUATOR: "no"}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_DEFAULT_MODE: "simple"}
        )
        assert result["step_id"] == "pump"
        assert defaults(result["data_schema"])["has_pump"] is True
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"has_pump": True}
        )
        assert result["step_id"] == "pump_settings"
        assert suggested(result["data_schema"])[CONF_PUMP] == "switch.pump"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_PUMP: "switch.pump", CONF_PUMP_START_DELAY: 3, CONF_PUMP_RUN_ON: 5},
        )
        await hass.config_entries.options.async_configure(result["flow_id"], SAFETY)
    assert entry.options[CONF_SYSTEM_HEATING_TYPE] == "electric"
    assert entry.options[CONF_ACTUATOR] == "no"
    assert entry.options[CONF_PUMP] == "switch.pump"


async def test_water_zone_under_electric_system_stores_a_valve_type(hass):
    entry = make_entry(hass, [], system_heating_type="electric", actuator_type=None)
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await start_zone_flow(hass, entry)
        result = await submit_zone_and_schedule(
            hass, result["flow_id"], heating_type="radiator"
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_ACTUATOR] == "nc"
    assert SystemSettings.from_entry(entry).actuator == "nc"


async def test_options_flow_can_remove_the_pump(hass):
    entry = make_entry(hass, [], pump_switch="switch.pump")
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SYSTEM_HEATING_TYPE: "mix"}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_ACTUATOR: "nc"}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_DEFAULT_MODE: "advanced"}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"has_pump": False}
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

    result = await submit_zone_and_schedule(
        hass,
        result["flow_id"],
        relays=["switch.r1", "switch.r2"],
        sensors=["sensor.a", "sensor.b"],
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Stue"
    assert result["data"]["relays"] == ["switch.r1", "switch.r2"]
    assert result["data"]["sensors"] == ["sensor.a", "sensor.b"]
    (subentry,) = entry.subentries.values()
    assert subentry.title == "Stue"
    assert subentry.subentry_type == "zone"


async def test_zone_heating_type_defaults_to_the_system_type(hass):
    entry = make_entry(hass, [], system_heating_type="radiator")
    result = await start_zone_flow(hass, entry)
    found = defaults(result["data_schema"])
    assert found[CONF_HEATING_TYPE] == "radiator"
    assert found[CONF_CONTROL_MODE] == "default"

    entry = make_entry(hass, [], entry_id="mix", system_heating_type="mix")
    result = await start_zone_flow(hass, entry)
    assert defaults(result["data_schema"])[CONF_HEATING_TYPE] == "floor_concrete"


def _expected_table_rows(language: str) -> list[str]:
    texts = _strings(language)
    names = texts["selector"]["heating_type"]["options"]
    separator = "," if language == "da" else "."

    def number(value: float, unit: str = "") -> str:
        text = f"{value:g}".replace(".", separator)
        return f"{text} {unit}" if unit else text

    return [
        "| "
        + " | ".join(
            (
                names[key],
                number(preset.cycle_min, "min"),
                number(preset.min_pulse_min, "min"),
                number(preset.preheat_min, "min"),
                number(preset.kp),
                number(preset.ki),
                number(preset.hysteresis, "°C"),
            )
        )
        + " |"
        for key, preset in PRESETS.items()
    ]


def test_zone_form_descriptions_hold_the_defaults_table():
    for language in ("en", "da"):
        steps = _strings(language)["config_subentries"]["zone"]["step"]
        for step in ("user", "reconfigure"):
            lines = steps[step]["description"].splitlines()
            table = [line for line in lines if line.startswith("|")]
            assert table[1].startswith("|---"), (language, step)
            assert table[2:] == _expected_table_rows(language), (language, step)
            simple_only = "Simple mode only" if language == "en" else "kun Simpel"
            assert simple_only in table[0], (language, step)


async def test_zone_form_needs_no_placeholders(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    assert not result.get("description_placeholders")


async def test_zone_flow_two_steps_with_schedule(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], control_mode="simple")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "schedule"
    assert _field_names(result["data_schema"]) == {
        "interval_1",
        "interval_2",
        "interval_3",
    }
    inner = section_schema(result, "interval_1")
    assert _field_names(inner) == {"enabled", "start", "end", "temperature", "days"}
    inner_defaults = defaults(inner)
    assert inner_defaults["enabled"] is False
    assert inner_defaults["days"] == ALL_DAYS
    serialized = voluptuous_serialize.convert(
        result["data_schema"], custom_serializer=cv.custom_serializer
    )
    days_field = next(
        field for field in serialized[0]["schema"] if field["name"] == "days"
    )
    assert days_field["selector"]["select"]["multiple"] is True

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "interval_1": interval(),
            "interval_2": interval(enabled=False),
            "interval_3": interval(
                start="07:00:00", end="09:30:00", temperature=21.5, days=["sat", "sun"]
            ),
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_CONTROL_MODE] == "simple"
    assert data[CONF_INTERVALS] == [
        {
            "start": "16:00",
            "end": "05:00",
            "temperature": 22,
            "days": [0, 1, 2, 3, 4, 5, 6],
        },
        {"start": "07:00", "end": "09:30", "temperature": 21.5, "days": [5, 6]},
    ]
    (subentry,) = entry.subentries.values()
    config = ZoneConfig.from_subentry(subentry.subentry_id, subentry.data)
    assert len(config.intervals) == 2
    assert config.mode == "simple"


async def test_sections_carry_no_default_so_their_fields_prefill(hass):
    entry = make_entry(
        hass,
        [
            zone_data(
                subentry_id="a",
                cycle_minutes=25,
                intervals=[
                    {
                        "start": "16:00",
                        "end": "05:00",
                        "temperature": 22.0,
                        "days": [5, 6],
                    }
                ],
            )
        ],
    )
    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    serialized = voluptuous_serialize.convert(
        result["data_schema"], custom_serializer=cv.custom_serializer
    )
    (advanced,) = [f for f in serialized if f["name"] == "advanced"]
    assert "default" not in advanced
    cycle = next(f for f in advanced["schema"] if f["name"] == CONF_CYCLE)
    assert cycle["description"] == {"suggested_value": 25}

    result = await submit_zone(hass, result["flow_id"], advanced={CONF_CYCLE: 25})
    assert result["step_id"] == "schedule"
    serialized = voluptuous_serialize.convert(
        result["data_schema"], custom_serializer=cv.custom_serializer
    )
    assert [f["name"] for f in serialized] == ["interval_1", "interval_2", "interval_3"]
    for field in serialized:
        assert "default" not in field, field["name"]
    first = {f["name"]: f.get("default") for f in serialized[0]["schema"]}
    assert first == {
        "enabled": True,
        "start": "16:00:00",
        "end": "05:00:00",
        "temperature": 22.0,
        "days": ["sat", "sun"],
    }
    third = {f["name"]: f.get("default") for f in serialized[2]["schema"]}
    assert third["enabled"] is False
    assert third["start"] == "22:00:00"
    assert third["days"] == ALL_DAYS


async def test_schedule_skipped_by_submit(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"])
    assert result["step_id"] == "schedule"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_INTERVALS] == []


async def test_schedule_overlap_rejected_with_day(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"])
    flow_id = result["flow_id"]
    result = await hass.config_entries.subentries.async_configure(
        flow_id,
        {
            "interval_1": interval(enabled=False),
            "interval_2": interval(start="20:00:00", end="23:00:00", days=["mon"]),
            "interval_3": interval(start="22:00:00", end="06:00:00", days=["mon"]),
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "schedule"
    assert result["errors"] == {"interval_3": "overlap"}
    assert result["description_placeholders"]["day"] == "Monday"

    hass.config.language = "da"
    result = await hass.config_entries.subentries.async_configure(
        flow_id,
        {
            "interval_1": interval(start="20:00:00", end="23:00:00", days=["wed"]),
            "interval_2": interval(start="22:00:00", end="06:00:00", days=["wed"]),
        },
    )
    assert result["errors"] == {"interval_2": "overlap"}
    assert result["description_placeholders"]["day"] == "onsdag"
    assert not entry.subentries


async def test_schedule_errors_land_on_their_interval(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], min_temp=10, max_temp=25)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "interval_1": interval(start="06:00:00", end="06:00:00"),
            "interval_2": {
                "enabled": True,
                "start": "10:00:00",
                "end": "11:00:00",
                "temperature": 20,
                "days": [],
            },
            "interval_3": interval(start="12:00:00", end="13:00:00", temperature=26),
        },
    )
    assert result["errors"] == {
        "interval_1": "same_start_end",
        "interval_2": "no_days",
        "interval_3": "temp_out_of_range",
    }


async def test_relay_in_two_zones_is_rejected(hass):
    entry = make_entry(hass, [zone_data(name="A", relays=("switch.r1",))])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], name="B")
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_RELAYS: "relay_in_use"}
    assert len(entry.subentries) == 1

    result = await submit_zone_and_schedule(
        hass, result["flow_id"], name="B", relays=["switch.r2"]
    )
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
    assert defaults(result["data_schema"])["relays"] == ["switch.r1", "switch.r2"]

    result = await submit_zone(
        hass,
        result["flow_id"],
        name="A2",
        relays=["switch.r1", "switch.r2", "switch.r4"],
    )
    assert result["step_id"] == "schedule"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    updated = entry.subentries["a"]
    assert updated.title == "A2"
    assert updated.data["relays"] == ["switch.r1", "switch.r2", "switch.r4"]

    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    result = await submit_zone(hass, result["flow_id"], relays=["switch.r3"])
    assert result["errors"] == {CONF_RELAYS: "relay_in_use"}


async def test_reconfigure_prefills_effective_values(hass):
    entry = make_entry(
        hass,
        [
            zone_data(
                subentry_id="a",
                heating_type="radiator",
                control_mode="simple",
                cycle_minutes=25,
                kp=33,
                intervals=[
                    {
                        "start": "16:00",
                        "end": "05:00",
                        "temperature": 22.0,
                        "days": [0, 1, 2, 3, 4, 5, 6],
                    },
                    {
                        "start": "07:00",
                        "end": "08:00",
                        "temperature": 20.5,
                        "days": [5, 6],
                    },
                ],
            )
        ],
    )
    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    assert defaults(result["data_schema"])[CONF_CONTROL_MODE] == "simple"
    values = suggested(section_schema(result, "advanced"))
    assert values == {
        CONF_CYCLE: 25,
        CONF_MIN_PULSE: 3,
        CONF_PREHEAT: 20,
        CONF_KP: 33,
        CONF_KI: 15.0,
        CONF_HYSTERESIS: 0.5,
        CONF_MIN_ON: 3,
        CONF_MIN_OFF: 3,
    }

    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced=values
    )
    assert result["step_id"] == "schedule"
    first = defaults(section_schema(result, "interval_1"))
    assert first == {
        "enabled": True,
        "start": "16:00:00",
        "end": "05:00:00",
        "temperature": 22.0,
        "days": ALL_DAYS,
    }
    second = defaults(section_schema(result, "interval_2"))
    assert second["enabled"] is True
    assert (second["start"], second["end"], second["days"]) == (
        "07:00:00",
        "08:00:00",
        ["sat", "sun"],
    )
    assert defaults(section_schema(result, "interval_3"))["enabled"] is False

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "interval_1": interval(start="16:00:00", end="05:00:00", temperature=22.0),
            "interval_2": interval(enabled=False),
        },
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries["a"].data[CONF_INTERVALS] == [
        {
            "start": "16:00",
            "end": "05:00",
            "temperature": 22.0,
            "days": [0, 1, 2, 3, 4, 5, 6],
        },
    ]


async def test_value_equal_to_preset_stored_blank(hass):
    entry = make_entry(hass, [zone_data(subentry_id="a", cycle_minutes=25)])
    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    values = suggested(section_schema(result, "advanced"))
    assert values[CONF_CYCLE] == 25
    assert values[CONF_MIN_PULSE] == 5

    result = await submit_zone(
        hass,
        result["flow_id"],
        advanced={**values, CONF_CYCLE: 30, CONF_KP: 45},
    )
    await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    data = entry.subentries["a"].data
    assert data[CONF_CYCLE] is None
    assert data[CONF_KP] == 45
    for key in (
        CONF_MIN_PULSE,
        CONF_PREHEAT,
        CONF_KI,
        CONF_HYSTERESIS,
        CONF_MIN_ON,
        CONF_MIN_OFF,
    ):
        assert data[key] is None, key

    result = await start_zone_flow(hass, entry, "reconfigure", "a")
    values = suggested(section_schema(result, "advanced"))
    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced=values
    )
    await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    data = entry.subentries["a"].data
    assert data[CONF_HEATING_TYPE] == "radiator"
    assert data[CONF_CYCLE] is None
    assert data[CONF_MIN_PULSE] is None
    assert data[CONF_KP] == 45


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
    assert result["errors"] == {"advanced": "pulse_too_long"}

    result = await submit_zone(
        hass, result["flow_id"], advanced={CONF_CYCLE: 10, CONF_MIN_PULSE: 4}
    )
    assert result["step_id"] == "schedule"


async def test_pulse_check_uses_preset_for_blank_fields(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced={CONF_MIN_PULSE: 8}
    )
    assert result["errors"] == {"advanced": "pulse_too_long"}
    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced={CONF_CYCLE: 20}
    )
    assert result["step_id"] == "schedule"


async def test_min_on_too_long_rejected(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone(hass, result["flow_id"], advanced={CONF_MIN_ON: 30})
    assert result["errors"] == {"advanced": "min_on_too_long"}
    result = await submit_zone(
        hass, result["flow_id"], advanced={CONF_CYCLE: 20, CONF_MIN_OFF: 20}
    )
    assert result["errors"] == {"advanced": "min_on_too_long"}
    result = await submit_zone(
        hass, result["flow_id"], heating_type="radiator", advanced={CONF_MIN_ON: 14}
    )
    assert result["step_id"] == "schedule"


async def test_blank_advanced_fields_store_none(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone_and_schedule(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    for key in ADVANCED:
        assert data[key] is None
    assert "advanced" not in data


async def test_filled_advanced_fields_are_stored_flat(hass):
    entry = make_entry(hass, [])
    result = await start_zone_flow(hass, entry)
    result = await submit_zone_and_schedule(
        hass,
        result["flow_id"],
        advanced={
            CONF_CYCLE: 40,
            CONF_MIN_PULSE: 6,
            CONF_PREHEAT: 90,
            CONF_KP: 35,
            CONF_KI: 3,
            CONF_HYSTERESIS: 0.4,
            CONF_MIN_ON: 7,
            CONF_MIN_OFF: 8,
        },
    )
    data = result["data"]
    assert (data[CONF_CYCLE], data[CONF_MIN_PULSE], data[CONF_PREHEAT]) == (40, 6, 90)
    assert (data[CONF_KP], data[CONF_KI]) == (35, 3)
    assert (data[CONF_HYSTERESIS], data[CONF_MIN_ON], data[CONF_MIN_OFF]) == (0.4, 7, 8)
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
    result = await submit_zone_and_schedule(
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


def _strings(language: str = "en") -> dict[str, Any]:
    package = Path(__file__).parent.parent / "custom_components/zone_heating_control"
    path = package / (
        "strings.json" if language == "en" else f"translations/{language}.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


async def test_every_form_field_has_a_label_and_description(hass):
    strings = _strings()

    def check(step_strings, schema):
        assert step_strings["title"] and step_strings["description"]
        for key, value in schema.schema.items():
            name = str(key)
            if isinstance(value, section):
                section_strings = step_strings["sections"][name]
                assert section_strings["name"], name
                inner = _field_names(value.schema)
                assert inner == set(section_strings["data"]), name
                assert inner == set(section_strings["data_description"]), name
                continue
            assert name in step_strings["data"], name
            assert name in step_strings["data_description"], name

    async def walk(flow_manager, flow, step_strings, answers):
        checked = []
        while flow["type"] is FlowResultType.FORM:
            assert not flow["errors"], (flow["step_id"], flow["errors"])
            check(step_strings[flow["step_id"]], flow["data_schema"])
            checked.append(flow["step_id"])
            flow = await flow_manager.async_configure(
                flow["flow_id"], answers.get(flow["step_id"], {})
            )
        return checked

    pump_answers = {
        "pump": {"has_pump": True},
        "pump_settings": {
            CONF_PUMP: "switch.p",
            CONF_PUMP_START_DELAY: 1,
            CONF_PUMP_RUN_ON: 1,
        },
        "safety": SAFETY,
    }
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        checked = await walk(
            hass.config_entries.flow,
            flow,
            strings["config"]["step"],
            {
                "user": {"name": "X", CONF_SYSTEM_HEATING_TYPE: "mix"},
                **pump_answers,
            },
        )
        assert checked == [
            "user",
            "valves",
            "control",
            "pump",
            "pump_settings",
            "safety",
        ]

        entry = make_entry(hass, [])
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        checked = await walk(
            hass.config_entries.options,
            flow,
            strings["options"]["step"],
            pump_answers,
        )
        assert checked == [
            "init",
            "valves",
            "control",
            "pump",
            "pump_settings",
            "safety",
        ]

    zone_steps = strings["config_subentries"]["zone"]["step"]
    for source in ("user", "reconfigure"):
        entry = make_entry(hass, [zone_data(subentry_id="z")], entry_id=f"e_{source}")
        flow = await start_zone_flow(hass, entry, source, "z")
        checked = await walk(
            hass.config_entries.subentries,
            flow,
            zone_steps,
            {
                source: zone_input(
                    relays=["switch.stue" if source == "reconfigure" else "switch.r9"]
                )
            },
        )
        assert checked == [source, "schedule"]


async def test_options_flow_rejects_a_pump_that_is_a_zone_relay(hass):
    entry = make_entry(hass, [zone_data(relays=("switch.r1",))])
    with patch(
        "custom_components.zone_heating_control.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        for answer in (
            {CONF_SYSTEM_HEATING_TYPE: "mix"},
            {CONF_ACTUATOR: "nc"},
            {CONF_DEFAULT_MODE: "advanced"},
            {"has_pump": True},
        ):
            result = await hass.config_entries.options.async_configure(
                result["flow_id"], answer
            )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_PUMP: "switch.r1", CONF_PUMP_START_DELAY: 3, CONF_PUMP_RUN_ON: 5},
        )
        assert result["step_id"] == "pump_settings"
        assert result["errors"] == {CONF_PUMP: "pump_is_zone_relay"}

        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_PUMP: "switch.pump", CONF_PUMP_START_DELAY: 3, CONF_PUMP_RUN_ON: 5},
        )
        assert result["step_id"] == "safety"
