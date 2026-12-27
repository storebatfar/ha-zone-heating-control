"""Zone Heating Control: time-proportional zone heating for Shelly relays."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    ACTUATOR_NC,
    CONF_ACTUATOR,
    CONF_CONTROL_MODE,
    CONF_DEFAULT_MODE,
    CONF_HEATING_TYPE,
    CONF_INTERVALS,
    CONF_PUMP,
    CONF_RELAYS,
    CONF_SYSTEM_HEATING_TYPE,
    DOMAIN,
    HEATING_MIX,
    MODE_ADVANCED,
    MODE_DEFAULT,
    PRESETS,
    SUBENTRY_ZONE,
)
from .device_check import issue_id as output_config_issue_id
from .entity import zone_device_fields
from .relays import async_close_relays, open_on_for
from .shelly_discovery import ShellyOutput, find_shelly_device, find_shelly_output
from .shelly_rpc import ShellyRpc
from .storage import RuntimeStore
from .system import SystemController
from .watchdog import WatchdogManager, raise_leftover_issue
from .watchdog import issue_id as watchdog_issue_id

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.DATETIME,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ZoneHeatingConfigEntry = ConfigEntry[SystemController]


LEGACY_SETBACK_KEYS = ("setback_schedule", "setback_degrees")


def schedule_replaced_issue_id(entry_id: str) -> str:
    return f"schedule_replaced_{entry_id}"


async def async_migrate_entry(
    hass: HomeAssistant, entry: ZoneHeatingConfigEntry
) -> bool:
    if entry.version > 2:
        return False
    if entry.version == 1:
        had_schedule = False
        for subentry in list(entry.subentries.values()):
            if subentry.subentry_type != SUBENTRY_ZONE:
                continue
            data = {
                key: value
                for key, value in subentry.data.items()
                if key not in LEGACY_SETBACK_KEYS
            }
            had_schedule = had_schedule or bool(subentry.data.get("setback_schedule"))
            data[CONF_CONTROL_MODE] = MODE_DEFAULT
            data[CONF_INTERVALS] = []
            hass.config_entries.async_update_subentry(entry, subentry, data=data)
        # v2026.12.1 ran every zone with PWM on its own heating type, so the
        # migrated system keeps exactly that behaviour.
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_SYSTEM_HEATING_TYPE: HEATING_MIX,
                CONF_DEFAULT_MODE: MODE_ADVANCED,
            },
            version=2,
        )
        if had_schedule:
            ir.async_create_issue(
                hass,
                DOMAIN,
                schedule_replaced_issue_id(entry.entry_id),
                is_fixable=False,
                is_persistent=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key="schedule_replaced",
            )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ZoneHeatingConfigEntry) -> bool:
    registry = dr.async_get(hass)
    system_device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="storebatfar",
        model="Zone Heating Control",
    )
    for sub in entry.subentries.values():
        if sub.subentry_type != SUBENTRY_ZONE:
            continue
        zone_device = registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            config_subentry_id=sub.subentry_id,
            **zone_device_fields(sub.subentry_id, sub.data[CONF_NAME]),
        )
        registry.async_update_device(zone_device.id, via_device_id=system_device.id)
    if any(
        sub.data.get(CONF_INTERVALS)
        for sub in entry.subentries.values()
        if sub.subentry_type == SUBENTRY_ZONE
    ):
        ir.async_delete_issue(hass, DOMAIN, schedule_replaced_issue_id(entry.entry_id))
    controller = SystemController(hass, entry)
    entry.runtime_data = controller
    await controller.async_setup()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await controller.async_shutdown()
        raise
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ZoneHeatingConfigEntry
) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


async def async_remove_entry(
    hass: HomeAssistant, entry: ZoneHeatingConfigEntry
) -> None:
    store = RuntimeStore(hass, entry.entry_id)
    runtime = await store.load()
    recorded = runtime.watchdog_macs
    await store.remove()
    ir.async_delete_issue(hass, DOMAIN, f"non_shelly_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, schedule_replaced_issue_id(entry.entry_id))
    actuator = {**entry.data, **entry.options}.get(CONF_ACTUATOR, ACTUATOR_NC)
    relays = dict(runtime.managed_relays)
    outputs: dict[str, ShellyOutput] = {}
    for sub in entry.subentries.values():
        if sub.subentry_type != SUBENTRY_ZONE:
            continue
        preset = PRESETS.get(sub.data.get(CONF_HEATING_TYPE, ""))
        open_on = open_on_for(actuator, preset is None or preset.hydronic)
        for entity_id in sub.data.get(CONF_RELAYS, []):
            relays[entity_id] = open_on
            output = find_shelly_output(hass, entity_id)
            if output is not None:
                outputs.setdefault(output.mac, output)
    for mac in outputs:
        ir.async_delete_issue(hass, DOMAIN, output_config_issue_id(mac))
    for mac in recorded - set(outputs):
        if (device := find_shelly_device(hass, mac)) is not None:
            outputs[mac] = device
    manager = WatchdogManager(
        hass, entry.entry_id, lambda mac: _remove_rpc_factory(hass, outputs[mac])
    )
    for mac in sorted(recorded | set(outputs)):
        removed = mac in outputs and await manager.async_remove(mac)
        ir.async_delete_issue(hass, DOMAIN, watchdog_issue_id(mac))
        if not removed and mac in recorded:
            device = outputs[mac].host if mac in outputs else mac
            raise_leftover_issue(hass, mac, device)
    if not runtime.watch_only:
        await async_close_relays(hass, relays)
        await _async_pump_off(hass, {**entry.data, **entry.options}.get(CONF_PUMP))


async def _async_pump_off(hass: HomeAssistant, pump: str | None) -> None:
    if not pump:
        return
    try:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": pump}, blocking=True
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Could not turn off pump %s: %s", pump, err)


def _remove_rpc_factory(hass: HomeAssistant, output: ShellyOutput) -> ShellyRpc:
    return ShellyRpc(
        async_get_clientsession(hass), output.host, output.port, output.password
    )


async def _async_reload(hass: HomeAssistant, entry: ZoneHeatingConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
