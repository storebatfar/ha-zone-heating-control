"""System controller: start-up, season, watch-only, vacation, pump and persistence."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components import zone_heating_control
from custom_components.zone_heating_control.const import DOMAIN
from custom_components.zone_heating_control.shelly_rpc import ShellyRpcError
from custom_components.zone_heating_control.target import Mode

from .common import (
    MAC,
    SYSTEM_ENTRY_ID,
    FakeShellyRpc,
    add_generic_switch,
    add_shelly_switch,
    make_entry,
    register_switch_services,
    set_temp,
    zone_data,
)
from .test_zone_cycles import advance

MAC2 = "AABBCCDDEEFF"
OPEN_720 = ("Switch.Set", {"id": 0, "on": True, "toggle_after": 720})
CLOSE_0 = ("Switch.Set", {"id": 0, "on": False})


def sent(rpc) -> list:
    return [call for call in rpc.calls if call[0] == "Switch.Set"]


def stue(hass, channel: int = 0, mac: str = MAC, **extra):
    add_shelly_switch(hass, "switch.stue", mac, channel)
    set_temp(hass, "sensor.stue", 20.0)
    return zone_data(subentry_id="stue", **extra)


def bad(hass, channel: int = 1, mac: str = MAC):
    add_shelly_switch(hass, "switch.bad", mac, channel)
    set_temp(hass, "sensor.bad", 20.0)
    return zone_data("Bad", ("switch.bad",), ("sensor.bad",), subentry_id="bad")


async def test_fresh_install_starts_in_watch_only(hass, make_system, rpcs):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.gang")
    set_temp(hass, "sensor.gang", 18.0)
    gang = zone_data("Gang", ("switch.gang",), ("sensor.gang",))
    _, system = await make_system([stue(hass), gang], fresh=True)
    assert system.watch_only
    assert system.zones["stue"].share == 40.0
    assert all(sent(rpc) == [] for rpc in rpcs.values())
    assert calls == []


async def test_zones_start_after_ha_started_and_are_staggered(
    hass, make_system, rpcs, freezer
):
    hass.set_state(CoreState.starting)
    await make_system([stue(hass), bad(hass)])
    assert MAC not in rpcs

    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert sent(rpcs[MAC]) == [OPEN_720]

    await advance(hass, freezer, 19)
    assert len(sent(rpcs[MAC])) == 1
    await advance(hass, freezer, 1)
    assert sent(rpcs[MAC]) == [
        OPEN_720,
        ("Switch.Set", {"id": 1, "on": True, "toggle_after": 720}),
    ]


async def test_two_channels_of_one_shelly_share_one_client(hass, make_system, rpcs):
    _, system = await make_system([stue(hass), bad(hass)])
    assert list(rpcs) == [MAC]
    assert system.rpc_for(MAC) is system.rpc_for(MAC)
    assert set(system.shelly_outputs) == {"switch.stue", "switch.bad"}
    assert system.shelly_outputs["switch.bad"].channel == 1


async def test_stale_integral_is_discarded_on_start(hass, make_system):
    integral_at = dt_util.utcnow() - timedelta(hours=7)
    runtime = {
        "zones": {"stue": {"integral": 30.0, "integral_at": integral_at.isoformat()}}
    }
    _, system = await make_system([stue(hass)], runtime=runtime)
    assert system.zones["stue"].share == 40.0
    assert system.zones["stue"].runtime.integral == 0.0


async def test_integral_without_timestamp_is_discarded(hass, make_system):
    _, system = await make_system(
        [stue(hass)], runtime={"zones": {"stue": {"integral": 30.0}}}
    )
    assert system.zones["stue"].share == 40.0


async def test_recent_integral_is_kept_on_start(hass, make_system):
    integral_at = dt_util.utcnow() - timedelta(hours=1)
    runtime = {
        "zones": {"stue": {"integral": 30.0, "integral_at": integral_at.isoformat()}}
    }
    _, system = await make_system([stue(hass)], runtime=runtime)
    assert system.zones["stue"].share == 70.0
    assert system.zones["stue"].runtime.integral == 30.0


async def test_vacation_return_in_past_ends_vacation_at_startup(hass, make_system):
    yesterday = dt_util.utcnow() - timedelta(days=1)
    runtime = {"vacation_on": True, "vacation_return": yesterday.isoformat()}
    _, system = await make_system([stue(hass)], runtime=runtime)
    assert hass.states.get("switch.gulvvarme_vacation").state == "off"
    assert system.runtime.vacation_return is None
    assert system.zones["stue"].result.mode is Mode.NORMAL


async def test_vacation_ends_itself_at_return_time(hass, make_system, freezer):
    back = dt_util.utcnow() + timedelta(hours=5)
    runtime = {"vacation_on": True, "vacation_return": back.isoformat()}
    _, system = await make_system([stue(hass)], runtime=runtime)
    assert system.zones["stue"].result.mode is Mode.VACATION

    await advance(hass, freezer, 5 * 3600 - 60)
    assert system.runtime.vacation_on
    await advance(hass, freezer, 60)
    assert not system.runtime.vacation_on
    assert system.runtime.vacation_return is None
    assert system.zones["stue"].result.mode is Mode.NORMAL
    assert hass.states.get("switch.gulvvarme_vacation").state == "off"


async def test_turning_vacation_on_with_past_return_ends_it(hass, make_system):
    _, system = await make_system([stue(hass)])
    await system.async_set_vacation_return(dt_util.utcnow() - timedelta(hours=1))
    await system.async_set_vacation(True)
    assert not system.runtime.vacation_on
    assert system.runtime.vacation_return is None


async def test_turning_vacation_off_clears_the_return_date(hass, make_system, freezer):
    _, system = await make_system([stue(hass)])
    await system.async_set_vacation_return(dt_util.utcnow() + timedelta(days=2))
    await system.async_set_vacation(True)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    assert system.runtime.vacation_return is None
    assert hass.states.get("datetime.gulvvarme_vacation_ends").state == "unknown"

    await advance(hass, freezer, 3 * 24 * 3600)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.gulvvarme_vacation"}, blocking=True
    )
    await hass.async_block_till_done()
    assert system.runtime.vacation_on
    assert system.runtime.vacation_return is None
    assert hass.states.get("switch.gulvvarme_vacation").state == "on"
    assert system.zones["stue"].result.mode is Mode.VACATION


async def test_vacation_target_applies_to_every_zone(hass, make_system):
    _, system = await make_system([stue(hass), bad(hass)])
    await system.async_set_vacation_target(15.0)
    await system.async_set_vacation(True)
    for zone in system.zones.values():
        assert zone.result.mode is Mode.VACATION
        assert zone.result.target == 15.0


async def test_season_off_closes_everything_and_zone_reports_off(
    hass, make_system, rpcs
):
    _, system = await make_system([stue(hass)])
    rpcs[MAC].calls.clear()
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.gulvvarme_heating_season"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert CLOSE_0 in rpcs[MAC].calls
    zone = system.zones["stue"]
    assert zone.result.target is None
    assert not zone.is_open
    climate = hass.states.get("climate.stue")
    assert climate.state == "heat"
    assert climate.attributes["hvac_action"] == "off"
    assert climate.attributes["effective_target"] is None


async def test_season_on_recalculates(hass, make_system, rpcs):
    _, system = await make_system([stue(hass)], runtime={"season_on": False})
    assert system.zones["stue"].result.target is None
    await system.async_set_season(True)
    assert system.zones["stue"].result.target == 21.0


async def test_entering_watch_only_closes_relays_once(hass, make_system, rpcs, freezer):
    _, system = await make_system([stue(hass)])
    rpcs[MAC].calls.clear()
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.gulvvarme_test_mode_relays_not_switched"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert system.watch_only
    assert rpcs[MAC].calls == [CLOSE_0]

    await advance(hass, freezer, 1800)
    await advance(hass, freezer, 1800)
    assert rpcs[MAC].calls == [CLOSE_0]


async def test_leaving_watch_only_recalculates_and_drives(
    hass, make_system, rpcs, freezer
):
    _, system = await make_system([stue(hass)], fresh=True)
    assert sent(rpcs[MAC]) == []
    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    assert rpcs[MAC].calls[-1][1]["on"] is True


async def test_pump_follows_hydronic_loops_with_delay_and_run_on(
    hass, make_system, freezer
):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    _, system = await make_system([stue(hass)], pump_switch="switch.pump")
    assert system.zones["stue"].is_open
    assert calls == []

    await advance(hass, freezer, 179)
    assert calls == []
    await advance(hass, freezer, 1)
    assert calls == [("turn_on", "switch.pump")]

    await advance(hass, freezer, 540)
    assert not system.zones["stue"].is_open
    assert calls == [("turn_on", "switch.pump")]
    await advance(hass, freezer, 299)
    assert calls == [("turn_on", "switch.pump")]
    await advance(hass, freezer, 1)
    assert calls == [("turn_on", "switch.pump"), ("turn_off", "switch.pump")]


async def test_pump_is_not_commanded_in_watch_only(hass, make_system, freezer):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    await make_system([stue(hass)], fresh=True, pump_switch="switch.pump")
    await advance(hass, freezer, 600)
    assert calls == []


async def test_entering_watch_only_stops_a_running_pump(hass, make_system, freezer):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    _, system = await make_system([stue(hass)], pump_switch="switch.pump")
    await advance(hass, freezer, 180)
    await system.async_set_watch_only(True)
    await hass.async_block_till_done()
    assert calls == [("turn_on", "switch.pump"), ("turn_off", "switch.pump")]
    await advance(hass, freezer, 1800)
    assert len(calls) == 2


async def test_electric_zone_never_starts_pump(hass, make_system, freezer):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    add_shelly_switch(hass, "switch.ovn", MAC, 0)
    set_temp(hass, "sensor.ovn", 20.0)
    zone = zone_data("Ovn", ("switch.ovn",), ("sensor.ovn",), heating_type="electric")
    _, system = await make_system([zone], pump_switch="switch.pump")
    assert next(iter(system.zones.values())).is_open
    await advance(hass, freezer, 900)
    assert calls == []


async def test_generic_relay_creates_repair_issue(hass, make_system):
    await register_switch_services(hass)
    add_generic_switch(hass, "switch.gang")
    set_temp(hass, "sensor.gang", 20.0)
    gang = zone_data("Gang", ("switch.gang",), ("sensor.gang",))
    await make_system([stue(hass), gang])
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"non_shelly_{SYSTEM_ENTRY_ID}")
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert not issue.is_fixable
    assert issue.translation_placeholders == {"relays": "switch.gang"}


async def test_all_shelly_relays_raise_no_issue(hass, make_system):
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"non_shelly_{SYSTEM_ENTRY_ID}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="non_shelly",
    )
    await make_system([stue(hass)])
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"non_shelly_{SYSTEM_ENTRY_ID}")
    assert issue is None


async def test_climate_set_temperature_persists_across_reload(hass, make_system):
    entry, system = await make_system([stue(hass)])
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.stue", "temperature": 22.5},
        blocking=True,
    )
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.stue", "hvac_mode": "off"},
        blocking=True,
    )
    await system.async_set_season(False)
    old_zone = system.zones["stue"]

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    reloaded = entry.runtime_data
    assert reloaded is not system
    assert reloaded.zones["stue"] is not old_zone
    assert not reloaded.runtime.season_on
    climate = hass.states.get("climate.stue")
    assert climate.attributes["temperature"] == 22.5
    assert climate.state == "off"


async def test_unload_sends_no_relay_commands(hass, make_system, rpcs, freezer):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    entry, _ = await make_system([stue(hass)], pump_switch="switch.pump")
    await advance(hass, freezer, 180)
    rpcs[MAC].calls.clear()
    calls.clear()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    await advance(hass, freezer, 3600)
    assert rpcs[MAC].calls == []
    assert calls == []


async def test_option_change_reloads_entry(hass, make_system):
    entry, system = await make_system([stue(hass)])
    hass.config_entries.async_update_entry(entry, options={"fallback_share": 50})
    await hass.async_block_till_done()
    assert entry.runtime_data is not system
    assert entry.runtime_data.settings.fallback_share == 50.0


def move_shelly(hass, host: str) -> None:
    shelly = hass.config_entries.async_entry_for_domain_unique_id("shelly", MAC)
    hass.config_entries.async_update_entry(shelly, data={**shelly.data, "host": host})


def follow_factory(system) -> tuple[list[str], FakeShellyRpc]:
    hosts: list[str] = []
    new = FakeShellyRpc()

    def factory(output):
        hosts.append(output.host)
        return new

    system._rpc_factory = factory
    return hosts, new


async def test_transport_error_rebuilds_the_client_from_the_shelly_entry(
    hass, make_system, rpcs
):
    _, system = await make_system([stue(hass)])
    hosts, new = follow_factory(system)
    move_shelly(hass, "10.0.0.99")
    rpcs[MAC].fail.add("Switch.Set")
    await system.zones["stue"].async_recalculate()
    assert hosts == []

    await system.zones["stue"].async_recalculate()
    assert hosts == ["10.0.0.99"]
    assert sent(new) == [("Switch.Set", {"id": 0, "on": True, "toggle_after": 720})]


async def test_device_error_keeps_the_client(hass, make_system, rpcs):
    _, system = await make_system([stue(hass)])
    hosts, _ = follow_factory(system)

    def reject(params):
        raise ShellyRpcError(-103, "busy")

    rpcs[MAC].responses["Switch.Set"] = reject
    await system.zones["stue"].async_recalculate()
    await system.zones["stue"].async_recalculate()
    assert hosts == []


def gang(hass, relays: tuple[str, ...] = ("switch.gang",), **extra):
    for relay in relays:
        add_generic_switch(hass, relay)
    set_temp(hass, "sensor.gang", 20.0)
    return zone_data("Gang", relays, ("sensor.gang",), subentry_id="gang", **extra)


async def test_deleted_zone_closes_its_relay(hass, make_system, freezer):
    calls = await register_switch_services(hass)
    entry, _ = await make_system([stue(hass), gang(hass)])
    await advance(hass, freezer, 20)
    assert ("turn_on", "switch.gang") in calls
    calls.clear()
    hass.config_entries.async_remove_subentry(entry, "gang")
    await hass.async_block_till_done()
    assert calls == [("turn_off", "switch.gang")]
    assert set(entry.runtime_data.runtime.managed_relays) == {"switch.stue"}


async def test_deleted_zone_closes_a_normally_open_loop(hass, make_system):
    calls = await register_switch_services(hass)
    entry, _ = await make_system([stue(hass), gang(hass)], actuator_type="no")
    calls.clear()
    hass.config_entries.async_remove_subentry(entry, "gang")
    await hass.async_block_till_done()
    assert calls == [("turn_on", "switch.gang")]


async def test_relay_removed_from_zone_is_closed(hass, make_system):
    calls = await register_switch_services(hass)
    entry, _ = await make_system([gang(hass, ("switch.gang", "switch.gang2"))])
    calls.clear()
    sub = entry.subentries["gang"]
    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, "relays": ["switch.gang"]}
    )
    await hass.async_block_till_done()
    assert ("turn_off", "switch.gang2") in calls
    assert ("turn_off", "switch.gang") not in calls
    assert entry.runtime_data.runtime.managed_relays == {"switch.gang": True}


async def test_unmanaged_relay_is_left_alone_in_watch_only(hass, make_system):
    calls = await register_switch_services(hass)
    _, system = await make_system(
        [stue(hass)],
        runtime={"watch_only": True, "managed_relays": {"switch.gang": True}},
    )
    assert calls == []
    assert set(system.runtime.managed_relays) == {"switch.stue"}


async def test_unmanaged_relay_waits_for_ha_started(hass, make_system):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.old", "on")
    hass.set_state(CoreState.starting)
    _, system = await make_system(
        [stue(hass)], runtime={"managed_relays": {"switch.old": True}}
    )
    assert calls == []
    assert "switch.old" in system.runtime.managed_relays
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert calls == [("turn_off", "switch.old")]


async def test_removing_the_entry_closes_every_relay(
    hass, make_system, rpcs, monkeypatch
):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.ovn")
    set_temp(hass, "sensor.ovn", 20.0)
    ovn = zone_data("Ovn", ("switch.ovn",), ("sensor.ovn",), heating_type="electric")
    entry, _ = await make_system(
        [stue(hass), gang(hass), ovn],
        actuator_type="no",
        runtime={"managed_relays": {"switch.old": False}},
    )
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    calls.clear()
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert sorted(calls) == [
        ("turn_off", "switch.ovn"),
        ("turn_on", "switch.gang"),
        ("turn_on", "switch.stue"),
    ]


async def test_removing_the_entry_closes_recorded_leftovers(
    hass, make_system, rpcs, monkeypatch
):
    calls = await register_switch_services(hass)
    hass.set_state(CoreState.starting)
    entry, _ = await make_system(
        [stue(hass)], runtime={"managed_relays": {"switch.old": False}}
    )
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert sorted(calls) == [("turn_off", "switch.stue"), ("turn_on", "switch.old")]


async def test_remove_entry_turns_pump_off(hass, make_system, rpcs, monkeypatch):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    entry, _ = await make_system([stue(hass)], pump_switch="switch.pump")
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    calls.clear()
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert calls == [("turn_off", "switch.stue"), ("turn_off", "switch.pump")]


async def test_remove_entry_in_watch_only_leaves_pump(
    hass, make_system, rpcs, monkeypatch
):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    entry, _ = await make_system(
        [stue(hass)], runtime={"watch_only": True}, pump_switch="switch.pump"
    )
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert calls == []


async def test_removing_a_watch_only_entry_sends_nothing(
    hass, make_system, rpcs, monkeypatch
):
    calls = await register_switch_services(hass)
    entry, _ = await make_system([stue(hass), gang(hass)], fresh=True)
    monkeypatch.setattr(
        zone_heating_control,
        "_remove_rpc_factory",
        lambda hass, output: FakeShellyRpc(),
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert calls == []


async def test_leaving_watch_only_waits_the_pump_start_delay(
    hass, make_system, freezer
):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    _, system = await make_system(
        [stue(hass)], runtime={"watch_only": True}, pump_switch="switch.pump"
    )
    await advance(hass, freezer, 60)
    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    await advance(hass, freezer, 179)
    assert calls == []
    await advance(hass, freezer, 1)
    assert calls == [("turn_on", "switch.pump")]


async def test_leaving_watch_only_late_in_a_pulse_keeps_the_loop_closed(
    hass, make_system, rpcs, freezer
):
    _, system = await make_system([stue(hass)], runtime={"watch_only": True})
    await advance(hass, freezer, 600)
    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    assert not system.zones["stue"].is_open
    assert all(not call[1].get("on") for call in sent(rpcs.get(MAC, FakeShellyRpc())))


async def test_queued_pump_command_is_dropped_in_watch_only(hass, make_system):
    calls = await register_switch_services(hass)
    add_generic_switch(hass, "switch.pump")
    _, system = await make_system(
        [stue(hass)], runtime={"watch_only": True}, pump_switch="switch.pump"
    )
    await system._async_drive_pump(True)
    assert calls == []
    await system._async_drive_pump(True, force=True)
    assert calls == [("turn_on", "switch.pump")]


async def test_pump_command_errors_are_logged(hass, make_system, caplog):
    await async_setup_component(hass, "switch", {})
    add_generic_switch(hass, "switch.pump")

    async def broken(call) -> None:
        raise ValueError("relay on fire")

    hass.services.async_register("switch", "turn_on", broken)
    _, system = await make_system([stue(hass)], pump_switch="switch.pump")
    await system._async_drive_pump(True)
    assert "relay on fire" in caplog.text


async def test_failed_platform_setup_shuts_the_controller_down(
    hass, make_system, monkeypatch, freezer
):
    async def broken(entry, platforms) -> None:
        raise RuntimeError("platform exploded")

    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", broken)
    entry = make_entry(hass, [stue(hass)], use_watchdog=False)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    system = entry.runtime_data
    assert system._stopped
    assert not system.zones["stue"]._running


async def test_zone_with_default_mode_follows_the_system_default(hass, make_system):
    _, system = await make_system([stue(hass)], default_control_mode="simple")
    assert system.settings.default_mode == "simple"
    assert system.settings.system_heating_type == "mix"
    assert system.zones["stue"].config.mode == "simple"
