"""Shelly watchdog script: install, configure, heartbeat, stand down and remove."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from homeassistant.helpers import issue_registry as ir

from custom_components import zone_heating_control
from custom_components.zone_heating_control.const import DOMAIN
from custom_components.zone_heating_control.shelly_rpc import ShellyRpcError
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
RELOAD = "zhcBeat();zhcReload()"
MAC2 = "AABBCCDDEEFF"
MAC3 = "112233445566"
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
    assert params(rpc, "Script.Eval") == [{"id": 1, "code": RELOAD}]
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
    assert {"id": 1, "code": RELOAD} in params(rpcs[MAC], "Script.Eval")
    await advance(hass, freezer, 61)
    assert {"id": 1, "code": "zhcBeat()"} in params(rpcs[MAC], "Script.Eval")


async def test_fresh_install_pushes_stand_down(hass, make_system, rpcs):
    await make_system([stue(hass)], fresh=True, use_watchdog=True)
    assert kvs_configs(rpcs[MAC])[-1]["stand_down"] is True


async def test_watchdog_off_removes_scripts(hass, make_system, rpcs):
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC]}, use_watchdog=False
    )
    assert "KVS.Set" not in methods(rpcs[MAC])
    assert params(rpcs[MAC], "Script.Delete") == [{"id": 1}]
    assert system.runtime.watchdog_macs == set()


async def test_failed_remove_keeps_device_recorded(hass, make_system, rpcs):
    rpcs[MAC].fail.add("Script.List")
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC]}, use_watchdog=False
    )
    assert system.runtime.watchdog_macs == {MAC}


async def test_orphaned_script_is_removed(hass, make_system, rpcs):
    add_shelly_switch(hass, "switch.old_loop", MAC2, 0)
    rpcs[MAC2] = FakeShellyRpc(responses=installed(script_id=7))
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC, MAC2]}, use_watchdog=True
    )
    assert params(rpcs[MAC2], "Script.Delete") == [{"id": 7}]
    assert params(rpcs[MAC2], "KVS.Delete") == [{"key": KVS_KEY}]
    assert "KVS.Set" not in methods(rpcs[MAC2])
    assert "Script.Delete" not in methods(rpcs[MAC])
    assert system.runtime.watchdog_macs == {MAC}


async def test_relay_moved_off_device_removes_its_script(hass, make_system, rpcs):
    entry, system = await make_system([stue(hass)], use_watchdog=True)
    assert system.runtime.watchdog_macs == {MAC}
    add_shelly_switch(hass, "switch.ny", MAC2, 0)
    set_temp(hass, "sensor.stue", 20.0)
    rpcs[MAC2] = FakeShellyRpc(responses=installed(script_id=2))
    sub = entry.subentries["stue"]
    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, "relays": ["switch.ny"]}
    )
    await hass.async_block_till_done()
    system = entry.runtime_data
    assert params(rpcs[MAC], "Script.Delete") == [{"id": 1}]
    assert "Script.Delete" not in methods(rpcs[MAC2])
    assert system.runtime.watchdog_macs == {MAC2}


async def test_unreachable_orphan_stays_recorded(hass, make_system, rpcs):
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC, MAC3]}, use_watchdog=True
    )
    assert system.runtime.watchdog_macs == {MAC, MAC3}


async def test_watchdog_never_installed_leaves_devices_alone(hass, make_system, rpcs):
    await make_system([stue(hass)], use_watchdog=False)
    assert set(methods(rpcs[MAC])) == {"Switch.Set", "Switch.GetConfig"}


async def test_install_is_remembered(hass, make_system, hass_storage, freezer):
    _, system = await make_system([stue(hass)], use_watchdog=True)
    assert system.runtime.watchdog_macs == {MAC}
    await advance(hass, freezer, 2)
    stored = hass_storage[f"{DOMAIN}.sys1"]["data"]
    assert stored["watchdog_macs"] == [MAC]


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


async def test_remove_entry_also_cleans_recorded_orphans(
    hass, make_system, rpcs, monkeypatch
):
    add_shelly_switch(hass, "switch.old_loop", MAC2, 0)
    rpcs[MAC2] = FakeShellyRpc(responses=installed(script_id=7), fail={"Script.Delete"})
    entry, _ = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC, MAC2]}, use_watchdog=True
    )
    assert entry.runtime_data.runtime.watchdog_macs == {MAC, MAC2}
    rpcs[MAC2].fail.clear()
    monkeypatch.setattr(
        zone_heating_control,
        "_remove_rpc_factory",
        lambda hass, output: rpcs[output.mac],
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert params(rpcs[MAC2], "Script.Delete")[-1] == {"id": 7}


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


async def test_leaving_watch_only_beats_every_device(hass, make_system, rpcs):
    rpcs[MAC2] = FakeShellyRpc(responses=installed(script_id=5))
    add_shelly_switch(hass, "switch.loft", MAC2, 0)
    set_temp(hass, "sensor.loft", 20.0)
    loft = zone_data("Loft", ("switch.loft",), ("sensor.loft",), subentry_id="loft")
    _, system = await make_system(
        [stue(hass), loft], runtime={"watch_only": True}, use_watchdog=True
    )
    rpcs[MAC].calls.clear()
    rpcs[MAC2].calls.clear()
    await system.async_set_watch_only(False)
    await hass.async_block_till_done()
    assert params(rpcs[MAC], "Script.Eval") == [{"id": 1, "code": RELOAD}]
    assert params(rpcs[MAC2], "Script.Eval") == [{"id": 5, "code": RELOAD}]


def eval_fails_for(script_id: int, code: int | None = -105):
    def respond(p: dict) -> dict:
        if p.get("id") == script_id:
            raise ShellyRpcError(code, "script not found")
        return {}

    return respond


def watchdog_issue(hass, mac: str = MAC):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"watchdog_failed_{mac}")


def leftover_issue(hass, mac: str = MAC):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"watchdog_leftover_{mac}")


async def test_heartbeat_reports_each_device(hass):
    rpc = FakeShellyRpc(responses=installed())
    other = FakeShellyRpc(responses=installed(script_id=2))
    clients = {MAC: rpc, MAC2: other}
    manager = WatchdogManager(hass, "e1", clients.__getitem__)
    await manager.async_ensure(MAC, CFG)
    await manager.async_ensure(MAC2, CFG)
    other.fail.add("Script.Eval")
    assert await manager.async_heartbeat([MAC, MAC2, MAC3]) == {
        MAC: True,
        MAC2: False,
        MAC3: False,
    }


async def test_missing_script_is_reinstalled_after_a_failed_heartbeat(
    hass, make_system, rpcs, freezer
):
    await make_system([stue(hass)], use_watchdog=True)
    rpc = rpcs[MAC]
    rpc.responses["Script.List"] = {"scripts": []}
    rpc.responses["Script.Create"] = {"id": 9}
    rpc.responses["Script.GetCode"] = {"data": "", "left": 0}
    rpc.responses["Script.Eval"] = eval_fails_for(1)
    rpc.calls.clear()
    await advance(hass, freezer, 61)
    assert params(rpc, "Script.Create") == [{"name": WATCHDOG_NAME}]
    assert params(rpc, "Script.Start") == [{"id": 9}]
    assert kvs_configs(rpc)[-1]["stand_down"] is False
    assert watchdog_issue(hass) is None

    rpc.calls.clear()
    await advance(hass, freezer, 61)
    assert params(rpc, "Script.Eval") == [{"id": 9, "code": "zhcBeat()"}]
    assert "Script.Create" not in methods(rpc)


async def test_sustained_heartbeat_failure_raises_issue_until_it_recovers(
    hass, make_system, rpcs, freezer
):
    await make_system([stue(hass)], use_watchdog=True)
    rpc = rpcs[MAC]
    rpc.fail |= {"Script.Eval", "Script.List"}
    for _ in range(15):
        await advance(hass, freezer, 60)
    assert watchdog_issue(hass) is None

    await advance(hass, freezer, 60)
    issue = watchdog_issue(hass)
    assert issue is not None
    assert issue.translation_key == "watchdog_failed"

    rpc.fail.clear()
    await advance(hass, freezer, 60)
    assert watchdog_issue(hass) is None
    assert kvs_configs(rpc)[-1]["stand_down"] is False


async def test_ensure_warning_logged_once_per_streak(hass, caplog):
    rpc = FakeShellyRpc(fail={"Script.List"})
    manager = WatchdogManager(hass, "e1", lambda mac: rpc)
    caplog.set_level(logging.DEBUG)

    def levels() -> list[str]:
        return [
            r.levelname
            for r in caplog.records
            if r.name.endswith(".watchdog") and MAC in r.getMessage()
        ]

    for _ in range(3):
        assert not await manager.async_ensure(MAC, CFG)
    assert levels() == ["WARNING", "DEBUG", "DEBUG"]

    rpc.fail.clear()
    rpc.responses.update(installed())
    assert await manager.async_ensure(MAC, CFG)
    caplog.clear()
    rpc.fail.add("Script.List")
    assert not await manager.async_ensure(MAC, CFG)
    assert levels() == ["WARNING"]


async def test_failed_remove_keeps_the_issue_and_warns(hass, caplog):
    rpc = FakeShellyRpc(responses=installed(), fail={"Script.Delete"})
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"watchdog_failed_{MAC}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="watchdog_failed",
    )
    manager = WatchdogManager(hass, "e1", lambda mac: rpc)
    assert not await manager.async_remove(MAC)
    assert watchdog_issue(hass) is not None
    assert "Script.Delete" in caplog.text
    assert any(r.levelname == "WARNING" for r in caplog.records)


async def test_unlisted_device_on_remove_warns(hass, caplog):
    rpc = FakeShellyRpc(fail={"Script.List"})
    assert not await WatchdogManager(hass, "e1", lambda mac: rpc).async_remove(MAC)
    assert [r.levelname for r in caplog.records if MAC in r.getMessage()] == ["WARNING"]


async def test_successful_remove_clears_leftover_issue(hass):
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"watchdog_leftover_{MAC}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="watchdog_leftover",
    )
    rpc = FakeShellyRpc(responses=installed())
    assert await WatchdogManager(hass, "e1", lambda mac: rpc).async_remove(MAC)
    assert leftover_issue(hass) is None


async def test_unconfirmed_removal_is_beaten_and_retried(
    hass, make_system, rpcs, freezer
):
    add_shelly_switch(hass, "switch.old_loop", MAC2, 0)
    rpcs[MAC2] = FakeShellyRpc(responses=installed(script_id=7), fail={"Script.Delete"})
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC, MAC2]}, use_watchdog=True
    )
    assert system.runtime.watchdog_macs == {MAC, MAC2}
    rpcs[MAC2].calls.clear()
    await advance(hass, freezer, 61)
    assert {"id": 7, "code": "zhcBeat()"} in params(rpcs[MAC2], "Script.Eval")
    assert params(rpcs[MAC2], "Script.Delete") == [{"id": 7}]
    assert "KVS.Set" not in methods(rpcs[MAC2])

    rpcs[MAC2].fail.clear()
    await advance(hass, freezer, 61)
    assert system.runtime.watchdog_macs == {MAC}
    rpcs[MAC2].calls.clear()
    await advance(hass, freezer, 61)
    assert rpcs[MAC2].calls == []


async def test_watchdog_off_still_retries_a_failed_removal(
    hass, make_system, rpcs, freezer
):
    rpcs[MAC].fail.add("Script.Delete")
    _, system = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC]}, use_watchdog=False
    )
    assert system.runtime.watchdog_macs == {MAC}
    await advance(hass, freezer, 61)
    assert {"id": 1, "code": "zhcBeat()"} in params(rpcs[MAC], "Script.Eval")
    rpcs[MAC].fail.clear()
    await advance(hass, freezer, 61)
    assert system.runtime.watchdog_macs == set()
    assert "KVS.Set" not in methods(rpcs[MAC])


async def test_removal_retry_also_runs_in_watch_only(hass, make_system, rpcs, freezer):
    rpcs[MAC].fail.add("Script.Delete")
    await make_system(
        [stue(hass)],
        runtime={"watchdog_macs": [MAC], "watch_only": True},
        use_watchdog=False,
    )
    rpcs[MAC].calls.clear()
    await advance(hass, freezer, 61)
    assert params(rpcs[MAC], "Script.Delete") == [{"id": 1}]
    assert {"id": 1, "code": "zhcBeat()"} in params(rpcs[MAC], "Script.Eval")


async def test_remove_entry_with_undeletable_script_raises_a_domain_issue(
    hass, make_system, rpcs, monkeypatch
):
    entry, _ = await make_system(
        [stue(hass)], runtime={"watchdog_macs": [MAC, MAC3]}, use_watchdog=True
    )
    rpcs[MAC].fail.add("Script.Delete")
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    issue = leftover_issue(hass)
    assert issue is not None
    assert issue.translation_key == "watchdog_leftover"
    assert issue.translation_placeholders == {
        "device": "10.0.0.5",
        "script": WATCHDOG_NAME,
    }
    assert leftover_issue(hass, MAC3).translation_placeholders == {
        "device": MAC3,
        "script": WATCHDOG_NAME,
    }
    assert watchdog_issue(hass) is None


async def test_remove_entry_without_leftovers_raises_no_issue(
    hass, make_system, rpcs, monkeypatch
):
    entry, _ = await make_system([stue(hass)], use_watchdog=True)
    monkeypatch.setattr(
        zone_heating_control, "_remove_rpc_factory", lambda hass, output: rpcs[MAC]
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert leftover_issue(hass) is None
