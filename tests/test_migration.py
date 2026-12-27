"""Config entry migration from v2026.12.1 (version 1)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir

from custom_components.zone_heating_control import async_migrate_entry
from custom_components.zone_heating_control.const import DOMAIN

from .common import MAC, add_shelly_switch, make_entry, set_temp, zone_data


async def test_migration_from_v1(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    add_shelly_switch(hass, "switch.kok", MAC, 1)
    set_temp(hass, "sensor.stue", 20.0)
    set_temp(hass, "sensor.kok", 20.0)
    entry = make_entry(
        hass,
        [
            zone_data(
                subentry_id="stue",
                setback_schedule="schedule.nat",
                setback_degrees=2,
            ),
            zone_data(
                name="Køkken",
                subentry_id="kok",
                relays=("switch.kok",),
                sensors=("sensor.kok",),
                setback_schedule=None,
                setback_degrees=3,
            ),
        ],
        version=1,
        use_watchdog=False,
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == 2
    assert entry.data["system_heating_type"] == "mix"
    assert entry.data["default_control_mode"] == "advanced"
    for subentry_id in ("stue", "kok"):
        data = entry.subentries[subentry_id].data
        assert "setback_schedule" not in data
        assert "setback_degrees" not in data
        assert data["control_mode"] == "default"
        assert data["intervals"] == []
    assert entry.subentries["stue"].data["heating_type"] == "floor_concrete"
    assert entry.runtime_data.zones["stue"].config.mode == "advanced"

    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"schedule_replaced_{entry.entry_id}"
    )
    assert issue is not None
    assert issue.translation_key == "schedule_replaced"
    assert issue.severity is ir.IssueSeverity.WARNING
    assert not issue.is_fixable


async def test_migration_without_schedules_raises_no_issue(hass):
    entry = make_entry(
        hass,
        [zone_data(subentry_id="stue", setback_schedule=None, setback_degrees=2)],
        version=1,
    )
    assert await async_migrate_entry(hass, entry)
    assert entry.version == 2
    assert entry.subentries["stue"].data["intervals"] == []
    assert (
        ir.async_get(hass).async_get_issue(
            DOMAIN, f"schedule_replaced_{entry.entry_id}"
        )
        is None
    )


async def test_newer_version_is_refused(hass):
    entry = make_entry(hass, [], version=3)
    assert not await async_migrate_entry(hass, entry)


async def test_schedule_replaced_issue_clears_once_intervals_exist(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    issue_id = "schedule_replaced_sys1"
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="schedule_replaced",
    )
    interval = {"start": "22:00", "end": "06:00", "temperature": 19.0, "days": [0]}
    await make_system([zone_data(subentry_id="stue", intervals=[interval])])
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_schedule_replaced_issue_stays_without_intervals(hass, make_system):
    add_shelly_switch(hass, "switch.stue", MAC, 0)
    set_temp(hass, "sensor.stue", 20.0)
    issue_id = "schedule_replaced_sys1"
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="schedule_replaced",
    )
    await make_system([zone_data(subentry_id="stue", intervals=[])])
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
