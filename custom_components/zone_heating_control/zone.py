"""Zone controller: time-proportional cycles driving a zone's relays."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Protocol

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    UnitOfTemperature,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    DEAD_HEAD_AFTER,
    DEAD_HEAD_WATTS,
    SENSOR_LOSS_AFTER,
    SHELLY_FULL_PULSE_MARGIN_S,
)
from .control import compute_share, open_seconds
from .relays import Relay
from .storage import ZoneRuntime
from .target import Mode, TargetInputs, TargetResult, effective_target
from .zone_config import ZoneConfig

_LOGGER = logging.getLogger(__name__)


class ZoneHost(Protocol):
    watch_only: bool
    fallback_share: float

    def target_inputs_base(self) -> dict[str, Any]:
        """season_on, frost_temp, vacation_on, vacation_target, vacation_return."""

    def zone_changed(self, zone: ZoneController) -> None:
        """Persist, update the pump and refresh entities."""


class ZoneController:
    def __init__(
        self,
        hass: HomeAssistant,
        host: ZoneHost,
        config: ZoneConfig,
        runtime: ZoneRuntime,
        relays: list[Relay],
        power_sensors: dict[str, str | None] | None = None,
    ) -> None:
        self._hass = hass
        self._host = host
        self._config = config
        self.runtime = runtime
        self._relays = relays
        self._power_sensors = power_sensors or {}

        self.result = TargetResult(None, Mode.OFF, False)
        self.share = 0.0
        self.is_open = False
        self.open_since: datetime | None = None
        self.problems: dict[str, list[str]] = {}

        self._lock = asyncio.Lock()
        self._running = False
        self._cycle_start: datetime | None = None
        self._last_cycle: datetime | None = None
        self._frost_latched = False
        self._close_token: object | None = None
        self._unsub_cycle: CALLBACK_TYPE | None = None
        self._unsub_close: CALLBACK_TYPE | None = None
        self._unsub_start: CALLBACK_TYPE | None = None
        self._unsub_schedule: CALLBACK_TYPE | None = None
        self._unsub_loss: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._started_at: datetime | None = None
        self._last_valid: datetime | None = None
        self._reading_ok = False
        self._had_reading = False
        self._listeners: list[Callable[[], None]] = []

    @property
    def config(self) -> ZoneConfig:
        return self._config

    @property
    def current_temperature(self) -> float | None:
        values = [
            value
            for entity_id in self._config.sensors
            if (value := self._read_temperature(entity_id)) is not None
        ]
        return sum(values) / len(values) if values else None

    @property
    def waiting_for_readings(self) -> bool:
        return self._running and not self._had_reading and "sensor" not in self.problems

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)

        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    async def async_start(self, delay_s: int = 0) -> None:
        self._running = True
        if self._config.schedule:
            self._unsub_schedule = async_track_state_change_event(
                self._hass, [self._config.schedule], self._schedule_changed
            )
        if delay_s > 0:
            self._unsub_start = async_call_later(
                self._hass, delay_s, self._start_after_delay
            )
            return
        await self._begin()

    async def async_stop(self) -> None:
        self._running = False
        self._cycle_start = None
        for name in (
            "_unsub_cycle",
            "_unsub_close",
            "_unsub_start",
            "_unsub_schedule",
            "_unsub_loss",
        ):
            unsub = getattr(self, name)
            if unsub is not None:
                unsub()
                setattr(self, name, None)
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._close_token = None

    async def async_set_target(self, value: float) -> None:
        self.runtime.target = min(
            max(float(value), self._config.min_temp), self._config.max_temp
        )
        await self.async_recalculate()

    async def async_set_hvac_on(self, on: bool) -> None:
        self.runtime.hvac_on = on
        await self.async_recalculate()

    async def async_recalculate(self, only_if_running: bool = False) -> None:
        async with self._lock:
            if only_if_running and not self._running:
                return
            now = dt_util.utcnow()
            self._evaluate(now, 0.0, persist=False)
            if self._cycle_start is not None:
                elapsed = (now - self._cycle_start).total_seconds()
                open_s = self._open_s()
                reopening = elapsed < open_s < elapsed + self._config.min_pulse_s
                if not (reopening and not self.is_open):
                    await self._drive(open_s, elapsed, now)
        self._notify()

    async def async_close_all(self) -> None:
        async with self._lock:
            self._cancel_close()
            self._mark_closed()
            await self._send(lambda relay: relay.close(), force=True)
        self._notify()

    async def _start_after_delay(self, _now: datetime) -> None:
        self._unsub_start = None
        await self._begin()

    async def _begin(self) -> None:
        now = dt_util.utcnow()
        self._started_at = now
        self._unsubs.append(
            async_track_state_change_event(
                self._hass, list(self._config.sensors), self._sensor_changed
            )
        )
        watched = [*(r.entity_id for r in self._relays)]
        watched += [p for p in self._power_sensors.values() if p]
        self._unsubs.append(
            async_track_state_change_event(self._hass, watched, self._health_event)
        )
        self._unsubs.append(
            async_track_time_interval(
                self._hass, self._health_tick, timedelta(seconds=30)
            )
        )
        self._check_health(now)

        temp = self.current_temperature
        self._note_reading(now, temp)
        if temp is not None:
            await self._run_cycle()
            return
        async with self._lock:
            self._evaluate(now, 0.0, persist=False)
            self._mark_closed()
            await self._send(lambda relay: relay.close())
            self._arm_loss_timer()
        self._notify()

    async def _run_cycle(
        self, _now: datetime | None = None, *, only_if_idle: bool = False
    ) -> None:
        async with self._lock:
            if not self._running:
                return
            if only_if_idle and self._cycle_start is not None:
                return
            now = dt_util.utcnow()
            self._cycle_start = now
            if self._unsub_cycle is not None:
                self._unsub_cycle()
            self._unsub_cycle = async_track_point_in_utc_time(
                self._hass,
                self._run_cycle,
                now + timedelta(seconds=self._config.cycle_s),
            )
            if self._last_cycle is None:
                dt_hours = 0.0
            else:
                dt_hours = (
                    min(
                        (now - self._last_cycle).total_seconds(),
                        2 * self._config.cycle_s,
                    )
                    / 3600
                )
            self._last_cycle = now
            self._evaluate(now, dt_hours, persist=True)
            await self._drive(self._open_s(), 0.0, now)
        self._notify()

    @callback
    def _schedule_changed(self, _event: Event) -> None:
        self._hass.async_create_task(self._async_recalculate_if_running())

    async def _async_recalculate_if_running(self) -> None:
        await self.async_recalculate(only_if_running=True)

    def _evaluate(self, now: datetime, dt_hours: float, *, persist: bool) -> None:
        temp = self.current_temperature
        self._note_reading(now, temp)
        schedule_on, next_event = self._read_schedule()
        result = effective_target(
            TargetInputs(
                now=now,
                zone_on=self.runtime.hvac_on,
                zone_target=self.runtime.target,
                current_temp=temp,
                frost_latched=self._frost_latched,
                schedule_on=schedule_on,
                schedule_next_event=next_event,
                setback_degrees=self._config.setback,
                preheat=self._config.preheat,
                **self._host.target_inputs_base(),
            )
        )
        self.result = result
        self._frost_latched = result.frost_latched
        if result.target is None:
            self.share = 0.0
            self._set_problem("sensor", None)
            return
        if temp is None:
            if self._sensor_lost(now):
                self.share = self._host.fallback_share
                self._set_problem("sensor", [])
            elif not self._had_reading:
                self.share = 0.0
            return
        self._set_problem("sensor", None)
        share, integral = compute_share(
            result.target - temp, self.runtime.integral, self._config.gains, dt_hours
        )
        self.share = share
        if persist:
            self.runtime.integral = integral
            self.runtime.integral_at = now

    def _note_reading(self, now: datetime, temp: float | None) -> None:
        if temp is not None:
            self._had_reading = True
            self._last_valid = now
            self._reading_ok = True
        elif self._reading_ok:
            self._last_valid = now
            self._reading_ok = False
            self._arm_loss_timer()

    def _loss_reference(self) -> datetime | None:
        return self._last_valid or self._started_at

    def _sensor_lost(self, now: datetime) -> bool:
        reference = self._loss_reference()
        return reference is not None and now - reference >= SENSOR_LOSS_AFTER

    def _arm_loss_timer(self) -> None:
        self._cancel_loss_timer()
        reference = self._loss_reference()
        if reference is None or not self._running:
            return
        self._unsub_loss = async_track_point_in_utc_time(
            self._hass, self._loss_due, reference + SENSOR_LOSS_AFTER
        )

    def _cancel_loss_timer(self) -> None:
        if self._unsub_loss is not None:
            self._unsub_loss()
            self._unsub_loss = None

    async def _loss_due(self, _now: datetime) -> None:
        self._unsub_loss = None
        if self.current_temperature is not None:
            return
        if self._cycle_start is None:
            await self._run_cycle(only_if_idle=True)
        else:
            await self.async_recalculate()

    def _set_problem(self, key: str, value: list[str] | None) -> bool:
        if self.problems.get(key) == value:
            return False
        if value is None:
            self.problems.pop(key, None)
        else:
            self.problems[key] = value
        return True

    @callback
    def _sensor_changed(self, _event: Event) -> None:
        temp = self.current_temperature
        self._note_reading(dt_util.utcnow(), temp)
        if temp is not None:
            self._cancel_loss_timer()
            if self._cycle_start is None:
                self._hass.async_create_task(self._run_cycle(only_if_idle=True))
            elif "sensor" in self.problems:
                self._hass.async_create_task(self._async_recalculate_if_running())
        for cb in list(self._listeners):
            cb()

    @callback
    def _health_event(self, _event: Event) -> None:
        if self._check_health(dt_util.utcnow()):
            self._notify()

    @callback
    def _health_tick(self, _now: datetime) -> None:
        if self._check_health(dt_util.utcnow()):
            self._notify()

    def _check_health(self, now: datetime) -> bool:
        unavailable = [r.entity_id for r in self._relays if r.state() is None]
        changed = self._set_problem("relay", unavailable or None)
        changed |= self._set_problem("actuator", self._dead_actuators(now) or None)
        return changed

    def _dead_actuators(self, now: datetime) -> list[str]:
        if self._host.watch_only:
            return []
        dead = []
        for relay in self._relays:
            power_id = self._power_sensors.get(relay.entity_id)
            if not power_id or relay.state() != STATE_ON:
                continue
            relay_state = self._hass.states.get(relay.entity_id)
            power_state = self._hass.states.get(power_id)
            if relay_state is None or power_state is None:
                continue
            if now - relay_state.last_changed < DEAD_HEAD_AFTER:
                continue
            try:
                watts = float(power_state.state)
            except ValueError:
                continue
            if math.isfinite(watts) and watts < DEAD_HEAD_WATTS:
                dead.append(relay.entity_id)
        return dead

    def _open_s(self) -> int:
        return open_seconds(self.share, self._config.cycle_s, self._config.min_pulse_s)

    async def _drive(self, open_s: int, elapsed: float, now: datetime) -> None:
        assert self._cycle_start is not None
        cycle_s = self._config.cycle_s
        self._cancel_close()
        if open_s <= elapsed:
            self._mark_closed()
            await self._send(lambda relay: relay.close())
            return

        full = open_s >= cycle_s
        if full:
            seconds = cycle_s + SHELLY_FULL_PULSE_MARGIN_S - elapsed
        else:
            seconds = open_s - elapsed
            token = object()
            self._close_token = token
            self._unsub_close = async_track_point_in_utc_time(
                self._hass,
                partial(self._close_due, token),
                self._cycle_start + timedelta(seconds=open_s),
            )
        remaining = max(1, round(seconds))
        self._mark_open(now)
        await self._send(lambda relay: relay.open_for(remaining))

    async def _close_due(self, token: object, _now: datetime) -> None:
        async with self._lock:
            if self._close_token is not token:
                return
            self._unsub_close = None
            self._close_token = None
            self._mark_closed()
            await self._send(lambda relay: relay.close())
        self._notify()

    def _cancel_close(self) -> None:
        if self._unsub_close is not None:
            self._unsub_close()
            self._unsub_close = None
        self._close_token = None

    def mark_closed(self) -> None:
        self._cancel_close()
        self._mark_closed()

    def _mark_open(self, now: datetime) -> None:
        if not self.is_open:
            self.open_since = now
        self.is_open = True

    def _mark_closed(self) -> None:
        self.is_open = False
        self.open_since = None

    async def _send(
        self, action: Callable[[Relay], Awaitable[None]], *, force: bool = False
    ) -> None:
        if self._host.watch_only and not force:
            return
        for relay in self._relays:
            try:
                await action(relay)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Zone %s: command to %s failed: %s",
                    self._config.name,
                    relay.entity_id,
                    err,
                )

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()
        self._host.zone_changed(self)

    def _read_temperature(self, entity_id: str) -> float | None:
        state = self._hass.states.get(entity_id)
        if state is None:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        if not math.isfinite(value):
            return None
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if unit in (UnitOfTemperature.FAHRENHEIT, UnitOfTemperature.KELVIN):
            return TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS)
        return value

    def _read_schedule(self) -> tuple[bool | None, datetime | None]:
        if not self._config.schedule:
            return None, None
        state: State | None = self._hass.states.get(self._config.schedule)
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None, None
        next_event = state.attributes.get("next_event")
        if isinstance(next_event, str):
            next_event = dt_util.parse_datetime(next_event)
        if not isinstance(next_event, datetime):
            next_event = None
        elif next_event.tzinfo is None:
            next_event = next_event.replace(tzinfo=dt_util.UTC)
        return state.state == STATE_ON, next_event
