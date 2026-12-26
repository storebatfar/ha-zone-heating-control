"""Shelly output config checks: power-on state, auto timers and the repair fix flow."""

from __future__ import annotations

from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components import zone_heating_control
from custom_components.zone_heating_control.const import DOMAIN
from custom_components.zone_heating_control.device_check import (
    find_bad_outputs,
    fix_outputs,
)

from .common import (
    MAC,
    FakeShellyRpc,
    add_generic_switch,
    add_shelly_switch,
    set_temp,
    zone_data,
)

MAC2 = "AABBCCDDEEFF"
ISSUE = f"shelly_output_config_{MAC}"
SAFE = {"initial_state": "off", "auto_on": False, "auto_off": False}
SET_SAFE = {"initial_state": "off", "auto_on": False, "auto_off": False}


def config(**overrides) -> dict:
    return {**SAFE, **overrides}


def stue(hass, channel: int = 0, mac: str = MAC):
    add_shelly_switch(hass, "switch.stue", mac, channel)
    set_temp(hass, "sensor.stue", 20.0)
    return zone_data(subentry_id="stue")


def bad(hass, channel: int = 1, mac: str = MAC):
    add_shelly_switch(hass, "switch.bad", mac, channel)
    set_temp(hass, "sensor.bad", 20.0)
    return zone_data("Bad", ("switch.bad",), ("sensor.bad",), subentry_id="bad")


def per_channel(configs: dict[int, dict]):
    return lambda params: configs[params["id"]]


class StatefulDevice(FakeShellyRpc):
    """Keeps a per-channel config that Switch.SetConfig really changes."""

    def __init__(self, configs: dict[int, dict], **kwargs) -> None:
        super().__init__(**kwargs)
        self.configs = configs
        self.responses["Switch.GetConfig"] = lambda p: dict(self.configs[p["id"]])
        self.responses["Switch.SetConfig"] = self._set

    def _set(self, params: dict) -> dict:
        self.configs[params["id"]].update(params["config"])
        return {"restart_required": False}


def issue(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE)


def method_calls(rpc: FakeShellyRpc, method: str) -> list[dict]:
    return [p for m, p in rpc.calls if m == method]


async def test_restore_last_is_bad(hass):
    rpc = FakeShellyRpc(
        responses={"Switch.GetConfig": config(initial_state="restore_last")}
    )
    assert await find_bad_outputs(rpc, [0]) == [0]
    assert rpc.calls == [("Switch.GetConfig", {"id": 0})]


async def test_on_power_on_state_is_bad(hass):
    rpc = FakeShellyRpc(responses={"Switch.GetConfig": config(initial_state="on")})
    assert await find_bad_outputs(rpc, [0]) == [0]


async def test_auto_off_is_bad(hass):
    rpc = FakeShellyRpc(responses={"Switch.GetConfig": config(auto_off=True)})
    assert await find_bad_outputs(rpc, [0]) == [0]


async def test_auto_on_is_bad(hass):
    rpc = FakeShellyRpc(responses={"Switch.GetConfig": config(auto_on=True)})
    assert await find_bad_outputs(rpc, [0]) == [0]


async def test_good_output_passes(hass):
    rpc = FakeShellyRpc(responses={"Switch.GetConfig": config()})
    assert await find_bad_outputs(rpc, [0, 1]) == []


async def test_only_the_bad_channels_are_reported(hass):
    rpc = FakeShellyRpc(
        responses={
            "Switch.GetConfig": per_channel(
                {
                    0: config(),
                    1: config(auto_off=True),
                    2: config(),
                    3: config(initial_state="restore_last"),
                }
            )
        }
    )
    assert await find_bad_outputs(rpc, [0, 1, 2, 3]) == [1, 3]


async def test_fix_outputs_sets_only_the_given_channels(hass):
    rpc = FakeShellyRpc()
    await fix_outputs(rpc, [1, 3])
    assert rpc.calls == [
        ("Switch.SetConfig", {"id": 1, "config": SET_SAFE}),
        ("Switch.SetConfig", {"id": 3, "config": SET_SAFE}),
    ]


