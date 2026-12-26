"""Config flow, options flow and zone subentries."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (
    ACTUATOR_NC,
    ACTUATOR_NO,
    CONF_ACTUATOR,
    CONF_CYCLE,
    CONF_FALLBACK_SHARE,
    CONF_FROST_TEMP,
    CONF_HEARTBEAT_TIMEOUT,
    CONF_HEATING_TYPE,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_NAME,
    CONF_PREHEAT,
    CONF_PUMP,
    CONF_PUMP_RUN_ON,
    CONF_PUMP_START_DELAY,
    CONF_RELAYS,
    CONF_SCHEDULE,
    CONF_SENSORS,
    CONF_SETBACK,
    CONF_USE_WATCHDOG,
    DOMAIN,
    PRESETS,
    SUBENTRY_ZONE,
    SYSTEM_DEFAULTS,
    ZONE_DEFAULTS,
)

CONF_HAS_PUMP = "has_pump"
SECTION_ADVANCED = "advanced"
ADVANCED_KEYS = (CONF_CYCLE, CONF_MIN_PULSE, CONF_PREHEAT, CONF_KP, CONF_KI)
DEFAULT_HEATING_TYPE = "floor_concrete"

SYSTEM_KEYS = (
    CONF_ACTUATOR,
    CONF_PUMP,
    CONF_PUMP_START_DELAY,
    CONF_PUMP_RUN_ON,
    CONF_USE_WATCHDOG,
    CONF_FALLBACK_SHARE,
    CONF_HEARTBEAT_TIMEOUT,
    CONF_FROST_TEMP,
)


def _number(low: float, high: float, step: float, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low,
            max=high,
            step=step,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _suggest(value: Any) -> dict[str, Any] | None:
    return None if value is None else {"suggested_value": value}


class _SystemSteps:
    """The three system screens, shared by first setup and the options flow."""

    _data: dict[str, Any]
    _has_pump: bool

    def _initial(self) -> Mapping[str, Any]:
        raise NotImplementedError

    def _zone_relays(self) -> set[str]:
        return set()

    def _begin(self) -> None:
        initial = self._initial()
        self._data = {key: initial.get(key) for key in SYSTEM_KEYS}
        self._has_pump = False

    def _first_schema(self, extra: dict[Any, Any]) -> vol.Schema:
        initial = self._initial()
        return vol.Schema(
            {
                **extra,
                vol.Required(
                    CONF_ACTUATOR, default=initial[CONF_ACTUATOR]
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[ACTUATOR_NC, ACTUATOR_NO],
                        translation_key=CONF_ACTUATOR,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(
                    CONF_HAS_PUMP, default=initial[CONF_HAS_PUMP]
                ): selector.BooleanSelector(),
            }
        )

    def _pump_schema(self) -> vol.Schema:
        data = self._data
        return vol.Schema(
            {
                vol.Required(
                    CONF_PUMP, description=_suggest(data[CONF_PUMP])
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="switch")
                ),
                vol.Required(
                    CONF_PUMP_START_DELAY, default=data[CONF_PUMP_START_DELAY]
                ): _number(0, 30, 1, "min"),
                vol.Required(CONF_PUMP_RUN_ON, default=data[CONF_PUMP_RUN_ON]): _number(
                    0, 60, 1, "min"
                ),
            }
        )

    def _safety_schema(self) -> vol.Schema:
        data = self._data
        return vol.Schema(
            {
                vol.Required(
                    CONF_USE_WATCHDOG, default=data[CONF_USE_WATCHDOG]
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_FALLBACK_SHARE, default=data[CONF_FALLBACK_SHARE]
                ): _number(0, 100, 1, "%"),
                vol.Required(
                    CONF_HEARTBEAT_TIMEOUT, default=data[CONF_HEARTBEAT_TIMEOUT]
                ): _number(5, 120, 1, "min"),
                vol.Optional(
                    CONF_FROST_TEMP, description=_suggest(data[CONF_FROST_TEMP])
                ): _number(0, 15, 0.5, "°C"),
            }
        )

    async def _after_first(self, user_input: dict[str, Any]) -> Any:
        self._data[CONF_ACTUATOR] = user_input[CONF_ACTUATOR]
        self._has_pump = user_input[CONF_HAS_PUMP]
        if self._has_pump:
            return await self.async_step_pump()  # type: ignore[attr-defined]
        self._data[CONF_PUMP] = None
        return await self.async_step_safety()

    async def async_step_pump(self, user_input: dict[str, Any] | None = None) -> Any:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data.update(user_input)
            if user_input[CONF_PUMP] in self._zone_relays():
                errors[CONF_PUMP] = "pump_is_zone_relay"
            else:
                return await self.async_step_safety()
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="pump", data_schema=self._pump_schema(), errors=errors
        )

    async def async_step_safety(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            self._data.update(user_input)
            self._data[CONF_FROST_TEMP] = user_input.get(CONF_FROST_TEMP)
            return self._finish()
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="safety", data_schema=self._safety_schema()
        )

    def _finish(self) -> Any:
        raise NotImplementedError


class ZoneHeatingConfigFlow(_SystemSteps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._name = ""
        self._begin()

    def _initial(self) -> Mapping[str, Any]:
        return {
            CONF_ACTUATOR: ACTUATOR_NC,
            CONF_PUMP: None,
            CONF_HAS_PUMP: False,
            **SYSTEM_DEFAULTS,
        }

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ZoneHeatingOptionsFlow:
        return ZoneHeatingOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ZONE: ZoneSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._name = user_input[CONF_NAME].strip()
            return await self._after_first(user_input)
        schema = self._first_schema({vol.Required(CONF_NAME): selector.TextSelector()})
        return self.async_show_form(step_id="user", data_schema=schema)

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(
            title=self._name, data={CONF_NAME: self._name, **self._data}
        )


class ZoneHeatingOptionsFlow(_SystemSteps, OptionsFlow):
    def _initial(self) -> Mapping[str, Any]:
        merged = {
            CONF_ACTUATOR: ACTUATOR_NC,
            CONF_PUMP: None,
            **SYSTEM_DEFAULTS,
            **self.config_entry.data,
            **self.config_entry.options,
        }
        return {**merged, CONF_HAS_PUMP: merged[CONF_PUMP] is not None}

    def _zone_relays(self) -> set[str]:
        return {
            relay
            for sub in self.config_entry.subentries.values()
            if sub.subentry_type == SUBENTRY_ZONE
            for relay in sub.data[CONF_RELAYS]
        }

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            return await self._after_first(user_input)
        self._begin()
        return self.async_show_form(step_id="init", data_schema=self._first_schema({}))

    def _finish(self) -> Any:
        return self.async_create_entry(data=dict(self._data))


class ZoneSubentryFlow(ConfigSubentryFlow):
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._async_zone_step("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._async_zone_step(
            "reconfigure", user_input, self._get_reconfigure_subentry()
        )

    async def _async_zone_step(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        subentry: ConfigSubentry | None,
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _flatten(user_input)
            errors = _validate(entry, data, subentry.subentry_id if subentry else None)
            if not errors:
                if subentry is None:
                    return self.async_create_entry(title=data[CONF_NAME], data=data)
                return self.async_update_and_abort(
                    entry, subentry, title=data[CONF_NAME], data=data
                )
            values: Mapping[str, Any] = data
        else:
            values = subentry.data if subentry else {}
        return self.async_show_form(
            step_id=step_id, data_schema=_zone_schema(values), errors=errors
        )


def _flatten(user_input: Mapping[str, Any]) -> dict[str, Any]:
    data = {key: value for key, value in user_input.items() if key != SECTION_ADVANCED}
    data[CONF_NAME] = data[CONF_NAME].strip()
    data.setdefault(CONF_SCHEDULE, None)
    advanced = user_input.get(SECTION_ADVANCED) or {}
    for key in ADVANCED_KEYS:
        value = advanced.get(key)
        data[key] = None if value in (None, "") else value
    return data


def _validate(
    entry: ConfigEntry, data: Mapping[str, Any], own_id: str | None
) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not data[CONF_SENSORS]:
        errors[CONF_SENSORS] = "no_sensors"
    relays = set(data[CONF_RELAYS])
    pump = entry.options.get(CONF_PUMP, entry.data.get(CONF_PUMP))
    taken = {
        relay
        for sub in entry.subentries.values()
        if sub.subentry_type == SUBENTRY_ZONE and sub.subentry_id != own_id
        for relay in sub.data[CONF_RELAYS]
    }
    if not relays:
        errors[CONF_RELAYS] = "no_relays"
    elif pump in relays:
        errors[CONF_RELAYS] = "relay_is_pump"
    elif relays & taken:
        errors[CONF_RELAYS] = "relay_in_use"
    if data[CONF_MIN_TEMP] >= data[CONF_MAX_TEMP]:
        errors[CONF_MIN_TEMP] = "min_above_max"
    preset = PRESETS[data[CONF_HEATING_TYPE]]
    cycle = data[CONF_CYCLE] if data[CONF_CYCLE] is not None else preset.cycle_min
    pulse = (
        data[CONF_MIN_PULSE]
        if data[CONF_MIN_PULSE] is not None
        else preset.min_pulse_min
    )
    if pulse * 2 >= cycle:
        errors[CONF_MIN_PULSE] = "pulse_too_long"
    return errors


def _zone_schema(values: Mapping[str, Any]) -> vol.Schema:
    def current(key: str, default: Any = None) -> Any:
        found = values.get(key)
        return default if found is None else found

    advanced_values = {key: values.get(key) for key in ADVANCED_KEYS}
    advanced = vol.Schema(
        {
            vol.Optional(
                CONF_CYCLE, description=_suggest(advanced_values[CONF_CYCLE])
            ): _number(5, 120, 1, "min"),
            vol.Optional(
                CONF_MIN_PULSE, description=_suggest(advanced_values[CONF_MIN_PULSE])
            ): _number(0.5, 30, 0.5, "min"),
            vol.Optional(
                CONF_PREHEAT, description=_suggest(advanced_values[CONF_PREHEAT])
            ): _number(0, 600, 5, "min"),
            vol.Optional(
                CONF_KP, description=_suggest(advanced_values[CONF_KP])
            ): _number(0, 300, 1, "%/°C"),
            vol.Optional(
                CONF_KI, description=_suggest(advanced_values[CONF_KI])
            ): _number(0, 100, 0.5, "%/°C/h"),
        }
    )
    schedule = values.get(CONF_SCHEDULE)
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=current(CONF_NAME, vol.UNDEFINED)): (
                selector.TextSelector()
            ),
            vol.Required(
                CONF_HEATING_TYPE,
                default=current(CONF_HEATING_TYPE, DEFAULT_HEATING_TYPE),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(PRESETS),
                    translation_key=CONF_HEATING_TYPE,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_SENSORS, default=current(CONF_SENSORS, vol.UNDEFINED)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="temperature", multiple=True
                )
            ),
            vol.Required(
                CONF_RELAYS, default=current(CONF_RELAYS, vol.UNDEFINED)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch", multiple=True)
            ),
            vol.Required(
                CONF_MIN_TEMP,
                default=current(CONF_MIN_TEMP, ZONE_DEFAULTS[CONF_MIN_TEMP]),
            ): _number(0, 35, 0.5, "°C"),
            vol.Required(
                CONF_MAX_TEMP,
                default=current(CONF_MAX_TEMP, ZONE_DEFAULTS[CONF_MAX_TEMP]),
            ): _number(5, 40, 0.5, "°C"),
            vol.Optional(
                CONF_SCHEDULE, description=_suggest(schedule)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="schedule")
            ),
            vol.Required(
                CONF_SETBACK, default=current(CONF_SETBACK, ZONE_DEFAULTS[CONF_SETBACK])
            ): _number(0.5, 5, 0.5, "°C"),
            vol.Required(SECTION_ADVANCED): section(
                advanced,
                {"collapsed": not any(v is not None for v in advanced_values.values())},
            ),
        }
    )
