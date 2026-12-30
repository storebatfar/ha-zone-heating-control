"""Zone controller: sensor averaging, start-up grace and problem detection."""

from __future__ import annotations

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.zone_heating_control.const import (
    DEAD_HEAD_AFTER,
    SENSOR_LOSS_AFTER,
)

from .common import set_temp
from .test_zone_cycles import advance, make_zone, run_to_next_cycle

LOSS_S = SENSOR_LOSS_AFTER.total_seconds()
DEAD_HEAD_S = DEAD_HEAD_AFTER.total_seconds()


async def test_average_skips_non_numeric_and_converts_fahrenheit(hass):
    set_temp(hass, "sensor.a", 20.0)
    set_temp(hass, "sensor.b", "unknown")
    set_temp(hass, "sensor.c", 71.6, unit="°F")
    zone, _, _ = await make_zone(
        hass, sensors=("sensor.a", "sensor.b", "sensor.c"), start=False
    )
    assert zone.current_temperature == pytest.approx(21.0)


async def test_kelvin_sensor_is_converted(hass):
    zone, _, _ = await make_zone(hass, start=False)
    set_temp(hass, "sensor.t", 294.15, unit="K")
    assert zone.current_temperature == pytest.approx(21.0)


async def test_startup_closes_relays_while_waiting_for_readings(hass):
    hass.states.async_set("switch.r0", "on")
    zone, relay, _ = await make_zone(hass, sensors=("sensor.late",))
    assert zone.waiting_for_readings
    assert relay.calls == [("close",)]
    assert zone.share == 0
    assert not zone.is_open
    assert zone.runtime.integral == 0.0


async def test_waiting_zone_sends_close_only_once(hass, freezer):
    _, relay, _ = await make_zone(hass, sensors=("sensor.late",))
    await advance(hass, freezer, LOSS_S - 60)
    assert relay.calls == [("close",)]


async def test_first_reading_after_startup_starts_control(hass):
    zone, relay, _ = await make_zone(hass, sensors=("sensor.late",))
    assert zone.waiting_for_readings
    set_temp(hass, "sensor.late", 20.0)
    await hass.async_block_till_done()
    assert not zone.waiting_for_readings
    assert relay.calls == [("close",), ("open", 720)]
    assert zone.share == 40.0
    assert zone.is_open


async def test_first_reading_does_not_touch_the_integral_of_the_wait(hass):
    zone, _, _ = await make_zone(hass, sensors=("sensor.late",))
    zone.runtime.integral = 12.0
    set_temp(hass, "sensor.late", 21.0)
    await hass.async_block_till_done()
    assert zone.runtime.integral == 12.0


async def test_waiting_zone_with_no_reading_for_ten_minutes_runs_fallback(
    hass, freezer
):
    zone, relay, _ = await make_zone(hass, sensors=("sensor.late",))
    await advance(hass, freezer, LOSS_S + 1)
    assert zone.share == 30.0
    assert zone.problems["sensor"] == []
    assert not zone.waiting_for_readings
    assert relay.calls[-1] == ("open", 540)


