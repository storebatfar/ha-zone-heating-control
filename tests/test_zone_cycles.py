"""Zone controller: cycles and relay driving."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.zone_heating_control.const import MODE_ADVANCED
from custom_components.zone_heating_control.control import Gains
from custom_components.zone_heating_control.relays import Relay
from custom_components.zone_heating_control.storage import ZoneRuntime
from custom_components.zone_heating_control.target import Mode
from custom_components.zone_heating_control.zone import ZoneController
from custom_components.zone_heating_control.zone_config import ZoneConfig

from .common import set_temp


class FakeRelay(Relay):
    def __init__(
        self,
        hass: HomeAssistant,
        entity_id: str = "switch.r",
        shelly: bool = False,
    ) -> None:
        super().__init__(hass, entity_id, True)
        self.is_shelly = shelly
        self.calls: list[tuple] = []

    async def open_for(self, seconds: int) -> None:
        self.calls.append(("open", seconds))

    async def close(self) -> None:
        self.calls.append(("close",))


class FakeHost:
    def __init__(self, watch_only: bool = False) -> None:
        self.watch_only = watch_only
        self.fallback_share = 30.0
        self.base: dict[str, Any] = {
            "season_on": True,
            "frost_temp": None,
            "vacation_on": False,
            "vacation_target": 12.0,
            "vacation_return": None,
        }
        self.changed = 0

    def target_inputs_base(self) -> dict[str, Any]:
        return dict(self.base)

    def zone_changed(self, zone: ZoneController) -> None:
        self.changed += 1


def make_config(
    relays: int = 1,
    sensors: tuple[str, ...] = ("sensor.t",),
) -> ZoneConfig:
    return ZoneConfig(
        subentry_id="z1",
        name="Zone",
        heating_type="floor_concrete",
        sensors=sensors,
        relays=tuple(f"switch.r{i}" for i in range(relays)),
        min_temp=5.0,
        max_temp=30.0,
        mode=MODE_ADVANCED,
        hysteresis=0.3,
        min_on_s=300,
        min_off_s=300,
        intervals=(),
        cycle_s=1800,
        min_pulse_s=300,
        preheat=timedelta(minutes=150),
        gains=Gains(40.0, 4.0),
        hydronic=True,
    )


async def make_zone(
    hass: HomeAssistant,
    temp: float = 20.0,
    watch_only: bool = False,
    target: float = 21.0,
    shelly: bool = False,
    relays: int = 1,
    start: bool = True,
    sensors: tuple[str, ...] = ("sensor.t",),
    power_sensors: dict[str, str | None] | None = None,
):
    set_temp(hass, "sensor.t", temp)
    host = FakeHost(watch_only)
    fakes = [FakeRelay(hass, f"switch.r{i}", shelly) for i in range(relays)]
    runtime = ZoneRuntime(target=target)
    zone = ZoneController(
        hass,
        host,
        make_config(relays, sensors),
        runtime,
        fakes,
        power_sensors,
    )
    if start:
        await zone.async_start()
        await hass.async_block_till_done()
    if relays == 1:
        return zone, fakes[0], host
    return zone, fakes, host


async def advance(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def run_to_next_cycle(hass: HomeAssistant, freezer, cycle_s: int = 1800) -> None:
    await advance(hass, freezer, cycle_s)


async def test_first_cycle_opens_for_proportional_share(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    assert relay.calls == [("open", 720)]
    assert zone.share == 40.0
    assert zone.is_open and zone.open_since is not None
    await advance(hass, freezer, 720)
    assert relay.calls[-1] == ("close",)
    assert not zone.is_open and zone.open_since is None


async def test_next_cycle_starts_after_cycle_length(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    await advance(hass, freezer, 720)
    await advance(hass, freezer, 1080)
    assert relay.calls == [("open", 720), ("close",), ("open", 756)]
    assert zone.share == 42.0


async def test_full_share_sends_cycle_plus_margin_and_no_close(hass, freezer):
    zone, relay, _ = await make_zone(hass, temp=17.0)
    assert relay.calls == [("open", 1860)]
    await advance(hass, freezer, 1700)
    assert relay.calls == [("open", 1860)]
    assert zone.is_open


async def test_zero_share_closes_relays(hass):
    zone, relay, _ = await make_zone(hass, temp=22.0)
    assert relay.calls == [("close",)]
    assert zone.share == 0.0 and not zone.is_open


async def test_all_relays_open_together(hass, freezer):
    _, relays, _ = await make_zone(hass, relays=2)
    assert [r.calls for r in relays] == [[("open", 720)], [("open", 720)]]
    await advance(hass, freezer, 720)
    assert [r.calls[-1] for r in relays] == [("close",), ("close",)]


async def test_partial_pulse_close_is_scheduled_for_shelly_relays_too(hass, freezer):
    _, relay, _ = await make_zone(hass, shelly=True)
    assert relay.calls == [("open", 720)]
    await advance(hass, freezer, 720)
    assert relay.calls[-1] == ("close",)


async def test_watch_only_computes_but_sends_nothing(hass, freezer):
    zone, relay, _ = await make_zone(hass, watch_only=True)
    assert relay.calls == [] and zone.share == 40.0 and zone.is_open
    await advance(hass, freezer, 720)
    assert relay.calls == []
    assert not zone.is_open


async def test_raising_target_mid_pulse_extends_it(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    freezer.tick(300)
    await zone.async_set_target(22.0)
    assert relay.calls[-1] == ("open", 1140)
    await advance(hass, freezer, 720)
    assert relay.calls[-1] == ("open", 1140)
    await advance(hass, freezer, 420)
    assert relay.calls[-1] == ("close",)


async def test_raising_target_to_full_mid_cycle_has_no_close(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    freezer.tick(300)
    await zone.async_set_target(30.0)
    assert relay.calls[-1] == ("open", 1860 - 300)
    await advance(hass, freezer, 1000)
    assert ("close",) not in relay.calls


async def test_lowering_target_past_elapsed_closes_now(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    freezer.tick(600)
    await zone.async_set_target(20.5)
    assert zone.share == 20.0
    assert relay.calls[-1] == ("close",)
    assert not zone.is_open
    closes = relay.calls.count(("close",))
    await advance(hass, freezer, 120)
    assert relay.calls.count(("close",)) == closes


async def test_lowering_target_shortens_the_pulse(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    freezer.tick(60)
    await zone.async_set_target(20.75)
    assert zone.share == 30.0
    assert relay.calls[-1] == ("open", 540 - 60)
    await advance(hass, freezer, 480)
    assert relay.calls[-1] == ("close",)
    assert relay.calls.count(("close",)) == 1


async def test_zone_off_closes_and_freezes_integral(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    await advance(hass, freezer, 720)
    await advance(hass, freezer, 1080)
    assert zone.runtime.integral == 2.0
    await zone.async_set_hvac_on(False)
    assert relay.calls[-1] == ("close",)
    assert zone.result.mode is Mode.OFF and zone.share == 0.0
    await advance(hass, freezer, 1800)
    assert relay.calls[-1] == ("close",)
    assert zone.runtime.integral == 2.0
    assert not zone.is_open


async def test_zone_back_on_resumes_from_frozen_integral(hass, freezer):
    zone, _, _ = await make_zone(hass)
    await advance(hass, freezer, 720)
    await advance(hass, freezer, 1080)
    await zone.async_set_hvac_on(False)
    await advance(hass, freezer, 1800)
    await zone.async_set_hvac_on(True)
    assert zone.share == 42.0


async def test_integral_is_written_to_runtime_each_cycle(hass, freezer):
    zone, _, _ = await make_zone(hass)
    assert zone.runtime.integral == 0.0
    assert zone.runtime.integral_at == dt_util.utcnow()
    await advance(hass, freezer, 720)
    await advance(hass, freezer, 1080)
    assert zone.runtime.integral == 2.0
    assert zone.runtime.integral_at == dt_util.utcnow()
    await advance(hass, freezer, 1800)
    assert zone.runtime.integral == 4.0


async def test_dt_is_capped_at_two_cycles(hass, freezer):
    zone, _, _ = await make_zone(hass)
    await advance(hass, freezer, 36000)
    assert zone.runtime.integral == 4.0 * 1.0 * (2 * 1800 / 3600)


async def test_target_is_clamped_to_min_max(hass):
    zone, _, _ = await make_zone(hass)
    await zone.async_set_target(50.0)
    assert zone.runtime.target == 30.0
    await zone.async_set_target(1.0)
    assert zone.runtime.target == 5.0


async def test_host_and_listeners_are_notified(hass, freezer):
    zone, _, host = await make_zone(hass)
    seen = []
    remove = zone.add_listener(lambda: seen.append(1))
    before = host.changed
    await zone.async_set_target(21.5)
    assert host.changed == before + 1
    assert seen == [1]
    remove()
    await zone.async_set_target(22.0)
    assert seen == [1]


async def test_close_all_sends_close_even_in_watch_only(hass):
    zone, relay, _ = await make_zone(hass, watch_only=True)
    assert zone.is_open
    await zone.async_close_all()
    assert relay.calls == [("close",)]
    assert not zone.is_open


async def test_stop_cancels_timers_and_sends_nothing(hass, freezer):
    zone, relay, _ = await make_zone(hass)
    await zone.async_stop()
    await advance(hass, freezer, 3600)
    assert relay.calls == [("open", 720)]


async def test_start_with_delay_waits(hass, freezer):
    zone, relay, _ = await make_zone(hass, start=False)
    await zone.async_start(delay_s=40)
    assert relay.calls == []
    await advance(hass, freezer, 40)
    assert relay.calls == [("open", 720)]


async def test_orphan_hold_is_dropped_before_the_start_delay(hass, freezer):
    zone, _, _ = await make_zone(hass, start=False)
    zone.runtime.hold_temp = 23.0
    zone.runtime.hold_until = dt_util.utcnow() + timedelta(hours=3)
    await zone.async_start(delay_s=40)
    assert zone.runtime.hold_temp is None and zone.runtime.hold_until is None


async def test_brief_sensor_dropout_holds_the_share(hass):
    zone, relay, _ = await make_zone(hass)
    hass.states.async_set("sensor.t", "unavailable")
    await zone.async_recalculate()
    assert zone.current_temperature is None
    assert zone.share == 40.0
    assert ("close",) not in relay.calls
    assert zone.is_open


async def test_temperature_averages_numeric_sensors(hass):
    hass.states.async_set("sensor.t2", "22")
    hass.states.async_set("sensor.bad", "unknown")
    zone, _, _ = await make_zone(
        hass, sensors=("sensor.t", "sensor.t2", "sensor.bad"), start=False
    )
    assert zone.current_temperature == 21.0


async def test_fahrenheit_sensor_is_converted(hass):
    zone, _, _ = await make_zone(hass, start=False)
    set_temp(hass, "sensor.t", 68.0, unit="°F")
    assert zone.current_temperature == 20.0


async def test_recalculation_keeps_closed_relays_closed_when_reopen_is_too_short(
    hass, freezer
):
    zone, relay, _ = await make_zone(hass, temp=22.0)
    freezer.tick(100)
    await zone.async_set_target(22.5)
    assert zone.share == 20.0
    assert relay.calls == [("close",)]
    assert not zone.is_open


async def test_recalculation_reopens_closed_relays_when_enough_time_remains(
    hass, freezer
):
    zone, relay, _ = await make_zone(hass, temp=22.0)
    freezer.tick(200)
    await zone.async_set_target(30.0)
    assert relay.calls[-1] == ("open", 1800 + 60 - 200)
    assert zone.is_open


async def test_queued_sensor_work_is_dropped_after_stop(hass):
    zone, relay, host = await make_zone(hass)
    relay.calls.clear()
    changed = host.changed
    zone._set_problem("sensor", [])
    await zone._lock.acquire()
    zone._sensor_changed(None)
    await zone.async_stop()
    zone._lock.release()
    await hass.async_block_till_done()
    assert host.changed == changed
    assert relay.calls == []


async def test_open_until_and_next_opening_follow_the_cycle(hass, freezer):
    zone, _, _ = await make_zone(hass)
    started = dt_util.utcnow()
    assert zone.open_until == started + timedelta(seconds=720)
    assert zone.next_opening == started + timedelta(seconds=1800)
    await advance(hass, freezer, 720)
    assert zone.open_until is None
    assert zone.next_opening == started + timedelta(seconds=1800)
    await advance(hass, freezer, 1080)
    assert zone.next_opening == started + timedelta(seconds=3600)


async def test_open_until_for_a_full_pulse_is_the_cycle_end(hass, freezer):
    zone, _, _ = await make_zone(hass, temp=17.0)
    assert zone.open_until == dt_util.utcnow() + timedelta(seconds=1800)


async def test_no_next_opening_while_the_zone_is_off(hass):
    zone, _, _ = await make_zone(hass)
    await zone.async_set_hvac_on(False)
    assert zone.next_opening is None
    assert zone.open_until is None


async def test_relay_states_read_the_real_switches(hass):
    zone, _, _ = await make_zone(hass, relays=3)
    hass.states.async_set("switch.r0", "on")
    hass.states.async_set("switch.r1", "off")
    hass.states.async_set("switch.r2", "unavailable")
    assert zone.relay_states() == {
        "switch.r0": "open",
        "switch.r1": "closed",
        "switch.r2": "unavailable",
    }
