"""Shelly watchdog script: install, configure, heartbeat, stand down and remove."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.helpers import issue_registry as ir

from custom_components import zone_heating_control
from custom_components.zone_heating_control.const import DOMAIN
from custom_components.zone_heating_control.watchdog import (
    KVS_KEY,
    WATCHDOG_NAME,
    WatchdogConfig,
    WatchdogManager,
    WatchdogOutput,
)

from .common import MAC, FakeShellyRpc, add_shelly_switch, set_temp, zone_data
from .test_zone_cycles import advance

PACKAGE = Path(__file__).parent.parent / "custom_components" / "zone_heating_control"
CODE = (PACKAGE / "watchdog.js").read_text(encoding="utf-8")
CFG = WatchdogConfig(
    outputs=(WatchdogOutput(id=0, on=True, cycle=1800),),
    share=30,
    timeout_s=900,
    stand_down=False,
)


def installed(running: bool = True, code: str = CODE, script_id: int = 1) -> dict:
    return {
        "Script.List": {
            "scripts": [
                {"id": 4, "name": "my_lights", "enable": True, "running": True},
                {
                    "id": script_id,
                    "name": WATCHDOG_NAME,
                    "enable": True,
                    "running": running,
                },
            ]
        },
        "Script.GetCode": {"data": code, "left": 0},
    }


def methods(rpc: FakeShellyRpc) -> list[str]:
    return [m for m, _ in rpc.calls]


def params(rpc: FakeShellyRpc, method: str) -> list[dict]:
    return [p for m, p in rpc.calls if m == method]


def kvs_configs(rpc: FakeShellyRpc) -> list[dict]:
    return [json.loads(p["value"]) for p in params(rpc, "KVS.Set")]


@pytest.fixture(autouse=True)
def device(rpcs):
    rpcs[MAC] = FakeShellyRpc(responses=installed())


def stue(hass, channel: int = 0):
    add_shelly_switch(hass, "switch.stue", MAC, channel)
    set_temp(hass, "sensor.stue", 20.0)
    return zone_data(subentry_id="stue")


def bad(hass, channel: int = 1):
    add_shelly_switch(hass, "switch.bad", MAC, channel)
    set_temp(hass, "sensor.bad", 20.0)
    return zone_data(
        "Bad",
        ("switch.bad",),
        ("sensor.bad",),
        subentry_id="bad",
        heating_type="radiator",
    )


async def test_ensure_creates_uploads_configures_and_starts(hass):
    rpc = FakeShellyRpc(
        responses={
            "Script.List": {"scripts": []},
            "Script.Create": {"id": 3},
            "Script.GetCode": {"data": "", "left": 0},
        }
    )
    ok = await WatchdogManager(hass, "e1", lambda mac: rpc).async_ensure(MAC, CFG)
    assert ok
    assert methods(rpc)[:2] == ["Script.List", "Script.Create"]
    assert params(rpc, "Script.Create") == [{"name": WATCHDOG_NAME}]
    puts = params(rpc, "Script.PutCode")
    assert "".join(p["code"] for p in puts) == CODE
    assert all(len(p["code"]) <= 1024 for p in puts)
    assert [p["append"] for p in puts] == [False] + [True] * (len(puts) - 1)
    assert all(p["id"] == 3 for p in puts)
    assert params(rpc, "Script.SetConfig") == [{"id": 3, "config": {"enable": True}}]
    kvs = params(rpc, "KVS.Set")
    assert kvs[0]["key"] == KVS_KEY
    assert json.loads(kvs[0]["value"]) == {
        "outputs": [{"id": 0, "on": True, "cycle": 1800}],
        "share": 30,
        "timeout_s": 900,
        "stand_down": False,
    }
    assert methods(rpc)[-1] == "Script.Start"
    assert params(rpc, "Script.Start") == [{"id": 3}]


async def test_code_is_read_in_chunks_before_comparing(hass):
    half = len(CODE) // 2
    pages = {0: {"data": CODE[:half], "left": len(CODE) - half}}
    pages[half] = {"data": CODE[half:], "left": 0}
    responses = installed()
    responses["Script.GetCode"] = lambda p: pages[p.get("offset", 0)]
    rpc = FakeShellyRpc(responses=responses)
    assert await WatchdogManager(hass, "e1", lambda mac: rpc).async_ensure(MAC, CFG)
    assert [p.get("offset", 0) for p in params(rpc, "Script.GetCode")] == [0, half]
    assert "Script.PutCode" not in methods(rpc)


async def test_outdated_code_is_stopped_and_replaced(hass):
    rpc = FakeShellyRpc(responses=installed(code="// old version"))
    assert await WatchdogManager(hass, "e1", lambda mac: rpc).async_ensure(MAC, CFG)
    order = methods(rpc)
    assert order.index("Script.Stop") < order.index("Script.PutCode")
    assert "Script.Create" not in order
    assert order[-1] == "Script.Start"


async def test_stop_failure_before_upload_is_ignored(hass):
    rpc = FakeShellyRpc(responses=installed(code="// old"), fail={"Script.Stop"})
    assert await WatchdogManager(hass, "e1", lambda mac: rpc).async_ensure(MAC, CFG)
    assert "Script.PutCode" in methods(rpc)


async def test_unchanged_code_is_not_reuploaded_and_running_script_reloads(hass):
    rpc = FakeShellyRpc(responses=installed(running=True))
    assert await WatchdogManager(hass, "e1", lambda mac: rpc).async_ensure(MAC, CFG)
    order = methods(rpc)
    assert "Script.PutCode" not in order
    assert "Script.Stop" not in order
    assert "Script.Start" not in order
    assert order[-1] == "Script.Eval"
    assert params(rpc, "Script.Eval") == [{"id": 1, "code": "zhcReload()"}]
    assert kvs_configs(rpc)[0]["share"] == 30


async def test_unchanged_code_not_running_is_started(hass):
    rpc = FakeShellyRpc(responses=installed(running=False))
    assert await WatchdogManager(hass, "e1", lambda mac: rpc).async_ensure(MAC, CFG)
    assert "Script.PutCode" not in methods(rpc)
    assert methods(rpc)[-1] == "Script.Start"


async def test_never_touches_other_scripts(hass):
    rpc = FakeShellyRpc(responses=installed(code="// old"))
    manager = WatchdogManager(hass, "e1", lambda mac: rpc)
    await manager.async_ensure(MAC, CFG)
    await manager.async_heartbeat()
    await manager.async_remove(MAC)
    for method, p in rpc.calls:
        if "id" in p:
            assert p["id"] == 1, method


async def test_create_failure_raises_repair_issue(hass):
    rpc = FakeShellyRpc(
        responses={"Script.List": {"scripts": []}}, fail={"Script.Create"}
    )
    manager = WatchdogManager(hass, "e1", lambda mac: rpc)
    assert not await manager.async_ensure(MAC, CFG)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"watchdog_failed_{MAC}")
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_key == "watchdog_failed"
    assert issue.translation_placeholders == {"error": "Script.Create failed"}

    rpc.fail.clear()
    rpc.responses["Script.Create"] = {"id": 2}
    rpc.responses["Script.GetCode"] = {"data": "", "left": 0}
    assert await manager.async_ensure(MAC, CFG)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"watchdog_failed_{MAC}") is None


async def test_heartbeat_evals_zhcbeat(hass):
    rpc = FakeShellyRpc(responses=installed())
    other = FakeShellyRpc(fail={"Script.List"})
    clients = {MAC: rpc, "AABBCCDDEEFF": other}
    manager = WatchdogManager(hass, "e1", clients.__getitem__)
    await manager.async_heartbeat()
    assert rpc.calls == []

    await manager.async_ensure(MAC, CFG)
    await manager.async_ensure("AABBCCDDEEFF", CFG)
    rpc.calls.clear()
    other.calls.clear()
    await manager.async_heartbeat()
    assert rpc.calls == [("Script.Eval", {"id": 1, "code": "zhcBeat()"})]
    assert other.calls == []


async def test_heartbeat_errors_are_swallowed(hass):
    rpc = FakeShellyRpc(responses=installed())
    manager = WatchdogManager(hass, "e1", lambda mac: rpc)
    await manager.async_ensure(MAC, CFG)
    rpc.fail.add("Script.Eval")
    await manager.async_heartbeat()


async def test_remove_stops_and_deletes_and_ignores_errors(hass):
    rpc = FakeShellyRpc(responses=installed(), fail={"Script.Stop"})
    await WatchdogManager(hass, "e1", lambda mac: rpc).async_remove(MAC)
    assert rpc.calls[1:] == [
        ("Script.Stop", {"id": 1}),
        ("Script.Delete", {"id": 1}),
        ("KVS.Delete", {"key": KVS_KEY}),
    ]


async def test_system_installs_watchdog_for_each_device(hass, make_system, rpcs):
    await make_system([stue(hass), bad(hass)], use_watchdog=True)
    cfg = kvs_configs(rpcs[MAC])[-1]
    assert cfg == {
        "outputs": [
            {"id": 0, "on": True, "cycle": 1800},
            {"id": 1, "on": True, "cycle": 900},
        ],
        "share": 30,
        "timeout_s": 900,
        "stand_down": False,
    }


async def test_no_normally_open_polarity_on_hydronic_loops(hass, make_system, rpcs):
    await make_system([stue(hass)], use_watchdog=True, actuator_type="no")
    assert kvs_configs(rpcs[MAC])[-1]["outputs"] == [
        {"id": 0, "on": False, "cycle": 1800}
    ]


async def test_season_off_pushes_stand_down(hass, make_system, rpcs):
    _, system = await make_system([stue(hass)], use_watchdog=True)
    await system.async_set_season(False)
    await hass.async_block_till_done()
    cfg = kvs_configs(rpcs[MAC])[-1]
    assert cfg["stand_down"] is True
    assert cfg["outputs"] == []

    await system.async_set_season(True)
    await hass.async_block_till_done()
    assert kvs_configs(rpcs[MAC])[-1]["stand_down"] is False


async def test_zone_off_drops_its_output(hass, make_system, rpcs):
    _, system = await make_system([stue(hass), bad(hass)], use_watchdog=True)
    await system.zones["bad"].async_set_hvac_on(False)
    await hass.async_block_till_done()
    cfg = kvs_configs(rpcs[MAC])[-1]
    assert cfg["outputs"] == [{"id": 0, "on": True, "cycle": 1800}]
    assert cfg["stand_down"] is False

    await system.zones["stue"].async_set_hvac_on(False)
    await hass.async_block_till_done()
    cfg = kvs_configs(rpcs[MAC])[-1]
    assert cfg == {**cfg, "outputs": [], "stand_down": True}


async def test_unchanged_config_is_not_pushed_again(hass, make_system, rpcs, freezer):
    await make_system([stue(hass)], use_watchdog=True)
    pushed = len(params(rpcs[MAC], "KVS.Set"))
    await advance(hass, freezer, 1800)
    assert len(params(rpcs[MAC], "KVS.Set")) == pushed


async def test_heartbeat_every_minute(hass, make_system, rpcs, freezer):
    await make_system([stue(hass)], use_watchdog=True)
    await advance(hass, freezer, 61)
    assert params(rpcs[MAC], "Script.Eval")[-1] == {"id": 1, "code": "zhcBeat()"}


async def test_watch_only_stops_heartbeats_and_stands_down(
    hass, make_system, rpcs, freezer
):
    _, system = await make_system([stue(hass)], use_watchdog=True)
    await system.async_set_watch_only(True)
    await hass.async_block_till_done()
    assert kvs_configs(rpcs[MAC])[-1]["stand_down"] is True

    rpcs[MAC].calls.clear()
    await advance(hass, freezer, 61)
    await advance(hass, freezer, 61)
    assert {"id": 1, "code": "zhcBeat()"} not in params(rpcs[MAC], "Script.Eval")

    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    assert kvs_configs(rpcs[MAC])[-1]["stand_down"] is False
    await advance(hass, freezer, 61)
    assert {"id": 1, "code": "zhcBeat()"} in params(rpcs[MAC], "Script.Eval")


async def test_fresh_install_pushes_stand_down(hass, make_system, rpcs):
    await make_system([stue(hass)], fresh=True, use_watchdog=True)
    assert kvs_configs(rpcs[MAC])[-1]["stand_down"] is True


async def test_watchdog_off_removes_scripts(hass, make_system, rpcs):
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_installed": True}, use_watchdog=False
    )
    assert "KVS.Set" not in methods(rpcs[MAC])
    assert params(rpcs[MAC], "Script.Delete") == [{"id": 1}]
    assert system.runtime.watchdog_installed is False


async def test_watchdog_never_installed_leaves_devices_alone(hass, make_system, rpcs):
    await make_system([stue(hass)], use_watchdog=False)
    assert set(methods(rpcs[MAC])) == {"Switch.Set"}


async def test_install_is_remembered(hass, make_system):
    _, system = await make_system([stue(hass)], use_watchdog=True)
    assert system.runtime.watchdog_installed is True


async def test_failed_install_raises_issue_via_system(hass, make_system, rpcs):
    rpcs[MAC] = FakeShellyRpc(
        responses={"Script.List": {"scripts": []}}, fail={"Script.Create"}
    )
    await make_system([stue(hass)], use_watchdog=True)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"watchdog_failed_{MAC}")


async def test_remove_entry_deletes_scripts(hass, make_system, rpcs, monkeypatch):
    entry, _ = await make_system([stue(hass)], use_watchdog=True)
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    rpcs[MAC].calls.clear()
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert params(rpcs[MAC], "Script.Delete") == [{"id": 1}]
    assert params(rpcs[MAC], "KVS.Delete") == [{"key": KVS_KEY}]


async def test_unload_keeps_scripts(hass, make_system, rpcs):
    entry, _ = await make_system([stue(hass)], use_watchdog=True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "Script.Delete" not in methods(rpcs[MAC])
    assert "Script.Stop" not in methods(rpcs[MAC])
    assert "KVS.Delete" not in methods(rpcs[MAC])


async def test_unload_stops_heartbeats(hass, make_system, rpcs, freezer):
    entry, _ = await make_system([stue(hass)], use_watchdog=True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    rpcs[MAC].calls.clear()
    await advance(hass, freezer, 121)
    assert rpcs[MAC].calls == []


def test_watchdog_js_defines_the_entry_points():
    assert "function zhcBeat" in CODE and "function zhcReload" in CODE
    assert f'"{KVS_KEY}"' in CODE