async def test_startup_creates_fixable_issue_for_bad_outputs(hass, make_system, rpcs):
    rpcs[MAC] = FakeShellyRpc(
        responses={
            "Switch.GetConfig": per_channel(
                {0: config(initial_state="restore_last"), 1: config(auto_off=True)}
            )
        }
    )
    entry, _ = await make_system([stue(hass), bad(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)

    found = issue(hass)
    assert found is not None
    assert found.is_fixable
    assert found.severity is ir.IssueSeverity.WARNING
    assert found.translation_key == "shelly_output_config"
    assert found.translation_placeholders == {"device": "10.0.0.5", "channels": "0, 1"}
    assert found.data == {"entry_id": entry.entry_id, "mac": MAC, "channels": [0, 1]}


async def test_issue_lists_only_bad_channels(hass, make_system, rpcs):
    rpcs[MAC] = FakeShellyRpc(
        responses={
            "Switch.GetConfig": per_channel({0: config(), 1: config(auto_on=True)})
        }
    )
    await make_system([stue(hass), bad(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass).data["channels"] == [1]
    assert issue(hass).translation_placeholders["channels"] == "1"


async def test_check_never_changes_device_settings(hass, make_system, rpcs):
    rpcs[MAC] = FakeShellyRpc(
        responses={"Switch.GetConfig": config(initial_state="restore_last")}
    )
    await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is not None
    assert method_calls(rpcs[MAC], "Switch.SetConfig") == []


async def test_each_shelly_gets_its_own_issue(hass, make_system, rpcs):
    add_shelly_switch(hass, "switch.stue", MAC, 0, host="10.0.0.5")
    add_shelly_switch(hass, "switch.bad", MAC2, 0, host="10.0.0.6")
    set_temp(hass, "sensor.stue", 20.0)
    set_temp(hass, "sensor.bad", 20.0)
    rpcs[MAC2] = FakeShellyRpc(responses={"Switch.GetConfig": config(auto_off=True)})
    await make_system(
        [
            zone_data(subentry_id="stue"),
            zone_data("Bad", ("switch.bad",), ("sensor.bad",), subentry_id="bad"),
        ]
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is None
    other = ir.async_get(hass).async_get_issue(DOMAIN, f"shelly_output_config_{MAC2}")
    assert other.translation_placeholders == {"device": "10.0.0.6", "channels": "0"}


async def test_fine_outputs_clear_an_old_issue(hass, make_system):
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="shelly_output_config",
        translation_placeholders={"device": "10.0.0.5", "channels": "0"},
        data={"entry_id": "sys1", "mac": MAC, "channels": [0]},
    )
    await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is None


async def test_check_errors_do_not_break_startup(hass, make_system, rpcs):
    rpcs[MAC] = FakeShellyRpc(fail={"Switch.GetConfig"})
    _, system = await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is None
    assert system.zones["stue"].is_open
    assert ("Switch.GetConfig", {"id": 0}) in rpcs[MAC].calls


async def test_one_unreachable_shelly_does_not_skip_the_others(hass, make_system, rpcs):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    add_shelly_switch(hass, "switch.bad", MAC2, 0)
    set_temp(hass, "sensor.stue", 20.0)
    set_temp(hass, "sensor.bad", 20.0)
    rpcs[MAC] = FakeShellyRpc(fail={"Switch.GetConfig"})
    rpcs[MAC2] = FakeShellyRpc(responses={"Switch.GetConfig": config(auto_off=True)})
    await make_system(
        [
            zone_data(subentry_id="stue"),
            zone_data("Bad", ("switch.bad",), ("sensor.bad",), subentry_id="bad"),
        ]
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is None
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"shelly_output_config_{MAC2}")


async def test_generic_relays_are_not_checked(hass, make_system, rpcs):
    add_generic_switch(hass, "switch.gang")
    set_temp(hass, "sensor.gang", 18.0)
    await make_system([zone_data("Gang", ("switch.gang",), ("sensor.gang",))])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert rpcs == {}


async def start_flow(hass):
    assert await async_setup_component(hass, "repairs", {})
    manager = repairs_flow_manager(hass)
    result = await manager.async_init(DOMAIN, data={"issue_id": ISSUE})
    return manager, result


async def test_fix_flow_sets_config_and_clears_issue(hass, make_system, rpcs):
    device = StatefulDevice(
        {0: config(initial_state="restore_last"), 1: config(auto_off=True)}
    )
    rpcs[MAC] = device
    await make_system([stue(hass), bad(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is not None

    manager, result = await start_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"
    assert result["description_placeholders"] == {
        "device": "10.0.0.5",
        "channels": "0, 1",
    }
    assert method_calls(device, "Switch.SetConfig") == []

    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert method_calls(device, "Switch.SetConfig") == [
        {"id": 0, "config": SET_SAFE},
        {"id": 1, "config": SET_SAFE},
    ]
    assert device.configs == {0: SAFE, 1: SAFE}
    assert issue(hass) is None


async def test_fix_flow_leaves_good_channels_alone(hass, make_system, rpcs):
    device = StatefulDevice({0: config(), 1: config(auto_on=True)})
    rpcs[MAC] = device
    await make_system([stue(hass), bad(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)

    manager, result = await start_flow(hass)
    await manager.async_configure(result["flow_id"], {})
    assert method_calls(device, "Switch.SetConfig") == [{"id": 1, "config": SET_SAFE}]


async def test_fix_flow_aborts_and_keeps_issue_when_the_rpc_fails(
    hass, make_system, rpcs
):
    rpcs[MAC] = FakeShellyRpc(
        responses={"Switch.GetConfig": config(initial_state="restore_last")},
        fail={"Switch.SetConfig"},
    )
    await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)

    manager, result = await start_flow(hass)
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "fix_failed"
    assert issue(hass) is not None


async def test_fix_flow_aborts_when_the_device_still_reports_bad_config(
    hass, make_system, rpcs
):
    rpcs[MAC] = FakeShellyRpc(
        responses={"Switch.GetConfig": config(initial_state="restore_last")}
    )
    await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)

    manager, result = await start_flow(hass)
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "fix_failed"
    assert issue(hass) is not None


async def test_fix_flow_aborts_when_the_entry_is_gone(hass, make_system, rpcs):
    device = StatefulDevice({0: config(auto_off=True)})
    rpcs[MAC] = device
    entry, _ = await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)

    manager, result = await start_flow(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_gone"
    assert method_calls(device, "Switch.SetConfig") == []
    assert issue(hass) is not None


async def test_removing_the_entry_clears_the_issue(
    hass, make_system, rpcs, monkeypatch
):
    rpcs[MAC] = FakeShellyRpc(responses={"Switch.GetConfig": config(auto_off=True)})
    entry, _ = await make_system([stue(hass)])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue(hass) is not None
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert issue(hass) is None
