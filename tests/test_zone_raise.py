"""Advanced mode: raising the target while the loop is closed starts a new cycle."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.zone_heating_control.const import SENSOR_LOSS_AFTER

from .common import set_temp
from .test_zone_cycles import advance, make_zone
from .test_zone_onoff import make_simple_zone

LOSS_S = SENSOR_LOSS_AFTER.total_seconds()


async def test_raise_while_closed_starts_new_cycle(hass, freezer):
    zone, relay, _ = await make_zone(hass, temp=22.3, target=21.0, start=False)
    zone.runtime.integral = 0.8 - 4.0 * 0.7 * 543 / 3600
    await zone.async_start()
    await hass.async_block_till_done()
    started = dt_util.utcnow()
    assert relay.calls == [("close",)]

    await advance(hass, freezer, 543)
    await zone.async_set_target(23.0)

    assert zone.share == pytest.approx(28.8)
    assert zone.runtime.integral == pytest.approx(0.8)
    assert relay.calls[-1] == ("open", 518)
    assert zone.is_open
    restarted = dt_util.utcnow()
    assert zone._cycle_start == restarted
    assert zone._last_cycle == restarted

    await advance(hass, freezer, 518)
    assert relay.calls[-1] == ("close",)

    opens = relay.calls.count(("open", 518))
    freezer.move_to(started + timedelta(seconds=1800))
    await advance(hass, freezer, 0)
    assert relay.calls[-1] == ("close",)
    assert zone._cycle_start == restarted

    integral = zone.runtime.integral
    freezer.move_to(restarted + timedelta(seconds=1800))
    await advance(hass, freezer, 0)
    assert zone._cycle_start == restarted + timedelta(seconds=1800)
    assert zone.runtime.integral == pytest.approx(integral + 4.0 * 0.7 * 0.5)
    assert relay.calls.count(("open", 518)) == opens
    assert relay.calls[-1][0] == "open"


async def test_second_raise_within_min_pulse_does_not_restart(hass, freezer):
    zone, relay, _ = await make_zone(hass, temp=22.3, target=21.0)
    await advance(hass, freezer, 543)
    await zone.async_set_target(22.0)
    restarted = dt_util.utcnow()
    assert zone._cycle_start == restarted
    assert not zone.is_open
    integral = zone.runtime.integral

    await advance(hass, freezer, 100)
    await zone.async_set_target(23.0)

    assert zone._cycle_start == restarted
    assert zone._last_cycle == restarted
    assert zone.runtime.integral == integral
    open_s = round(zone.share / 100 * 1800)
    assert relay.calls[-1] == ("open", open_s - 100)
    assert zone.is_open


async def test_raise_while_open_extends_as_before(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    started = dt_util.utcnow()
    await advance(hass, freezer, 400)
    assert zone.is_open
    await zone.async_set_target(22.0)
    assert zone._cycle_start == started
    assert zone.runtime.integral == 0.0
    assert relay.calls[-1] == ("open", 1440 - 400)


async def test_lower_unchanged(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    started = dt_util.utcnow()
    await advance(hass, freezer, 720)
    assert not zone.is_open
    calls = list(relay.calls)
    await zone.async_set_target(20.5)
    assert zone._cycle_start == started
    assert zone.runtime.integral == 0.0
    assert relay.calls[len(calls) :] == [("close",)]
    assert not zone.is_open


async def test_simple_mode_unaffected(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass, temp=21.0, target=21.0)
    assert relay.calls == [("close",)]
    last_cycle = zone._last_cycle
    integral_at = zone.runtime.integral_at
    await advance(hass, freezer, 600)
    await zone.async_set_target(23.0)
    assert relay.calls[-1] == ("open", 1860)
    assert zone._last_cycle == last_cycle
    assert zone.runtime.integral_at == integral_at


async def test_raise_in_sensor_loss_fallback_does_not_restart(hass, freezer):
    zone, _, _ = await make_zone(hass, temp=22.0)
    started = dt_util.utcnow()
    hass.states.async_set("sensor.t", "unavailable")
    await hass.async_block_till_done()
    await advance(hass, freezer, LOSS_S)
    assert zone.share == 30.0
    assert not zone.is_open
    await advance(hass, freezer, 100)
    await zone.async_set_target(23.0)
    assert zone._cycle_start == started
    assert not zone.is_open


async def test_zone_turned_on_mid_cycle_opens_at_once(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    await zone.async_set_hvac_on(False)
    assert relay.calls[-1] == ("close",)
    await advance(hass, freezer, 600)
    await zone.async_set_hvac_on(True)
    assert zone._cycle_start == dt_util.utcnow()
    assert zone.share == 40.0
    assert zone.runtime.integral == 0.0
    assert relay.calls[-1] == ("open", 720)
    assert zone.is_open


async def test_off_longer_than_a_cycle_then_on_integrates_only_on_time(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    await zone.async_set_hvac_on(False)
    await advance(hass, freezer, 1800)
    await advance(hass, freezer, 200)
    await zone.async_set_hvac_on(True)
    assert zone.runtime.integral == 0.0
    assert relay.calls[-1] == ("open", 720 - 200)
    await advance(hass, freezer, 1600)
    assert zone.runtime.integral == pytest.approx(4.0 * 1600 / 3600)


async def test_frost_latch_does_not_integrate_off_time(hass, freezer):
    zone, _, host = await make_zone(hass, temp=10.0, start=False)
    host.base["frost_temp"] = 5.0
    zone.runtime.hvac_on = False
    await zone.async_start()
    await hass.async_block_till_done()
    assert zone.result.target is None
    await advance(hass, freezer, 1800)
    set_temp(hass, "sensor.t", 4.0)
    await hass.async_block_till_done()
    await advance(hass, freezer, 1800)
    assert zone.result.target is not None
    assert zone.runtime.integral == 0.0
    assert zone.share == pytest.approx(40.0 * (zone.result.target - 4.0))