async def test_sensor_loss_after_ten_minutes_runs_fallback_share(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    hass.states.async_set("sensor.t", "unavailable")
    await hass.async_block_till_done()
    freezer.tick(LOSS_S + 1)
    await run_to_next_cycle(hass, freezer)
    assert zone.share == 30.0
    assert "sensor" in zone.problems
    assert zone.problems["sensor"] == []
    assert relay.calls[-1] == ("open", 540)


async def test_sensor_loss_freezes_the_integral(hass, freezer):
    zone, _, _ = await make_zone(hass)
    await advance(hass, freezer, 1800)
    integral = zone.runtime.integral
    hass.states.async_set("sensor.t", "unavailable")
    await advance(hass, freezer, 1800)
    await advance(hass, freezer, 1800)
    assert "sensor" in zone.problems
    assert zone.runtime.integral == integral


async def test_short_sensor_dropout_is_not_a_problem(hass, freezer):
    zone, _, _ = await make_zone(hass)
    hass.states.async_set("sensor.t", "unavailable")
    await advance(hass, freezer, LOSS_S - 60)
    assert "sensor" not in zone.problems
    assert zone.share == 40.0


async def test_sensor_loss_clears_on_next_valid_reading(hass, freezer):
    zone, _, _ = await make_zone(hass)
    hass.states.async_set("sensor.t", "unavailable")
    await hass.async_block_till_done()
    await advance(hass, freezer, LOSS_S + 1)
    assert zone.problems["sensor"] == []
    assert zone.share == 30.0
    set_temp(hass, "sensor.t", 20.0)
    await hass.async_block_till_done()
    assert "sensor" not in zone.problems
    assert zone.share == 40.0


async def test_sensor_loss_ignored_while_zone_off(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    await zone.async_set_hvac_on(False)
    hass.states.async_set("sensor.t", "unavailable")
    await advance(hass, freezer, LOSS_S + 1)
    await run_to_next_cycle(hass, freezer)
    assert "sensor" not in zone.problems
    assert zone.share == 0.0
    assert relay.calls[-1] == ("close",)


async def test_dead_head_flagged_after_two_minutes_at_zero_watts(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("sensor.r0_power", "0.0")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": "sensor.r0_power"})
    await advance(hass, freezer, DEAD_HEAD_S - 31)
    assert "actuator" not in zone.problems
    await advance(hass, freezer, 31)
    assert zone.problems["actuator"] == ["switch.r0"]


async def test_dead_head_clears_when_power_returns(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("sensor.r0_power", "0.0")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": "sensor.r0_power"})
    await advance(hass, freezer, DEAD_HEAD_S)
    assert zone.problems["actuator"] == ["switch.r0"]
    hass.states.async_set("sensor.r0_power", "1.8")
    await hass.async_block_till_done()
    assert "actuator" not in zone.problems


async def test_drawing_head_is_not_flagged(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("sensor.r0_power", "1.8")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": "sensor.r0_power"})
    await advance(hass, freezer, DEAD_HEAD_S + 60)
    assert "actuator" not in zone.problems


async def test_head_that_just_switched_on_is_not_flagged_yet(hass, freezer):
    hass.states.async_set("switch.r0", "off")
    hass.states.async_set("sensor.r0_power", "0.0")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": "sensor.r0_power"})
    await advance(hass, freezer, 600)
    hass.states.async_set("switch.r0", "on")
    await advance(hass, freezer, 60)
    assert "actuator" not in zone.problems


async def test_relay_that_is_off_is_not_flagged_at_zero_watts(hass, freezer):
    hass.states.async_set("switch.r0", "off")
    hass.states.async_set("sensor.r0_power", "0.0")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": "sensor.r0_power"})
    await advance(hass, freezer, DEAD_HEAD_S + 60)
    assert "actuator" not in zone.problems


async def test_unavailable_power_sensor_is_not_flagged(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("sensor.r0_power", "unavailable")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": "sensor.r0_power"})
    await advance(hass, freezer, DEAD_HEAD_S + 60)
    assert "actuator" not in zone.problems


async def test_relay_without_power_sensor_never_flagged(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    zone, _, _ = await make_zone(hass, power_sensors={"switch.r0": None})
    await advance(hass, freezer, DEAD_HEAD_S + 600)
    assert "actuator" not in zone.problems


async def test_dead_head_not_checked_in_watch_only(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("sensor.r0_power", "0.0")
    zone, _, _ = await make_zone(
        hass, watch_only=True, power_sensors={"switch.r0": "sensor.r0_power"}
    )
    await advance(hass, freezer, DEAD_HEAD_S + 60)
    assert "actuator" not in zone.problems


async def test_only_the_dead_relay_is_named(hass, freezer):
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("switch.r1", "on")
    hass.states.async_set("sensor.r0_power", "2.0")
    hass.states.async_set("sensor.r1_power", "0.1")
    zone, _, _ = await make_zone(
        hass,
        relays=2,
        power_sensors={
            "switch.r0": "sensor.r0_power",
            "switch.r1": "sensor.r1_power",
        },
    )
    await advance(hass, freezer, DEAD_HEAD_S + 60)
    assert zone.problems["actuator"] == ["switch.r1"]


async def test_unavailable_relay_is_reported_and_others_still_driven(hass):
    hass.states.async_set("switch.r0", "unavailable")
    hass.states.async_set("switch.r1", "off")
    zone, relays, _ = await make_zone(hass, relays=2)
    assert zone.problems["relay"] == ["switch.r0"]
    assert [r.calls for r in relays] == [[("open", 720)], [("open", 720)]]
    hass.states.async_set("switch.r0", "off")
    await hass.async_block_till_done()
    assert "relay" not in zone.problems


async def test_problem_changes_notify_the_host(hass):
    hass.states.async_set("switch.r0", "off")
    zone, _, host = await make_zone(hass)
    before = host.changed
    hass.states.async_set("switch.r0", "unavailable")
    await hass.async_block_till_done()
    assert zone.problems["relay"] == ["switch.r0"]
    assert host.changed == before + 1


async def test_relay_that_no_longer_exists_is_reported_as_missing(hass):
    hass.states.async_set("switch.r1", "off")
    zone, _, _ = await make_zone(hass, relays=2)
    assert zone.problems["relay_missing"] == ["switch.r0"]
    assert "relay" not in zone.problems


async def test_registered_relay_without_a_state_is_unreachable_not_missing(hass):
    er.async_get(hass).async_get_or_create(
        "switch", "test", "r0", suggested_object_id="r0"
    )
    zone, _, _ = await make_zone(hass)
    assert zone.problems["relay"] == ["switch.r0"]
    assert "relay_missing" not in zone.problems


async def test_missing_relay_clears_when_it_comes_back(hass):
    zone, _, _ = await make_zone(hass)
    assert zone.problems["relay_missing"] == ["switch.r0"]
    hass.states.async_set("switch.r0", "off")
    await hass.async_block_till_done()
    assert "relay_missing" not in zone.problems
