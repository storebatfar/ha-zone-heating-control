"""The readable Schedule sensor and the status attribute on Next change."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.zone_heating_control import sensor as sensor_module
from custom_components.zone_heating_control.sensor import ZoneScheduleText

from .common import MAC, SYSTEM_ENTRY_ID, add_shelly_switch, set_temp, zone_data

CPH = ZoneInfo("Europe/Copenhagen")

EVENINGS = [
    {
        "start": "16:00",
        "end": "05:00",
        "temperature": 22.0,
        "days": [0, 1, 2, 3, 4, 5, 6],
    }
]


def entity(hass, domain, unique_id):
    return er.async_get(hass).async_get_entity_id(
        domain, "zone_heating_control", unique_id
    )


def schedule(hass):
    return hass.states.get(entity(hass, "sensor", "stue_schedule_text"))


def next_change(hass):
    return hass.states.get(entity(hass, "sensor", "stue_next_change"))


def system(hass, domain, key):
    return entity(hass, domain, f"{SYSTEM_ENTRY_ID}_{key}")


async def setup(make_system, hass, freezer, at, language="en", **extra):
    hass.config.language = language
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    freezer.move_to(at)
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    return await make_system(
        [zone_data(subentry_id="stue", heating_type="radiator", **extra)]
    )


async def vacation_until(hass, when):
    await hass.services.async_call(
        "datetime",
        "set_value",
        {"entity_id": system(hass, "datetime", "vacation_return"), "datetime": when},
        blocking=True,
    )
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": system(hass, "switch", "vacation")},
        blocking=True,
    )


@pytest.mark.parametrize(
    ("language", "now", "expected"),
    [
        ("en", datetime(2027, 1, 4, 10, 0, tzinfo=CPH), "16:00 → 22 °C"),
        ("da", datetime(2027, 1, 4, 10, 0, tzinfo=CPH), "kl. 16:00 → 22 °C"),
        ("en", datetime(2027, 1, 4, 17, 0, tzinfo=CPH), "tomorrow 05:00 → 21 °C"),
        ("da", datetime(2027, 1, 4, 17, 0, tzinfo=CPH), "i morgen kl. 05:00 → 21 °C"),
    ],
)
async def test_schedule_today_and_tomorrow(
    hass, make_system, freezer, language, now, expected
):
    await setup(make_system, hass, freezer, now, language, intervals=EVENINGS)
    assert schedule(hass).state == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "Fri 17:00 → 22 °C"), ("da", "fre. kl. 17:00 → 22 °C")],
)
async def test_schedule_names_the_weekday_further_out(
    hass, make_system, freezer, language, expected
):
    await setup(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        language,
        intervals=EVENINGS,
    )
    await vacation_until(hass, datetime(2027, 1, 8, 17, 0, tzinfo=CPH))
    assert schedule(hass).state == expected


@pytest.mark.parametrize(
    ("language", "monday", "sunday"),
    [("en", "Mon", "Sun"), ("da", "man.", "søn.")],
)
async def test_schedule_weekday_short_names(
    hass, make_system, freezer, language, monday, sunday
):
    await setup(
        make_system, hass, freezer, datetime(2027, 1, 5, 10, 0, tzinfo=CPH), language
    )
    for day, name in ((11, monday), (10, sunday)):
        await vacation_until(hass, datetime(2027, 1, day, 17, 0, tzinfo=CPH))
        assert schedule(hass).state.startswith(name), day


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "16:00 → 19.5 °C"), ("da", "kl. 16:00 → 19,5 °C")],
)
async def test_schedule_keeps_a_half_degree(
    hass, make_system, freezer, language, expected
):
    intervals = [{**EVENINGS[0], "temperature": 19.5}]
    await setup(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        language,
        intervals=intervals,
    )
    assert schedule(hass).state == expected


@pytest.mark.parametrize("language", ["de", "sv"])
async def test_schedule_falls_back_to_english_for_an_unknown_language(
    hass, make_system, freezer, language
):
    await setup(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        language,
        intervals=EVENINGS,
    )
    assert schedule(hass).state == "16:00 → 22 °C"


@pytest.mark.parametrize(
    ("language", "expected"), [("en", "Nothing scheduled"), ("da", "Intet planlagt")]
)
async def test_schedule_says_when_nothing_is_scheduled(
    hass, make_system, freezer, language, expected
):
    await setup(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH), language
    )
    assert schedule(hass).state == expected


@pytest.mark.parametrize(("language", "expected"), [("en", "Off"), ("da", "Slukket")])
@pytest.mark.parametrize("how", ["zone", "season"])
async def test_schedule_is_off_when_the_zone_or_season_is_off(
    hass, make_system, freezer, language, expected, how
):
    await setup(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        language,
        intervals=EVENINGS,
    )
    if how == "zone":
        await hass.services.async_call(
            "climate",
            "set_hvac_mode",
            {"entity_id": "climate.stue", "hvac_mode": "off"},
            blocking=True,
        )
    else:
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": system(hass, "switch", "heating_season")},
            blocking=True,
        )
    assert schedule(hass).state == expected


async def test_schedule_refreshes_at_local_midnight(hass, make_system, freezer):
    _, runtime = await setup(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH), "en"
    )
    await vacation_until(hass, datetime(2027, 1, 5, 17, 0, tzinfo=CPH))
    assert schedule(hass).state == "tomorrow 17:00 → 21 °C"

    zone = runtime.zones["stue"]
    for timer in ("_unsub_cycle", "_unsub_boundary", "_unsub_check"):
        if unsub := getattr(zone, timer):
            unsub()
            setattr(zone, timer, None)
    freezer.move_to(datetime(2027, 1, 5, 0, 0, 0, tzinfo=CPH))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert schedule(hass).state == "17:00 → 21 °C"


async def test_midnight_refresh_is_cancelled_on_removal(
    hass, make_system, freezer, monkeypatch
):
    calls = []
    original = ZoneScheduleText._midnight

    async def spy(self, now):
        calls.append(now)
        await original(self, now)

    monkeypatch.setattr(ZoneScheduleText, "_midnight", spy)
    entry, _ = await setup(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(datetime(2027, 1, 5, 0, 0, 0, tzinfo=CPH))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert calls == []


async def test_next_change_status_attribute(hass, make_system, freezer):
    await setup(
        make_system,
        hass,
        freezer,
        datetime(2027, 1, 4, 10, 0, tzinfo=CPH),
        intervals=EVENINGS,
    )
    assert next_change(hass).attributes["status"] == "scheduled"

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": system(hass, "switch", "heating_season")},
        blocking=True,
    )
    off = next_change(hass)
    assert off.attributes["status"] == "off"
    assert off.state != "unknown"

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": system(hass, "switch", "heating_season")},
        blocking=True,
    )
    assert next_change(hass).attributes["status"] == "scheduled"


async def test_next_change_status_is_nothing_scheduled_without_intervals(
    hass, make_system, freezer
):
    await setup(make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH))
    change = next_change(hass)
    assert change.state == "unknown"
    assert change.attributes["status"] == "nothing_scheduled"


@pytest.mark.parametrize(
    ("language", "days", "expected"),
    [
        ("en", 6, "Sun 17:00 → 21 °C"),
        ("da", 6, "søn. kl. 17:00 → 21 °C"),
        ("en", 7, "Jan 11 17:00 → 21 °C"),
        ("da", 7, "d. 11/1 kl. 17:00 → 21 °C"),
        ("en", 30, "Feb 3 17:00 → 21 °C"),
        ("da", 30, "d. 3/2 kl. 17:00 → 21 °C"),
    ],
)
async def test_schedule_shows_a_date_from_seven_days_out(
    hass, make_system, freezer, language, days, expected
):
    await setup(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH), language
    )
    back = datetime(2027, 1, 4, 17, 0, tzinfo=CPH) + timedelta(days=days)
    await vacation_until(hass, back)
    assert schedule(hass).state == expected


@pytest.mark.parametrize(
    ("language", "expected"), [("en", "Frost protection"), ("da", "Frostsikring")]
)
async def test_schedule_says_frost_protection_while_it_heats(
    hass, make_system, freezer, language, expected
):
    hass.config.language = language
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    freezer.move_to(datetime(2027, 1, 4, 10, 0, tzinfo=CPH))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 4.0)
    await make_system(
        [zone_data(subentry_id="stue", intervals=EVENINGS)], frost_temp=5.0
    )
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    assert schedule(hass).state == expected
    assert next_change(hass).attributes["status"] == "off"


@pytest.mark.parametrize(
    ("return_day", "expected"),
    [(28, "Sun 17:00 → 21 °C"), (29, "Mar 29 17:00 → 21 °C")],
)
async def test_date_threshold_counts_calendar_days_across_dst(
    hass, make_system, freezer, return_day, expected
):
    await setup(
        make_system, hass, freezer, datetime(2027, 3, 22, 10, 0, tzinfo=CPH), "en"
    )
    await vacation_until(hass, datetime(2027, 3, return_day, 17, 0, tzinfo=CPH))
    assert schedule(hass).state == expected


async def test_zone_notification_while_texts_load_is_harmless(
    hass, make_system, freezer, monkeypatch
):
    loading = asyncio.Event()
    release = asyncio.Event()
    original = sensor_module.async_texts

    async def slow(hass_, category):
        loading.set()
        await release.wait()
        return await original(hass_, category)

    monkeypatch.setattr(sensor_module, "async_texts", slow)
    task = hass.async_create_task(
        setup(make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH))
    )
    await loading.wait()
    zone = hass.config_entries.async_entries("zone_heating_control")[
        0
    ].runtime_data.zones["stue"]
    others = []
    zone.add_listener(lambda: others.append(1))
    zone._notify()
    assert others == [1]

    release.set()
    await task
    assert schedule(hass).state == "Nothing scheduled"


async def test_schedule_has_no_value_until_its_texts_are_loaded(
    hass, make_system, freezer
):
    _, runtime = await setup(
        make_system, hass, freezer, datetime(2027, 1, 4, 10, 0, tzinfo=CPH)
    )
    fresh = ZoneScheduleText(runtime, runtime.zones["stue"])
    assert fresh.native_value is None
