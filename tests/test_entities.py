"""Entities: one device per zone under the system device."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.climate import ClimateEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.zone_heating_control import climate
from custom_components.zone_heating_control import sensor as sensor_module
from custom_components.zone_heating_control.climate import temperature_api
from custom_components.zone_heating_control.const import DOMAIN
from custom_components.zone_heating_control.sensor import ZoneStatusText

from .common import (
    MAC,
    SYSTEM_ENTRY_ID,
    add_shelly_switch,
    make_entry,
    set_temp,
    zone_data,
)

SYSTEM_ENTITIES = (
    "switch.gulvvarme_heating_season",
    "switch.gulvvarme_test_mode_relays_not_switched",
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
        "binary_sensor.stue_loop_open",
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
    loop_open = entities.async_get("binary_sensor.stue_loop_open")
    assert loop_open.config_subentry_id == "stue"
    assert loop_open.unique_id == "stue_loop_open"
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
    assert "setback_active" not in state.attributes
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


async def test_card_idle_in_test_mode(hass, make_system):
    await setup_stue(make_system, hass, watch_only=True)
    state = hass.states.get("climate.stue")
    assert state.state == "heat"
    assert state.attributes["hvac_action"] == "idle"
    assert state.attributes["share"] == 40.0


async def test_card_off_stays_off_in_test_mode(hass, make_system):
    await setup_stue(make_system, hass, watch_only=True)
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    assert hass.states.get("climate.stue").attributes["hvac_action"] == "off"


async def test_test_mode_attribute(hass, make_system):
    _, system = await setup_stue(make_system, hass, watch_only=True)
    assert hass.states.get("climate.stue").attributes["test_mode"] is True
    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    state = hass.states.get("climate.stue")
    assert state.attributes["test_mode"] is False
    assert state.attributes["hvac_action"] == "heating"


async def test_card_follows_test_mode_turned_on(hass, make_system):
    _, system = await setup_stue(make_system, hass)
    state = hass.states.get("climate.stue")
    assert state.attributes["test_mode"] is False
    assert state.attributes["hvac_action"] == "heating"
    await system.async_set_watch_only(True)
    await hass.async_block_till_done()
    state = hass.states.get("climate.stue")
    assert state.attributes["test_mode"] is True
    assert state.attributes["hvac_action"] == "idle"


async def test_watch_only_switch_keeps_entity_id_with_new_name(hass, make_system):
    entities = er.async_get(hass)
    old = entities.async_get_or_create(
        "switch",
        DOMAIN,
        f"{SYSTEM_ENTRY_ID}_watch_only",
        suggested_object_id="gulvvarme_kun_overvagning",
    )
    assert old.entity_id == "switch.gulvvarme_kun_overvagning"
    await setup_stue(make_system, hass)
    state = hass.states.get("switch.gulvvarme_kun_overvagning")
    assert state is not None
    assert state.attributes["friendly_name"] == (
        "Gulvvarme Test mode (relays not switched)"
    )
    assert (
        entities.async_get(old.entity_id).unique_id == f"{SYSTEM_ENTRY_ID}_watch_only"
    )


async def test_no_via_device_deprecation(hass, make_system, caplog):
    caplog.set_level("DEBUG")
    await setup_stue(make_system, hass)
    frame_logs = [r for r in caplog.records if r.name == "homeassistant.helpers.frame"]
    assert not frame_logs
    assert "via_device" not in caplog.text.replace("via_device_id", "")
    devices = dr.async_get(hass)
    system_device = devices.async_get_device({(DOMAIN, SYSTEM_ENTRY_ID)})
    zone_device = devices.async_get_device({(DOMAIN, "stue")})
    assert zone_device.via_device_id == system_device.id
    zone_entity = next(e for e in hass.data["entity_components"]["climate"].entities)
    assert "via_device" not in zone_entity.device_info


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


ACTUATOR_EN = (
    "The valve heads on Garage 2 and Garage 1 draw no power even though the relays "
    "are on. Check the wiring or the valve heads."
)
SENSOR_EN = (
    "No temperature reading for 10 minutes. The room runs the fallback share until "
    "a reading returns."
)


def problem(hass):
    return hass.states.get("binary_sensor.stue_problem")


async def raise_problems(hass, system, problems):
    zone = system.zones["stue"]
    zone.problems.update(problems)
    zone._notify()
    await hass.async_block_till_done()


async def explain(hass, make_system, language, problems, names=None):
    hass.config.language = language
    _, system = await setup_stue(make_system, hass)
    for entity_id, name in {"switch.stue": "Stue relay", **(names or {})}.items():
        hass.states.async_set(entity_id, "on", {"friendly_name": name})
    await hass.async_block_till_done()
    await raise_problems(hass, system, problems)
    return problem(hass).attributes["message"]


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", ACTUATOR_EN),
        (
            "da",
            (
                "Ventilmotorerne på Garage 2 og Garage 1 trækker ingen strøm, selvom "
                "relæerne er tændt. Tjek ledningerne eller ventilmotorerne."
            ),
        ),
    ],
)
async def test_problem_message_uses_the_plural_for_several_actuator_relays(
    hass, make_system, language, expected
):
    names = {"switch.garage_garage_2": "Garage 2", "switch.garage_1": "Garage 1"}
    message = await explain(
        hass,
        make_system,
        language,
        {"actuator": ["switch.garage_garage_2", "switch.garage_1"]},
        names,
    )
    assert message == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            (
                "The valve head on Stue relay draws no power even though the relay is "
                "on. Check the wiring or the valve head."
            ),
        ),
        (
            "da",
            (
                "Ventilmotoren på Stue relay trækker ingen strøm, selvom relæet er "
                "tændt. Tjek ledningerne eller ventilmotoren."
            ),
        ),
    ],
)
async def test_problem_message_uses_the_singular_for_one_actuator_relay(
    hass, make_system, language, expected
):
    message = await explain(hass, make_system, language, {"actuator": ["switch.stue"]})
    assert message == expected


async def test_problem_message_is_english_for_an_unsupported_language(
    hass, make_system
):
    message = await explain(
        hass,
        make_system,
        "sv",
        {"relay": ["switch.stue"], "sensor": []},
    )
    assert message == (
        "Stue relay can't be reached in Home Assistant. Check that the device is "
        f"online. {SENSOR_EN}"
    )


async def test_problem_message_without_problems_is_english_for_an_unsupported_language(
    hass, make_system
):
    hass.config.language = "sv"
    await setup_stue(make_system, hass)
    assert problem(hass).attributes["message"] == "No problems"


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            (
                "Stue relay can't be reached in Home Assistant. Check that the "
                "device is online."
            ),
        ),
        (
            "da",
            "Stue relay kan ikke nås i Home Assistant. Tjek at enheden er online.",
        ),
    ],
)
async def test_problem_message_for_an_unreachable_relay(
    hass, make_system, language, expected
):
    hass.config.language = language
    await setup_stue(make_system, hass)
    hass.states.async_set("switch.stue", "unavailable", {"friendly_name": "Stue relay"})
    await hass.async_block_till_done()
    assert problem(hass).attributes["message"] == expected


async def test_problem_message_falls_back_to_the_entity_id(hass, make_system):
    _, system = await setup_stue(make_system, hass)
    await raise_problems(hass, system, {"relay": ["switch.stue", "switch.gone"]})
    assert problem(hass).attributes["message"] == (
        "switch.stue and switch.gone can't be reached in Home Assistant. "
        "Check that the device is online."
    )


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", SENSOR_EN),
        (
            "da",
            (
                "Ingen temperaturmåling i 10 minutter. Rummet kører med "
                "nødvarmeandelen, indtil der kommer en måling igen."
            ),
        ),
    ],
)
async def test_problem_message_for_a_lost_sensor(hass, make_system, language, expected):
    assert await explain(hass, make_system, language, {"sensor": []}) == expected


async def test_problem_message_joins_several_problems(hass, make_system):
    message = await explain(
        hass,
        make_system,
        "en",
        {"sensor": [], "relay": ["switch.stue"]},
    )
    assert message == (
        "Stue relay can't be reached in Home Assistant. Check that the device is "
        f"online. {SENSOR_EN}"
    )


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "No problems"), ("da", "Ingen problemer")],
)
async def test_problem_message_when_nothing_is_wrong(
    hass, make_system, language, expected
):
    hass.config.language = language
    await setup_stue(make_system, hass)
    assert problem(hass).state == "off"
    assert problem(hass).attributes["message"] == expected


def status(hass):
    return hass.states.get("sensor.stue_status")


async def test_timestamp_sensor_is_diagnostic(hass, make_system):
    await setup_stue(make_system, hass)
    entities = er.async_get(hass)
    time_entry = entities.async_get("sensor.stue_next_change_time")
    assert time_entry.unique_id == "stue_next_change"
    assert time_entry.entity_category is EntityCategory.DIAGNOSTIC
    assert entities.async_get("sensor.stue_status").entity_category is None


async def test_timestamp_sensor_becomes_diagnostic_when_already_registered(
    hass, make_system
):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    entry = make_entry(hass, [zone_data(subentry_id="stue")], use_watchdog=False)
    entities = er.async_get(hass)
    old = entities.async_get_or_create(
        "sensor",
        DOMAIN,
        "stue_next_change",
        config_entry=entry,
        config_subentry_id="stue",
        suggested_object_id="stue_naeste_skift",
    )
    assert old.entity_category is None

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert (
        entities.async_get("sensor.stue_naeste_skift").entity_category
        is EntityCategory.DIAGNOSTIC
    )


async def test_existing_ids_kept_after_rename(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    entry = make_entry(hass, [zone_data(subentry_id="stue")], use_watchdog=False)
    entities = er.async_get(hass)
    for unique_id, object_id in (
        ("stue_schedule_text", "stue_tidsplan"),
        ("stue_next_change", "stue_naeste_skift"),
    ):
        entities.async_get_or_create(
            "sensor",
            DOMAIN,
            unique_id,
            config_entry=entry,
            config_subentry_id="stue",
            suggested_object_id=object_id,
        )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.stue_tidsplan").state == "Nothing scheduled"
    assert hass.states.get("sensor.stue_naeste_skift").state == "unknown"
    assert entities.async_get_entity_id("sensor", DOMAIN, "stue_schedule_text") == (
        "sensor.stue_tidsplan"
    )
    assert entities.async_get_entity_id("sensor", DOMAIN, "stue_next_change") == (
        "sensor.stue_naeste_skift"
    )
    assert hass.states.get("sensor.stue_next_change") is None
    assert hass.states.get("sensor.stue_next_change_time") is None


@pytest.mark.parametrize(
    ("language", "problems", "expected"),
    [
        (
            "en",
            {"actuator": ["switch.stue", "switch.kok"]},
            (
                "The valve heads on Stue relay and Kok relay draw no power even though "
                "the relays are on. Check the wiring or the valve heads."
            ),
        ),
        (
            "da",
            {"actuator": ["switch.stue", "switch.kok"]},
            (
                "Ventilmotorerne på Stue relay og Kok relay trækker ingen strøm, selvom "
                "relæerne er tændt. Tjek ledningerne eller ventilmotorerne."
            ),
        ),
        (
            "en",
            {"relay": ["switch.stue"]},
            (
                "Stue relay can't be reached in Home Assistant. Check that the device "
                "is online."
            ),
        ),
        (
            "da",
            {"relay": ["switch.stue"]},
            "Stue relay kan ikke nås i Home Assistant. Tjek at enheden er online.",
        ),
        ("en", {"sensor": []}, SENSOR_EN),
        ("en", {}, "No problems"),
        ("da", {}, "Ingen problemer"),
    ],
)
async def test_status_matches_problem_message(
    hass, make_system, language, problems, expected
):
    hass.config.language = language
    _, system = await setup_stue(make_system, hass)
    hass.states.async_set("switch.stue", "on", {"friendly_name": "Stue relay"})
    hass.states.async_set("switch.kok", "on", {"friendly_name": "Kok relay"})
    await hass.async_block_till_done()
    await raise_problems(hass, system, problems)
    assert status(hass).state == expected
    assert status(hass).attributes["message"] == expected
    assert status(hass).attributes["message"] == problem(hass).attributes["message"]


async def test_status_truncates_at_255(hass, make_system):
    _, system = await setup_stue(make_system, hass)
    names = {f"switch.long_{n}": f"Relay {'x' * 30} {n}" for n in range(12)}
    for entity_id, name in names.items():
        hass.states.async_set(entity_id, "on", {"friendly_name": name})
    await hass.async_block_till_done()
    await raise_problems(hass, system, {"relay": list(names)})
    full = problem(hass).attributes["message"]
    assert len(full) > 255
    assert len(status(hass).state) == 255
    assert status(hass).state == full[:254] + "…"
    assert status(hass).attributes["message"] == full


async def test_status_keeps_a_message_of_exactly_255(hass, make_system):
    _, system = await setup_stue(make_system, hass)
    base = (
        "{names} can't be reached in Home Assistant. Check that the device is online."
    )
    overhead = len(base.format(names=""))
    name = "x" * (255 - overhead)
    hass.states.async_set("switch.stue", "on", {"friendly_name": name})
    await hass.async_block_till_done()
    await raise_problems(hass, system, {"relay": ["switch.stue"]})
    assert len(status(hass).state) == 255
    assert "…" not in status(hass).state


async def test_status_is_none_while_texts_load(hass, make_system):
    _, system = await setup_stue(make_system, hass)
    fresh = ZoneStatusText(system, system.zones["stue"])
    assert fresh.native_value is None
    assert fresh.extra_state_attributes == {"message": None}


async def test_status_waits_for_its_texts_before_listening(
    hass, make_system, monkeypatch
):
    loading = asyncio.Event()
    release = asyncio.Event()
    original = sensor_module.async_texts

    async def slow(hass_, category):
        loading.set()
        await release.wait()
        return await original(hass_, category)

    monkeypatch.setattr(sensor_module, "async_texts", slow)
    task = hass.async_create_task(setup_stue(make_system, hass))
    await loading.wait()
    release.set()
    _, system = await task
    await raise_problems(hass, system, {"sensor": []})
    assert status(hass).state == SENSOR_EN


async def test_loop_open_follows_real_relays(hass, make_system):
    await setup_stue(make_system, hass)
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.state == "off"
    assert state.attributes["device_class"] == "opening"
    hass.states.async_set("switch.stue", "on")
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.stue_loop_open").state == "on"
    hass.states.async_set("switch.stue", "off")
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.stue_loop_open").state == "off"


async def test_loop_open_uses_the_actuator_polarity(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    await make_system([zone_data(subentry_id="stue")], actuator_type="no")
    hass.states.async_set("switch.stue", "on")
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.stue_loop_open").state == "off"
    hass.states.async_set("switch.stue", "off")
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.stue_loop_open").state == "on"


async def test_loop_open_off_in_test_mode(hass, make_system):
    _, system = await setup_stue(make_system, hass, watch_only=True)
    hass.states.async_set("switch.stue", "on")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.state == "off"
    assert state.attributes["test_mode"] is True
    assert state.attributes["open_until"] is None
    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.state == "on"
    assert state.attributes["test_mode"] is False


async def test_loop_open_attributes(hass, make_system, freezer):
    freezer.move_to("2026-12-27 12:00:00+00:00")
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    add_shelly_switch(hass, "switch.stue_2", MAC, 1)
    add_shelly_switch(hass, "switch.stue_3", MAC, 2)
    set_temp(hass, "sensor.stue", 20.0)
    await make_system(
        [
            zone_data(
                subentry_id="stue",
                relays=("switch.stue", "switch.stue_2", "switch.stue_3"),
            )
        ],
        runtime={"watch_only": False},
    )
    hass.states.async_set("switch.stue", "on")
    hass.states.async_set("switch.stue_3", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.attributes["relays"] == {
        "switch.stue": "open",
        "switch.stue_2": "closed",
        "switch.stue_3": "unavailable",
    }
    assert state.attributes["open_until"] == datetime(2026, 12, 27, 12, 12, tzinfo=UTC)
    assert state.attributes["next_opening"] == datetime(
        2026, 12, 27, 12, 30, tzinfo=UTC
    )
    assert state.attributes["test_mode"] is False


async def test_loop_open_any_relay_disagreement_shows_on(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    add_shelly_switch(hass, "switch.stue_2", MAC, 1)
    set_temp(hass, "sensor.stue", 20.0)
    await make_system(
        [zone_data(subentry_id="stue", relays=("switch.stue", "switch.stue_2"))]
    )
    hass.states.async_set("switch.stue", "on")
    hass.states.async_set("switch.stue_2", "off")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.state == "on"
    assert state.attributes["relays"] == {
        "switch.stue": "open",
        "switch.stue_2": "closed",
    }


async def test_loop_open_is_unknown_when_no_relay_reads(hass, make_system):
    await setup_stue(make_system, hass)
    hass.states.async_set("switch.stue", "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.state == "unknown"
    assert state.attributes["relays"] == {"switch.stue": "unavailable"}


async def test_loop_open_has_no_times_for_a_simple_zone(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    await make_system([zone_data(subentry_id="stue", control_mode="simple")])
    hass.states.async_set("switch.stue", "on")
    await hass.async_block_till_done()
    state = hass.states.get("binary_sensor.stue_loop_open")
    assert state.state == "on"
    assert state.attributes["open_until"] is None
    assert state.attributes["next_opening"] is None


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


CPH = ZoneInfo("Europe/Copenhagen")
EVENINGS = [
    {
        "start": "16:00",
        "end": "05:00",
        "temperature": 22.0,
        "days": [0, 1, 2, 3, 4, 5, 6],
    }
]


async def setup_scheduled(make_system, hass, freezer, at, **extra):
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    freezer.move_to(at)
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    return await make_system(
        [zone_data(subentry_id="stue", heating_type="radiator", **extra)]
    )


async def test_card_shows_interval_temperature(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 17, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["temperature"] == 22.0
    assert state.attributes["normal_target"] == 21.0
    assert state.attributes["effective_target"] == 22.0
    assert state.attributes["mode"] == "interval"
    assert state.attributes["active_interval"] == 1
    assert state.attributes["hold_until"] is None
    assert state.attributes["control_mode"] == "advanced"

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 22.5},
        blocking=True,
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["temperature"] == 22.5
    assert state.attributes["normal_target"] == 21.0
    assert state.attributes["mode"] == "hold"
    assert state.attributes["hold_until"] == datetime(2027, 1, 5, 5, 0, tzinfo=CPH)


async def test_card_shows_normal_outside_intervals(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        intervals=EVENINGS,
        control_mode="simple",
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["temperature"] == 21.0
    assert state.attributes["effective_target"] == 21.0
    assert state.attributes["mode"] == "normal"
    assert state.attributes["active_interval"] is None
    assert state.attributes["control_mode"] == "simple"

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 19.5},
        blocking=True,
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["temperature"] == 19.5
    assert state.attributes["normal_target"] == 19.5


async def test_card_shows_normal_temperature_when_zone_is_off(
    hass, make_system, freezer
):
    await setup_scheduled(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["effective_target"] is None
    assert state.attributes["temperature"] == 21.0
    assert state.attributes["normal_target"] == 21.0


async def test_diagnostic_sensors_show_effective_values(hass, make_system, freezer):
    await setup_scheduled(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    expected = {
        "sensor.stue_control_mode": "advanced",
        "sensor.stue_heating_type": "radiator",
        "sensor.stue_cycle_length": "15.0",
        "sensor.stue_shortest_pulse": "3.0",
        "sensor.stue_pre_heat_time": "20.0",
    }
    entities = er.async_get(hass)
    for entity_id, value in expected.items():
        assert hass.states.get(entity_id).state == value, entity_id
        entry = entities.async_get(entity_id)
        assert entry.entity_category is EntityCategory.DIAGNOSTIC, entity_id
    cycle = hass.states.get("sensor.stue_cycle_length")
    assert cycle.attributes["unit_of_measurement"] == "min"

    assert entities.async_get("sensor.stue_active_interval").entity_category is None
    assert entities.async_get("sensor.stue_next_change").entity_category is None


async def test_diagnostic_sensors_use_stored_values_over_presets(
    hass, make_system, freezer
):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        cycle_minutes=25,
        min_pulse_minutes=2,
        preheat_minutes=45,
    )
    assert hass.states.get("sensor.stue_cycle_length").state == "25.0"
    assert hass.states.get("sensor.stue_shortest_pulse").state == "2.0"
    assert hass.states.get("sensor.stue_pre_heat_time").state == "45.0"


async def test_simple_diagnostics_use_stored_values_over_presets(
    hass, make_system, freezer
):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        preheat_minutes=45,
        control_mode="simple",
        hysteresis=0.4,
        min_on_minutes=6,
        min_off_minutes=7,
    )
    assert hass.states.get("sensor.stue_control_mode").state == "simple"
    assert hass.states.get("sensor.stue_pre_heat_time").state == "45.0"
    assert hass.states.get("sensor.stue_hysteresis").state == "0.4"
    assert hass.states.get("sensor.stue_shortest_time_on").state == "6.0"
    assert hass.states.get("sensor.stue_shortest_time_off").state == "7.0"


ADVANCED_ONLY = (
    "sensor.stue_cycle_length",
    "sensor.stue_shortest_pulse",
)
SIMPLE_ONLY = (
    "sensor.stue_hysteresis",
    "sensor.stue_shortest_time_on",
    "sensor.stue_shortest_time_off",
)
SHARED = (
    "sensor.stue_control_mode",
    "sensor.stue_heating_type",
    "sensor.stue_pre_heat_time",
)


def assert_diagnostics(hass, present, absent):
    entities = er.async_get(hass)
    for entity_id in present:
        assert hass.states.get(entity_id) is not None, entity_id
        entry = entities.async_get(entity_id)
        assert entry.entity_category is EntityCategory.DIAGNOSTIC, entity_id
    for entity_id in absent:
        assert hass.states.get(entity_id) is None, entity_id
        assert entities.async_get(entity_id) is None, entity_id


async def test_advanced_zone_has_only_advanced_diagnostics(hass, make_system, freezer):
    await setup_scheduled(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    assert_diagnostics(hass, SHARED + ADVANCED_ONLY, SIMPLE_ONLY)


async def test_simple_zone_has_only_simple_diagnostics(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        control_mode="simple",
    )
    assert_diagnostics(hass, SHARED + SIMPLE_ONLY, ADVANCED_ONLY)


async def test_switching_mode_removes_other_mode_diagnostics(
    hass, make_system, freezer
):
    entry, _ = await setup_scheduled(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    entities = er.async_get(hass)
    shared_ids = {entity_id: entities.async_get(entity_id).id for entity_id in SHARED}

    sub = entry.subentries["stue"]
    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, "control_mode": "simple"}
    )
    await hass.async_block_till_done()
    assert_diagnostics(hass, SHARED + SIMPLE_ONLY, ADVANCED_ONLY)
    assert hass.states.get("sensor.stue_control_mode").state == "simple"
    for entity_id, registry_id in shared_ids.items():
        assert entities.async_get(entity_id).id == registry_id

    sub = entry.subentries["stue"]
    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, "control_mode": "advanced"}
    )
    await hass.async_block_till_done()
    assert_diagnostics(hass, SHARED + ADVANCED_ONLY, SIMPLE_ONLY)
    for entity_id, registry_id in shared_ids.items():
        assert entities.async_get(entity_id).id == registry_id


async def test_simple_diagnostics_show_preset_values(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        control_mode="simple",
    )
    hysteresis = hass.states.get("sensor.stue_hysteresis")
    assert hysteresis.state == "0.5"
    assert hysteresis.attributes["unit_of_measurement"] == "°C"
    assert hass.states.get("sensor.stue_shortest_time_on").state == "3.0"
    assert hass.states.get("sensor.stue_shortest_time_off").state == "3.0"


async def test_active_interval_and_next_change_sensors(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    active = hass.states.get("sensor.stue_active_interval")
    assert active.state == "normal"
    assert active.attributes["options"] == [
        "normal",
        "interval_1",
        "interval_2",
        "interval_3",
        "hold",
        "vacation",
        "preheat",
        "off",
        "frost",
    ]
    change = hass.states.get("sensor.stue_next_change_time")
    assert change.attributes["device_class"] == "timestamp"
    assert dt_util.parse_datetime(change.state) == datetime(
        2027, 1, 4, 16, 0, tzinfo=CPH
    )
    assert change.attributes["temperature"] == 22.0

    freezer.move_to(datetime(2027, 1, 4, 15, 45, tzinfo=CPH))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stue_active_interval").state == "preheat"

    freezer.move_to(datetime(2027, 1, 4, 16, 0, tzinfo=CPH))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stue_active_interval").state == "interval_1"
    change = hass.states.get("sensor.stue_next_change_time")
    assert dt_util.parse_datetime(change.state) == datetime(
        2027, 1, 5, 5, 0, tzinfo=CPH
    )
    assert change.attributes["temperature"] == 21.0

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 23.0},
        blocking=True,
    )
    assert hass.states.get("sensor.stue_active_interval").state == "hold"

    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    assert hass.states.get("sensor.stue_active_interval").state == "off"


async def test_active_interval_sensor_reports_vacation(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    await hass.services.async_call(
        "datetime",
        "set_value",
        {
            "entity_id": "datetime.gulvvarme_vacation_ends",
            "datetime": datetime(2027, 1, 9, 12, 0, tzinfo=CPH),
        },
        blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    assert hass.states.get("sensor.stue_active_interval").state == "vacation"


async def test_next_change_is_empty_without_intervals(hass, make_system, freezer):
    await setup_scheduled(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    change = hass.states.get("sensor.stue_next_change_time")
    assert change.state == "unknown"
    assert change.attributes["temperature"] is None


async def test_active_interval_sensor_reports_frost(hass, make_system, freezer):
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    freezer.move_to(datetime(2027, 1, 4, 10, 0, tzinfo=CPH))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 4.0)
    await make_system([zone_data(subentry_id="stue")], frost_temp=5.0)
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    assert hass.states.get("climate.stue").attributes["mode"] == "frost"
    assert hass.states.get("sensor.stue_active_interval").state == "frost"


async def test_card_shows_normal_temperature_during_vacation(
    hass, make_system, freezer
):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 17, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["mode"] == "vacation"
    assert state.attributes["effective_target"] == 12.0
    assert state.attributes["temperature"] == 21.0

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 21.5},
        blocking=True,
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["normal_target"] == 21.5
    assert state.attributes["temperature"] == 21.5
    assert state.attributes["hold_until"] is None
    assert state.attributes["effective_target"] == 12.0


async def test_card_shows_normal_temperature_during_frost(hass, make_system, freezer):
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    freezer.move_to(datetime(2027, 1, 4, 10, 0, tzinfo=CPH))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 4.0)
    await make_system([zone_data(subentry_id="stue")], frost_temp=5.0)
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    state = hass.states.get("climate.stue")
    assert state.attributes["mode"] == "frost"
    assert state.attributes["effective_target"] == 5.5
    assert state.attributes["temperature"] == 21.0


async def test_set_temperature_with_hvac_off_clears_the_hold(
    hass, make_system, freezer
):
    _, system = await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 17, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 23.0},
        blocking=True,
    )
    assert system.zones["stue"].runtime.hold_temp == 23.0

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 20.0, "hvac_mode": "off"},
        blocking=True,
    )
    zone = system.zones["stue"]
    assert zone.runtime.hold_temp is None and zone.runtime.hold_until is None
    assert zone.runtime.target == 20.0
    assert not zone.runtime.hvac_on


async def test_next_change_shows_hold_end(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 15, 45, tzinfo=CPH),
        intervals=EVENINGS,
    )
    assert hass.states.get("climate.stue").attributes["mode"] == "preheat"
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 23.0},
        blocking=True,
    )
    change = hass.states.get("sensor.stue_next_change_time")
    assert dt_util.parse_datetime(change.state) == datetime(
        2027, 1, 5, 5, 0, tzinfo=CPH
    )
    assert change.attributes["temperature"] == 21.0


async def test_next_change_during_vacation_is_the_return(hass, make_system, freezer):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    change = hass.states.get("sensor.stue_next_change_time")
    assert change.state == "unknown"
    assert change.attributes["temperature"] is None

    await hass.services.async_call(
        "datetime",
        "set_value",
        {
            "entity_id": "datetime.gulvvarme_vacation_ends",
            "datetime": datetime(2027, 1, 9, 17, 0, tzinfo=CPH),
        },
        blocking=True,
    )
    change = hass.states.get("sensor.stue_next_change_time")
    assert dt_util.parse_datetime(change.state) == datetime(
        2027, 1, 9, 17, 0, tzinfo=CPH
    )
    assert change.attributes["temperature"] == 22.0


@pytest.mark.parametrize("switch_off", ["switch.gulvvarme_heating_season", None])
async def test_next_change_hides_the_vacation_return_while_heating_is_off(
    hass, make_system, freezer, switch_off
):
    await setup_scheduled(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    await hass.services.async_call(
        "datetime",
        "set_value",
        {
            "entity_id": "datetime.gulvvarme_vacation_ends",
            "datetime": datetime(2027, 1, 9, 17, 0, tzinfo=CPH),
        },
        blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    assert hass.states.get("sensor.stue_next_change_time").state != "unknown"

    if switch_off:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": switch_off}, blocking=True
        )
    else:
        await hass.services.async_call(
            "climate",
            "set_hvac_mode",
            {"entity_id": "climate.stue", "hvac_mode": "off"},
            blocking=True,
        )
    assert hass.states.get("climate.stue").attributes["mode"] == "off"
    change = hass.states.get("sensor.stue_next_change_time")
    assert change.state == "unknown"
    assert change.attributes["temperature"] is None


def test_climate_uses_native_temperature_api_when_the_base_has_it():
    native = temperature_api(native=True)
    legacy = temperature_api(native=False)
    for name in (
        "native_target_temperature",
        "native_current_temperature",
        "_attr_native_temperature_unit",
    ):
        assert name in vars(native), name
        assert name not in vars(legacy), name
    for name in ("target_temperature", "current_temperature", "_attr_temperature_unit"):
        assert name in vars(legacy), name
        assert name not in vars(native), name


def test_climate_feature_check_matches_the_installed_base():
    assert climate.NATIVE_TEMPERATURES is hasattr(
        ClimateEntity, "native_target_temperature"
    )
    for name in ("target_temperature", "current_temperature"):
        native = f"native_{name}" in vars(climate.TemperatureApi)
        assert native is climate.NATIVE_TEMPERATURES
        assert (name in vars(climate.TemperatureApi)) is not native


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            (
                "switch.gone no longer exists in Home Assistant. It may have been "
                "renamed or removed. Choose the relay again in the zone's settings."
            ),
        ),
        (
            "da",
            (
                "switch.gone findes ikke længere i Home Assistant. Det kan være "
                "omdøbt eller fjernet. Vælg relæet igen i zonens indstillinger."
            ),
        ),
    ],
)
async def test_problem_message_for_a_missing_relay(
    hass, make_system, language, expected
):
    message = await explain(
        hass, make_system, language, {"relay_missing": ["switch.gone"]}
    )
    assert message == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            (
                "switch.a and switch.b no longer exist in Home Assistant. They may "
                "have been renamed or removed. Choose the relays again in the "
                "zone's settings."
            ),
        ),
        (
            "da",
            (
                "switch.a og switch.b findes ikke længere i Home Assistant. De kan "
                "være omdøbt eller fjernet. Vælg relæerne igen i zonens indstillinger."
            ),
        ),
    ],
)
async def test_problem_message_for_several_missing_relays(
    hass, make_system, language, expected
):
    message = await explain(
        hass, make_system, language, {"relay_missing": ["switch.a", "switch.b"]}
    )
    assert message == expected


async def test_problem_message_uses_the_registry_name_without_a_state(
    hass, make_system
):
    _, system = await setup_stue(make_system, hass)
    entry = er.async_get(hass).async_get_or_create(
        "switch", "test", "kontor", suggested_object_id="kontor"
    )
    er.async_get(hass).async_update_entity(entry.entity_id, name="Kontor")
    await raise_problems(hass, system, {"relay": [entry.entity_id]})
    assert problem(hass).attributes["message"] == (
        "Kontor can't be reached in Home Assistant. Check that the device is online."
    )
