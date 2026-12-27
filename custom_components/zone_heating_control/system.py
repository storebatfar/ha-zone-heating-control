"""System controller: one heating system with its zones, pump and shared switches."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (
    ACTUATOR_NC,
    CONF_ACTUATOR,
    CONF_DEFAULT_MODE,
    CONF_FALLBACK_SHARE,
    CONF_FROST_TEMP,
    CONF_HEARTBEAT_TIMEOUT,
    CONF_PUMP,
    CONF_PUMP_RUN_ON,
    CONF_PUMP_START_DELAY,
    CONF_SYSTEM_HEATING_TYPE,
    CONF_USE_WATCHDOG,
    DOMAIN,
    HEARTBEAT_INTERVAL,
    INTEGRAL_MAX_AGE,
    SUBENTRY_ZONE,
    SYSTEM_DEFAULTS,
    ZONE_STAGGER_S,
)
from .device_check import find_bad_outputs, sync_issue
from .pump import PumpLogic
from .relays import (
    GenericRelay,
    Relay,
    ShellyRelay,
    async_close_relays,
    open_on_for,
)
from .shelly_discovery import (
    ShellyOutput,
    find_power_sensor,
    find_shelly_device,
    find_shelly_output,
)
from .shelly_rpc import ShellyRpc, ShellyRpcError
from .storage import RuntimeStore, SystemRuntime, ZoneRuntime
from .watchdog import (
    WatchdogConfig,
    WatchdogManager,
    WatchdogOutput,
    raise_failed_issue,
)
from .watchdog import issue_id as watchdog_issue_id
from .zone import ZoneController
from .zone_config import ZoneConfig

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class SystemSettings:
    actuator: str
    pump_switch: str | None
    pump_start_delay: timedelta
    pump_run_on: timedelta
    use_watchdog: bool
    fallback_share: float
    heartbeat_timeout: timedelta
    frost_temp: float | None
    system_heating_type: str
    default_mode: str

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> SystemSettings:
        merged: dict[str, Any] = {
            CONF_ACTUATOR: ACTUATOR_NC,
            CONF_PUMP: None,
            **SYSTEM_DEFAULTS,
            **entry.data,
            **entry.options,
        }
        frost = merged[CONF_FROST_TEMP]
        return cls(
            actuator=merged[CONF_ACTUATOR],
            pump_switch=merged[CONF_PUMP] or None,
            pump_start_delay=timedelta(minutes=merged[CONF_PUMP_START_DELAY]),
            pump_run_on=timedelta(minutes=merged[CONF_PUMP_RUN_ON]),
            use_watchdog=bool(merged[CONF_USE_WATCHDOG]),
            fallback_share=float(merged[CONF_FALLBACK_SHARE]),
            heartbeat_timeout=timedelta(minutes=merged[CONF_HEARTBEAT_TIMEOUT]),
            frost_temp=None if frost is None else float(frost),
            system_heating_type=merged[CONF_SYSTEM_HEATING_TYPE],
            default_mode=merged[CONF_DEFAULT_MODE],
        )


class DeviceRpc:
    """A Shelly's RPC client that follows the Shelly entry when the device moves."""

    def __init__(self, system: SystemController, mac: str) -> None:
        self._system = system
        self._mac = mac

    async def call(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        client = self._system.rpc_client(self._mac)
        try:
            return await client.call(method, params)
        except ShellyRpcError as err:
            if err.code is None:
                self._system.evict_rpc_client(self._mac, client)
            raise


class SystemController:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        rpc_factory: Callable[[ShellyOutput], ShellyRpc] | None = None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.settings = SystemSettings.from_entry(entry)
        self.runtime = SystemRuntime()
        self.zones: dict[str, ZoneController] = {}
        self.shelly_outputs: dict[str, ShellyOutput] = {}
        self._rpc_factory = rpc_factory
        self._rpcs: dict[str, DeviceRpc] = {}
        self._clients: dict[str, ShellyRpc] = {}
        self._store = RuntimeStore(hass, entry.entry_id)
        self._listeners: list[Callable[[], None]] = []
        self._pump = self._new_pump()
        self._stopped = False
        self._unsub_started: CALLBACK_TYPE | None = None
        self._unsub_pump: CALLBACK_TYPE | None = None
        self._unsub_vacation: CALLBACK_TYPE | None = None
        self._unsub_heartbeat: CALLBACK_TYPE | None = None
        self.watchdog = WatchdogManager(hass, entry.entry_id, self.rpc_for)
        self._watchdog_pushed: dict[str, WatchdogConfig] = {}
        self._watchdog_ready = False
        self._pending_removal: set[str] = set()
        self._beat_failing_since: dict[str, datetime] = {}
        self._heartbeat_busy = False
        self._unmanaged: dict[str, bool] = {}

    @property
    def watch_only(self) -> bool:
        return self.runtime.watch_only

    @property
    def fallback_share(self) -> float:
        return self.settings.fallback_share

    def target_inputs_base(self) -> dict[str, Any]:
        return {
            "season_on": self.runtime.season_on,
            "frost_temp": self.settings.frost_temp,
            "vacation_on": self.runtime.vacation_on,
            "vacation_target": self.runtime.vacation_target,
            "vacation_return": self.runtime.vacation_return,
        }

    def rpc_for(self, mac: str) -> DeviceRpc:
        rpc = self._rpcs.get(mac)
        if rpc is None:
            if self._find_device(mac) is None:
                raise KeyError(mac)
            rpc = self._rpcs[mac] = DeviceRpc(self, mac)
        return rpc

    def rpc_client(self, mac: str) -> ShellyRpc:
        client = self._clients.get(mac)
        if client is None:
            output = self._find_device(mac)
            if output is None:
                raise ShellyRpcError(None, f"Shelly {mac} is no longer known")
            if self._rpc_factory is not None:
                client = self._rpc_factory(output)
            else:
                client = ShellyRpc(
                    async_get_clientsession(self.hass),
                    output.host,
                    output.port,
                    output.password,
                )
            self._clients[mac] = client
        return client

    def evict_rpc_client(self, mac: str, client: ShellyRpc) -> None:
        if self._clients.get(mac) is client:
            del self._clients[mac]

    def _find_device(self, mac: str) -> ShellyOutput | None:
        device = find_shelly_device(self.hass, mac)
        if device is not None:
            return device
        return next((o for o in self.shelly_outputs.values() if o.mac == mac), None)

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)

        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    async def async_setup(self) -> None:
        self.runtime = await self._store.load()
        if self._vacation_return_passed():
            self._end_vacation()

        subentries = [
            sub
            for sub in self.entry.subentries.values()
            if sub.subentry_type == SUBENTRY_ZONE
        ]
        self.runtime.zones = {
            sub.subentry_id: self.runtime.zones.get(sub.subentry_id, ZoneRuntime())
            for sub in subentries
        }
        generic: list[str] = []
        managed: dict[str, bool] = {}
        for sub in subentries:
            config = ZoneConfig.from_subentry(
                sub.subentry_id, sub.data, default_mode=self.settings.default_mode
            )
            open_on = open_on_for(self.settings.actuator, config.hydronic)
            managed |= dict.fromkeys(config.relays, open_on)
            relays = [
                self._build_relay(entity_id, config) for entity_id in config.relays
            ]
            generic += [r.entity_id for r in relays if not r.is_shelly]
            self.zones[sub.subentry_id] = ZoneController(
                self.hass,
                self,
                config,
                self.runtime.zones[sub.subentry_id],
                relays,
                {
                    r.entity_id: find_power_sensor(self.hass, r.entity_id)
                    for r in relays
                },
            )
        self._unmanaged = {
            entity_id: open_on
            for entity_id, open_on in self.runtime.managed_relays.items()
            if entity_id not in managed
        }
        self.runtime.managed_relays = {**self._unmanaged, **managed}
        self._update_repair_issue(generic)
        self._arm_vacation_timer()
        self._start_watchdogs()
        self._unsub_started = async_at_started(self.hass, self._async_hass_started)

    async def async_shutdown(self) -> None:
        self._stopped = True
        for name in (
            "_unsub_started",
            "_unsub_pump",
            "_unsub_vacation",
            "_unsub_heartbeat",
        ):
            unsub = getattr(self, name)
            if unsub is not None:
                unsub()
                setattr(self, name, None)
        for zone in self.zones.values():
            await zone.async_stop()
        await self._store.save(self.runtime)

    async def async_set_season(self, on: bool) -> None:
        self.runtime.season_on = on
        if not on and not self.watch_only:
            for zone in self.zones.values():
                await zone.async_close_all()
        await self._async_changed()

    async def async_set_watch_only(self, on: bool) -> None:
        if on == self.runtime.watch_only:
            return
        if on:
            for zone in self.zones.values():
                await zone.async_close_all()
            # A pump left running with every loop closed would run dry until the
            # user leaves watch-only, so it is stopped before control is handed over.
            await self._async_drive_pump(False, force=True)
            self._beat_failing_since.clear()
            self.runtime.watch_only = True
            self._save_and_notify()
            return
        # Watch-only only tracked a virtual open state; the relays were closed when
        # it began, so the start delay and the minimum-pulse rule count from now.
        for zone in self.zones.values():
            zone.mark_closed()
        self._pump = self._new_pump()
        self.runtime.watch_only = False
        await self._async_changed()

    async def async_set_vacation(self, on: bool) -> None:
        self.runtime.vacation_on = on
        if not on or self._vacation_return_passed():
            self._end_vacation()
        if self.runtime.vacation_on:
            for zone in self.zones.values():
                zone.clear_hold()
        self._arm_vacation_timer()
        await self._async_changed()

    async def async_set_vacation_target(self, value: float) -> None:
        self.runtime.vacation_target = float(value)
        await self._async_changed()

    async def async_set_vacation_return(self, value: datetime | None) -> None:
        self.runtime.vacation_return = None if value is None else dt_util.as_utc(value)
        if self._vacation_return_passed():
            self._end_vacation()
        self._arm_vacation_timer()
        await self._async_changed()

    def _new_pump(self) -> PumpLogic | None:
        if not self.settings.pump_switch:
            return None
        return PumpLogic(self.settings.pump_start_delay, self.settings.pump_run_on)

    def zone_changed(self, zone: ZoneController) -> None:
        if self._stopped:
            return
        self._update_pump()
        self._save_and_notify()

    def _build_relay(self, entity_id: str, config: ZoneConfig) -> Relay:
        open_on = open_on_for(self.settings.actuator, config.hydronic)
        output = find_shelly_output(self.hass, entity_id)
        if output is None:
            return GenericRelay(self.hass, entity_id, open_on)
        self.shelly_outputs[entity_id] = output
        return ShellyRelay(
            self.hass, entity_id, open_on, output, self.rpc_for(output.mac)
        )

    def _update_repair_issue(self, generic: list[str]) -> None:
        issue_id = f"non_shelly_{self.entry.entry_id}"
        if not generic:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="non_shelly",
            translation_placeholders={"relays": ", ".join(generic)},
        )

    async def _async_hass_started(self, _hass: HomeAssistant) -> None:
        self._unsub_started = None
        await self._async_close_unmanaged()
        now = dt_util.utcnow()
        for zone in self.zones.values():
            runtime = zone.runtime
            if (
                runtime.integral_at is None
                or now - runtime.integral_at > INTEGRAL_MAX_AGE
            ):
                runtime.integral = 0.0
                runtime.integral_at = None
        for index, zone in enumerate(list(self.zones.values())):
            if self._stopped:
                return
            await zone.async_start(delay_s=index * ZONE_STAGGER_S)
        self.entry.async_create_background_task(
            self.hass, self._async_check_outputs(), "shelly output check"
        )

    async def _async_close_unmanaged(self) -> None:
        if not self._unmanaged:
            return
        if not self.watch_only:
            await async_close_relays(self.hass, self._unmanaged)
        for entity_id in self._unmanaged:
            self.runtime.managed_relays.pop(entity_id, None)
        self._unmanaged = {}
        self._store.schedule_save(self.runtime)

    async def _async_check_outputs(self) -> None:
        for mac in self._watchdog_macs():
            if self._stopped:
                return
            outputs = [o for o in self.shelly_outputs.values() if o.mac == mac]
            channels = sorted({o.channel for o in outputs})
            try:
                bad = await find_bad_outputs(self.rpc_for(mac), channels)
            except (KeyError, ShellyRpcError) as err:
                _LOGGER.warning("Could not check outputs on Shelly %s: %s", mac, err)
                continue
            sync_issue(self.hass, self.entry.entry_id, mac, outputs[0].host, bad)

    async def _async_changed(self) -> None:
        for zone in self.zones.values():
            await zone.async_recalculate()
        self._save_and_notify()

    def _save_and_notify(self) -> None:
        self._store.schedule_save(self.runtime)
        self._sync_watchdogs()
        for cb in list(self._listeners):
            cb()

    def _vacation_return_passed(self) -> bool:
        return (
            self.runtime.vacation_on
            and self.runtime.vacation_return is not None
            and self.runtime.vacation_return <= dt_util.utcnow()
        )

    def _end_vacation(self) -> None:
        self.runtime.vacation_on = False
        self.runtime.vacation_return = None

    def _arm_vacation_timer(self) -> None:
        if self._unsub_vacation is not None:
            self._unsub_vacation()
            self._unsub_vacation = None
        if self.runtime.vacation_on and self.runtime.vacation_return is not None:
            self._unsub_vacation = async_track_point_in_utc_time(
                self.hass, self._async_vacation_due, self.runtime.vacation_return
            )

    async def _async_vacation_due(self, _now: datetime) -> None:
        self._unsub_vacation = None
        self._end_vacation()
        await self._async_changed()

    def _update_pump(self) -> None:
        if self._pump is None or self._stopped:
            return
        now = dt_util.utcnow()
        open_times = [
            zone.open_since
            for zone in self.zones.values()
            if zone.config.hydronic and zone.is_open and zone.open_since is not None
        ]
        open_since = min(open_times) if open_times else None
        desired = self._pump.desired(open_since, now)
        if self._unsub_pump is not None:
            self._unsub_pump()
            self._unsub_pump = None
        due = self._pump.next_check(open_since, now)
        if due is not None:
            self._unsub_pump = async_track_point_in_utc_time(
                self.hass, self._pump_due, due
            )
        if not self.watch_only:
            self.entry.async_create_task(self.hass, self._async_drive_pump(desired))

    @callback
    def _pump_due(self, _now: datetime) -> None:
        self._unsub_pump = None
        self._update_pump()

    async def _async_drive_pump(self, on: bool, force: bool = False) -> None:
        pump = self.settings.pump_switch
        if pump is None or (not force and (self.watch_only or self._stopped)):
            return
        state = self.hass.states.get(pump)
        if state is None or state.state == (STATE_ON if on else STATE_OFF):
            return
        try:
            await self.hass.services.async_call(
                "switch",
                "turn_on" if on else "turn_off",
                {"entity_id": pump},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Pump command to %s failed: %s", pump, err)

    def _watchdog_macs(self) -> list[str]:
        return sorted({output.mac for output in self.shelly_outputs.values()})

    def _start_watchdogs(self) -> None:
        if not self.runtime.watchdog_macs and not self.settings.use_watchdog:
            return
        self.entry.async_create_task(
            self.hass, self._async_reconcile_watchdogs(), "watchdog reconcile"
        )
        self._unsub_heartbeat = async_track_time_interval(
            self.hass, self._heartbeat_due, HEARTBEAT_INTERVAL
        )

    async def _async_reconcile_watchdogs(self) -> None:
        keep = set(self._watchdog_macs()) if self.settings.use_watchdog else set()
        self._pending_removal = self.runtime.watchdog_macs - keep
        await self._async_retry_removals(first=True)
        self._store.schedule_save(self.runtime)
        self._watchdog_ready = True
        self._sync_watchdogs()

    async def _async_retry_removals(self, first: bool = False) -> None:
        for mac in sorted(self._pending_removal):
            if self._stopped:
                return
            try:
                self.rpc_for(mac)
            except KeyError:
                if first:
                    _LOGGER.warning(
                        "Shelly %s still has a watchdog script but can't be reached",
                        mac,
                    )
                continue
            if await self.watchdog.async_remove(mac):
                self._pending_removal.discard(mac)
                self.runtime.watchdog_macs.discard(mac)
                self._store.schedule_save(self.runtime)

    def _watchdog_config(self, mac: str) -> WatchdogConfig:
        outputs: list[WatchdogOutput] = []
        if self.runtime.season_on:
            for zone in self.zones.values():
                if not zone.runtime.hvac_on:
                    continue
                open_on = open_on_for(self.settings.actuator, zone.config.hydronic)
                for entity_id in zone.config.relays:
                    output = self.shelly_outputs.get(entity_id)
                    if output is not None and output.mac == mac:
                        outputs.append(
                            WatchdogOutput(output.channel, open_on, zone.config.cycle_s)
                        )
        return WatchdogConfig(
            outputs=tuple(sorted(outputs, key=lambda o: o.id)),
            share=round(self.settings.fallback_share),
            timeout_s=round(self.settings.heartbeat_timeout.total_seconds()),
            stand_down=not self.runtime.season_on or self.watch_only or not outputs,
        )

    def _sync_watchdogs(self) -> None:
        if not (self.settings.use_watchdog and self._watchdog_ready) or self._stopped:
            return
        now = dt_util.utcnow()
        for mac in self._watchdog_macs():
            config = self._watchdog_config(mac)
            if self._watchdog_pushed.get(mac) == config:
                continue
            self._watchdog_pushed[mac] = config
            report = mac not in self._beat_failing_since or self._beat_overdue(mac, now)
            self.entry.async_create_task(
                self.hass,
                self._async_push_watchdog(mac, config, report),
                f"watchdog {mac}",
            )

    async def _async_push_watchdog(
        self, mac: str, config: WatchdogConfig, report: bool
    ) -> None:
        ok = await self.watchdog.async_ensure(mac, config, report=report)
        if ok:
            self._beat_failing_since.pop(mac, None)
            if mac not in self.runtime.watchdog_macs:
                self.runtime.watchdog_macs.add(mac)
                self._store.schedule_save(self.runtime)
        elif self._watchdog_pushed.get(mac) == config:
            del self._watchdog_pushed[mac]

    def _beat_overdue(self, mac: str, now: datetime) -> bool:
        since = self._beat_failing_since.get(mac)
        return since is not None and now - since >= self.settings.heartbeat_timeout

    @callback
    def _heartbeat_due(self, _now: datetime) -> None:
        if self._stopped or self._heartbeat_busy or not self._watchdog_ready:
            return
        self._heartbeat_busy = True
        self.entry.async_create_background_task(
            self.hass, self._async_heartbeat(), "watchdog heartbeat"
        )

    async def _async_heartbeat(self) -> None:
        try:
            await self._async_retry_removals()
            managed = (
                self._watchdog_macs()
                if self.settings.use_watchdog and not self.watch_only
                else []
            )
            results = await self.watchdog.async_heartbeat(
                [*sorted(self._pending_removal), *managed]
            )
            if self._stopped:
                return
            now = dt_util.utcnow()
            for mac in managed:
                if results.get(mac):
                    self._beat_failing_since.pop(mac, None)
                    if mac in self._watchdog_pushed:
                        ir.async_delete_issue(self.hass, DOMAIN, watchdog_issue_id(mac))
                    continue
                # A deleted, crashed or factory-reset script never fails a config
                # push that doesn't happen, so a missed beat forces a fresh install.
                self._watchdog_pushed.pop(mac, None)
                self._beat_failing_since.setdefault(mac, now)
                if self._beat_overdue(mac, now):
                    raise_failed_issue(self.hass, mac, "No answer to the heartbeat")
            self._sync_watchdogs()
        finally:
            self._heartbeat_busy = False
