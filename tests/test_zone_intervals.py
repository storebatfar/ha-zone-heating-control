"""Zone controller: built-in intervals and manual holds."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.zone_heating_control.const import MODE_ADVANCED, MODE_SIMPLE
from custom_components.zone_heating_control.schedule import parse_intervals
from custom_components.zone_heating_control.storage import ZoneRuntime
from custom_components.zone_heating_control.target import Mode
from custom_components.zone_heating_control.zone import ZoneController

from .common import MAC, add_shelly_switch, set_temp, zone_data
from .test_zone_cycles import FakeHost, FakeRelay, advance, make_config

CPH = ZoneInfo("Europe/Copenhagen")
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
BEDROOM = [{"start": "16:00", "end": "05:00", "temperature": 22.0, "days": ALL_DAYS}]


def local(*args) -> datetime:
    return datetime(*args, tzinfo=CPH)


@pytest.fixture(autouse=True)
async def copenhagen(hass: HomeAssistant):
    await hass.config.async_set_time_zone("Europe/Copenhagen")


async def make_bedroom(
    hass: HomeAssistant,
    freezer,
    at: datetime,
    *,
    temp: float = 20.0,
    preheat_min: int = 0,
    mode: str = MODE_ADVANCED,
    cycle_s: int = 1800,
    runtime: ZoneRuntime | None = None,
):
    freezer.move_to(at)
    set_temp(hass, "sensor.t", temp)
    host = FakeHost()
    relay = FakeRelay(hass, "switch.r0", shelly=True)
    config = replace(
        make_config(),
        intervals=parse_intervals(BEDROOM),
        preheat=timedelta(minutes=preheat_min),
        mode=mode,
        cycle_s=cycle_s,
    )
    zone = ZoneController(
        hass, host, config, runtime or ZoneRuntime(target=21.0), [relay]
    )
    await zone.async_start()
    await hass.async_block_till_done()
    return zone, relay, host


async def test_interval_raises_target_at_start(hass, freezer):
    zone, _, _ = await make_bedroom(hass, freezer, local(2027, 1, 4, 15, 59))
    assert (zone.result.target, zone.result.mode) == (21.0, Mode.NORMAL)
    assert zone.active_interval is None
    assert zone.next_change == (dt_util.as_utc(local(2027, 1, 4, 16, 0)), 22.0)

    await advance(hass, freezer, 60)
    assert (zone.result.target, zone.result.mode) == (22.0, Mode.INTERVAL)
    assert zone.active_interval == 1
    assert zone.next_change == (dt_util.as_utc(local(2027, 1, 5, 5, 0)), 21.0)

    freezer.move_to(local(2027, 1, 5, 5, 0))
    await advance(hass, freezer, 0)
    assert (zone.result.target, zone.result.mode) == (21.0, Mode.NORMAL)
    assert zone.active_interval is None


async def test_card_change_outside_interval_changes_normal(hass, freezer):
    zone, _, _ = await make_bedroom(hass, freezer, local(2027, 1, 4, 12, 0))
    await zone.async_set_target(21.5)
    assert zone.runtime.target == 21.5
    assert zone.runtime.hold_temp is None and zone.hold_until is None
    assert (zone.result.target, zone.result.mode) == (21.5, Mode.NORMAL)


async def test_card_change_during_interval_holds_until_interval_end(hass, freezer):
    zone, _, _ = await make_bedroom(hass, freezer, local(2027, 1, 4, 17, 0))
    end = dt_util.as_utc(local(2027, 1, 5, 5, 0))

    await zone.async_set_target(22.5)
    assert zone.runtime.target == 21.0
    assert zone.runtime.hold_temp == 22.5
    assert zone.hold_until == end and zone.runtime.hold_until == end
    assert zone.runtime.hold_until.tzinfo is dt_util.UTC
    assert (zone.result.target, zone.result.mode) == (22.5, Mode.HOLD)

    await advance(hass, freezer, 3600)
    await zone.async_set_target(31.0)
    assert zone.runtime.hold_temp == 30.0
    assert zone.hold_until == end

    freezer.move_to(local(2027, 1, 5, 5, 0))
    await advance(hass, freezer, 0)
    assert zone.runtime.hold_temp is None and zone.runtime.hold_until is None
    assert (zone.result.target, zone.result.mode) == (21.0, Mode.NORMAL)


async def test_card_change_during_preheat_holds_until_upcoming_interval_end(
    hass, freezer
):
    zone, _, _ = await make_bedroom(
        hass, freezer, local(2027, 1, 4, 14, 0), preheat_min=150
    )
    assert (zone.result.target, zone.result.mode) == (22.0, Mode.PREHEAT)

    await zone.async_set_target(22.5)
    assert zone.runtime.target == 21.0
    assert zone.runtime.hold_temp == 22.5
    assert zone.hold_until == dt_util.as_utc(local(2027, 1, 5, 5, 0))
    assert (zone.result.target, zone.result.mode) == (22.5, Mode.HOLD)

    freezer.move_to(local(2027, 1, 4, 16, 0))
    await advance(hass, freezer, 0)
    assert (zone.result.target, zone.result.mode) == (22.5, Mode.HOLD)


async def test_hold_cleared_by_zone_off(hass, freezer):
    zone, _, _ = await make_bedroom(hass, freezer, local(2027, 1, 4, 17, 0))
    await zone.async_set_target(22.5)

    await zone.async_set_hvac_on(False)
    assert zone.runtime.hold_temp is None and zone.hold_until is None
    assert zone.result.mode is Mode.OFF

    await zone.async_set_hvac_on(True)
    assert (zone.result.target, zone.result.mode) == (22.0, Mode.INTERVAL)


async def test_hold_cleared_by_vacation(hass, freezer, make_system):
    freezer.move_to(local(2027, 1, 4, 17, 0))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    _, system = await make_system([zone_data(subentry_id="stue", intervals=BEDROOM)])
    zone = system.zones["stue"]
    await zone.async_set_target(22.5)
    assert zone.result.mode is Mode.HOLD

    await system.async_set_vacation(True)
    assert zone.runtime.hold_temp is None and zone.hold_until is None
    assert zone.result.mode is Mode.VACATION

    await system.async_set_vacation(False)
    assert (zone.result.target, zone.result.mode) == (22.0, Mode.INTERVAL)


async def test_hold_survives_reload(hass, freezer, make_system):
    freezer.move_to(local(2027, 1, 4, 17, 0))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    entry, system = await make_system(
        [zone_data(subentry_id="stue", intervals=BEDROOM)]
    )
    await system.zones["stue"].async_set_target(22.5)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    zone = entry.runtime_data.zones["stue"]
    assert zone.runtime.hold_temp == 22.5
    assert zone.hold_until == dt_util.as_utc(local(2027, 1, 5, 5, 0))
    assert (zone.result.target, zone.result.mode) == (22.5, Mode.HOLD)


async def test_expired_hold_is_cleared_at_start(hass, freezer, make_system):
    freezer.move_to(local(2027, 1, 5, 6, 0))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    expired = dt_util.as_utc(local(2027, 1, 5, 5, 0)).isoformat()
    _, system = await make_system(
        [zone_data(subentry_id="stue", intervals=BEDROOM)],
        runtime={
            "zones": {
                "stue": {"target": 21.0, "hold_temp": 22.5, "hold_until": expired}
            }
        },
    )
    zone = system.zones["stue"]
    assert zone.runtime.hold_temp is None and zone.runtime.hold_until is None
    assert (zone.result.target, zone.result.mode) == (21.0, Mode.NORMAL)


@pytest.mark.parametrize(
    ("mode", "temp", "opened"),
    [(MODE_ADVANCED, 21.0, ("open", 1980)), (MODE_SIMPLE, 21.5, ("open", 7260))],
)
async def test_boundary_timer_recalculates_without_waiting_for_cycle(
    hass, freezer, mode, temp, opened
):
    zone, relay, _ = await make_bedroom(
        hass, freezer, local(2027, 1, 4, 15, 45), temp=temp, mode=mode, cycle_s=7200
    )
    assert relay.calls == [("close",)]

    await advance(hass, freezer, 15 * 60)
    assert (zone.result.target, zone.result.mode) == (22.0, Mode.INTERVAL)
    assert relay.calls[-1] == opened


async def test_boundary_timer_fires_at_preheat_start(hass, freezer):
    zone, _, _ = await make_bedroom(
        hass, freezer, local(2027, 1, 4, 13, 0), preheat_min=150, cycle_s=7200
    )
    assert zone.result.mode is Mode.NORMAL
    await advance(hass, freezer, 30 * 60)
    assert (zone.result.target, zone.result.mode) == (22.0, Mode.PREHEAT)


async def test_stop_cancels_boundary_timer(hass, freezer):
    zone, _, _ = await make_bedroom(
        hass, freezer, local(2027, 1, 4, 15, 45), temp=21.0, cycle_s=7200
    )
    await zone.async_stop()
    recalculations = []

    async def spy(only_if_running: bool = False) -> None:
        recalculations.append(only_if_running)

    zone.async_recalculate = spy
    await advance(hass, freezer, 15 * 60)
    assert recalculations == []


async def test_card_change_during_vacation_return_preheat_changes_normal(hass, freezer):
    freezer.move_to(local(2027, 1, 4, 10, 30))
    zone, _, host = await make_bedroom(
        hass, freezer, local(2027, 1, 4, 10, 30), preheat_min=120
    )
    host.base |= {
        "vacation_on": True,
        "vacation_return": dt_util.as_utc(local(2027, 1, 4, 12, 0)),
    }
    await zone.async_recalculate()
    assert zone.result.mode is Mode.PREHEAT

    await zone.async_set_target(21.5)
    assert zone.runtime.target == 21.5
    assert zone.runtime.hold_temp is None and zone.hold_until is None
    assert (zone.result.target, zone.result.mode) == (21.5, Mode.PREHEAT)


async def test_card_change_during_preheat_back_to_higher_normal_changes_normal(
    hass, freezer
):
    night = [{"start": "22:00", "end": "06:00", "temperature": 18.0, "days": ALL_DAYS}]
    freezer.move_to(local(2027, 1, 5, 5, 0))
    set_temp(hass, "sensor.t", 20.0)
    config = replace(
        make_config(),
        intervals=parse_intervals(night),
        preheat=timedelta(minutes=120),
    )
    zone = ZoneController(
        hass, FakeHost(), config, ZoneRuntime(target=21.0), [FakeRelay(hass)]
    )
    await zone.async_start()
    await hass.async_block_till_done()
    assert (zone.result.target, zone.result.mode) == (21.0, Mode.PREHEAT)

    await zone.async_set_target(21.5)
    assert zone.runtime.target == 21.5
    assert zone.runtime.hold_temp is None and zone.hold_until is None
    assert (zone.result.target, zone.result.mode) == (21.5, Mode.PREHEAT)


@pytest.mark.parametrize(
    "intervals",
    [
        [{"start": "16:00", "end": "06:00", "temperature": 22.0, "days": ALL_DAYS}],
        [],
    ],
)
async def test_hold_for_a_changed_or_removed_interval_is_cleared_at_start(
    hass, freezer, make_system, intervals
):
    freezer.move_to(local(2027, 1, 4, 17, 0))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    until = dt_util.as_utc(local(2027, 1, 5, 5, 0)).isoformat()
    _, system = await make_system(
        [zone_data(subentry_id="stue", intervals=intervals)],
        runtime={
            "zones": {"stue": {"target": 21.0, "hold_temp": 23.0, "hold_until": until}}
        },
    )
    zone = system.zones["stue"]
    assert zone.runtime.hold_temp is None and zone.runtime.hold_until is None
    assert zone.result.mode is not Mode.HOLD


async def test_hold_for_the_upcoming_interval_survives_start(
    hass, freezer, make_system
):
    freezer.move_to(local(2027, 1, 4, 14, 0))
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    until = dt_util.as_utc(local(2027, 1, 5, 5, 0))
    _, system = await make_system(
        [zone_data(subentry_id="stue", intervals=BEDROOM)],
        runtime={
            "zones": {
                "stue": {
                    "target": 21.0,
                    "hold_temp": 23.0,
                    "hold_until": until.isoformat(),
                }
            }
        },
    )
    zone = system.zones["stue"]
    assert zone.runtime.hold_temp == 23.0 and zone.hold_until == until
