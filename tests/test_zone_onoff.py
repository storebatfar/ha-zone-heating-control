"""Zone controller in simple (on/off) mode."""

from __future__ import annotations

from dataclasses import replace

from homeassistant.core import HomeAssistant

from custom_components.zone_heating_control.const import (
    MODE_SIMPLE,
    SENSOR_LOSS_AFTER,
)
from custom_components.zone_heating_control.relays import GenericRelay
from custom_components.zone_heating_control.storage import ZoneRuntime
from custom_components.zone_heating_control.zone import ZoneController

from .common import add_generic_switch, register_switch_services, set_temp
from .test_zone_cycles import FakeHost, FakeRelay, advance, make_config

LOSS_S = SENSOR_LOSS_AFTER.total_seconds()


async def make_simple_zone(
    hass: HomeAssistant,
    temp: float = 20.0,
    target: float = 21.0,
    watch_only: bool = False,
):
    set_temp(hass, "sensor.t", temp)
    host = FakeHost(watch_only)
    relay = FakeRelay(hass, "switch.r0", shelly=True)
    zone = ZoneController(
        hass,
        host,
        replace(make_config(), mode=MODE_SIMPLE),
        ZoneRuntime(target=target),
        [relay],
    )
    await zone.async_start()
    await hass.async_block_till_done()
    return zone, relay, host


async def test_simple_zone_opens_with_keepalive_pulse(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass)
    assert relay.calls == [("open", 1860)]
    assert zone.is_open and zone.open_since is not None
    await advance(hass, freezer, 1800)
    assert relay.calls == [("open", 1860), ("open", 1860)]
    assert zone.is_open


async def test_simple_zone_temperature_change_inside_band_sends_nothing(hass, freezer):
    _, relay, _ = await make_simple_zone(hass)
    set_temp(hass, "sensor.t", 20.5)
    await hass.async_block_till_done()
    assert relay.calls == [("open", 1860)]


async def test_simple_zone_closes_on_reaching_target(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass)
    await advance(hass, freezer, 400)
    set_temp(hass, "sensor.t", 21.0)
    await hass.async_block_till_done()
    assert relay.calls[-1] == ("close",)
    assert not zone.is_open and zone.open_since is None


async def test_simple_zone_min_on_closes_when_it_expires(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass)
    await advance(hass, freezer, 100)
    set_temp(hass, "sensor.t", 21.0)
    await hass.async_block_till_done()
    assert relay.calls == [("open", 1860)]
    await advance(hass, freezer, 200)
    assert relay.calls[-1] == ("close",)
    assert not zone.is_open


async def test_simple_zone_reopens_after_min_off(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass, temp=21.5)
    await advance(hass, freezer, 400)
    await zone.async_set_target(23.0)
    assert relay.calls[-1] == ("open", 1860)
    await advance(hass, freezer, 400)
    set_temp(hass, "sensor.t", 23.0)
    await hass.async_block_till_done()
    assert relay.calls[-1] == ("close",)
    await advance(hass, freezer, 60)
    set_temp(hass, "sensor.t", 22.0)
    await hass.async_block_till_done()
    assert relay.calls[-1] == ("close",)
    await advance(hass, freezer, 240)
    assert relay.calls[-1] == ("open", 1860)


async def test_simple_zone_off_closes_immediately(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass)
    await advance(hass, freezer, 10)
    await zone.async_set_hvac_on(False)
    assert relay.calls[-1] == ("close",)
    assert zone.share == 0.0 and not zone.is_open


async def test_simple_zone_sensor_loss_runs_fallback_pulses(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass)
    hass.states.async_set("sensor.t", "unavailable")
    await hass.async_block_till_done()
    await advance(hass, freezer, LOSS_S + 1)
    assert zone.share == 30.0
    assert zone.problems["sensor"] == []
    assert relay.calls[-1] == ("close",)
    await advance(hass, freezer, 1800 - LOSS_S - 1)
    assert relay.calls[-1] == ("open", 540)
    set_temp(hass, "sensor.t", 20.0)
    await hass.async_block_till_done()
    assert "sensor" not in zone.problems
    assert zone.share == 100.0
    assert relay.calls[-1] == ("open", 1860)
    await advance(hass, freezer, 600)
    assert relay.calls[-1] == ("open", 1860)
    assert zone.is_open


async def test_simple_zone_watch_only_sends_nothing(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass, watch_only=True)
    assert zone.share == 100.0 and zone.is_open
    await advance(hass, freezer, 1800)
    set_temp(hass, "sensor.t", 21.5)
    await hass.async_block_till_done()
    assert relay.calls == []
    assert not zone.is_open


async def test_simple_zone_share_is_0_or_100(hass, freezer):
    zone, relay, _ = await make_simple_zone(hass, temp=20.85)
    assert zone.share == 0.0 and relay.calls == [("close",)]
    set_temp(hass, "sensor.t", 20.0)
    await hass.async_block_till_done()
    assert zone.share == 100.0
    await advance(hass, freezer, 1800)
    assert zone.share == 100.0
    set_temp(hass, "sensor.t", 21.5)
    await hass.async_block_till_done()
    assert zone.share == 0.0
    assert zone.runtime.integral == 0.0
    assert zone.runtime.integral_at is None


async def make_generic_simple_zone(hass: HomeAssistant):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.g0")
    set_temp(hass, "sensor.t", 20.0)
    zone = ZoneController(
        hass,
        FakeHost(),
        replace(make_config(), mode=MODE_SIMPLE),
        ZoneRuntime(target=21.0),
        [GenericRelay(hass, "switch.g0", True)],
    )
    await zone.async_start()
    await hass.async_block_till_done()
    assert calls == [("turn_on", "switch.g0")]
    return zone, calls


async def test_simple_generic_relay_turns_off_on_reaching_target(hass, freezer):
    zone, calls = await make_generic_simple_zone(hass)
    await advance(hass, freezer, 400)
    set_temp(hass, "sensor.t", 21.0)
    await hass.async_block_till_done()
    assert calls[-1] == ("turn_off", "switch.g0")
    assert hass.states.get("switch.g0").state == "off"
    assert not zone.is_open


async def test_simple_generic_relay_turns_off_when_zone_is_off(hass, freezer):
    zone, calls = await make_generic_simple_zone(hass)
    await advance(hass, freezer, 10)
    await zone.async_set_hvac_on(False)
    assert calls[-1] == ("turn_off", "switch.g0")
    assert hass.states.get("switch.g0").state == "off"
    assert not zone.is_open


async def test_simple_zone_has_no_open_until_or_next_opening(hass):
    zone, _, _ = await make_simple_zone(hass)
    assert zone.is_open
    assert zone.open_until is None
    assert zone.next_opening is None
