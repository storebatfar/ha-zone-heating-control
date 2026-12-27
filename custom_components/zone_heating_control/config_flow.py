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
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .const import (
    ACTUATOR_NC,
    ACTUATOR_NO,
    CONF_ACTUATOR,
    CONF_CONTROL_MODE,
    CONF_CYCLE,
    CONF_DEFAULT_MODE,
    CONF_FALLBACK_SHARE,
    CONF_FROST_TEMP,
    CONF_HEARTBEAT_TIMEOUT,
    CONF_HEATING_TYPE,
    CONF_HYSTERESIS,
    CONF_INTERVALS,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_NAME,
    CONF_PREHEAT,
    CONF_PUMP,
    CONF_PUMP_RUN_ON,
    CONF_PUMP_START_DELAY,
    CONF_RELAYS,
    CONF_SENSORS,
    CONF_SYSTEM_HEATING_TYPE,
    CONF_USE_WATCHDOG,
    DOMAIN,
    HEATING_MIX,
    MAX_INTERVALS,
    MODE_ADVANCED,
    MODE_DEFAULT,
    MODE_SIMPLE,
    PRESETS,
    SUBENTRY_ZONE,
    SYSTEM_DEFAULTS,
    ZONE_DEFAULTS,
    HeatingPreset,
)
from .schedule import Interval, overlap_day, parse_intervals, validate_intervals

CONF_HAS_PUMP = "has_pump"
SECTION_ADVANCED = "advanced"
ELECTRIC = "electric"
DEFAULT_HEATING_TYPE = "floor_concrete"
SYSTEM_HEATING_TYPES = [*PRESETS, HEATING_MIX]

PRESET_FIELDS = {
    CONF_CYCLE: "cycle_min",
    CONF_MIN_PULSE: "min_pulse_min",
    CONF_PREHEAT: "preheat_min",
    CONF_KP: "kp",
    CONF_KI: "ki",
    CONF_HYSTERESIS: "hysteresis",
    CONF_MIN_ON: "min_pulse_min",
    CONF_MIN_OFF: "min_pulse_min",
}
ADVANCED_KEYS = tuple(PRESET_FIELDS)

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
INTERVAL_SECTIONS = tuple(f"interval_{n}" for n in range(1, MAX_INTERVALS + 1))
INTERVAL_ENABLED = "enabled"
INTERVAL_START = "start"
INTERVAL_END = "end"
INTERVAL_TEMPERATURE = "temperature"
INTERVAL_DAYS = "days"
# A new interval starts out as a night setback, the job the removed Schedule
# helper used to do, so enabling one gives a sensible example to adjust.
NEW_INTERVAL = {
    INTERVAL_ENABLED: False,
    INTERVAL_START: "22:00:00",
    INTERVAL_END: "06:00:00",
    INTERVAL_TEMPERATURE: 18.0,
    INTERVAL_DAYS: list(WEEKDAYS),
}

SYSTEM_KEYS = (
    CONF_SYSTEM_HEATING_TYPE,
    CONF_ACTUATOR,
    CONF_DEFAULT_MODE,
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


def _select(
    options: list[str], key: str, multiple: bool = False, dropdown: bool = False
) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            translation_key=key,
            multiple=multiple,
            mode=(
                selector.SelectSelectorMode.DROPDOWN
                if dropdown
                else selector.SelectSelectorMode.LIST
            ),
        )
    )


def _suggest(value: Any) -> dict[str, Any] | None:
    return None if value is None else {"suggested_value": value}


async def _texts(hass: HomeAssistant, category: str) -> dict[str, str]:
    found = await async_get_translations(hass, hass.config.language, category, [DOMAIN])
    prefix = f"component.{DOMAIN}.{category}."
    return {
        key.removeprefix(prefix): value
        for key, value in found.items()
        if key.startswith(prefix)
    }


class _SystemSteps:
    """The system screens, shared by first setup and the options flow."""

    hass: HomeAssistant
    _data: dict[str, Any]
    _has_pump: bool

    def _initial(self) -> Mapping[str, Any]:
        raise NotImplementedError

    def _zone_relays(self) -> set[str]:
        return set()

    def _begin(self) -> None:
        initial = self._initial()
        self._data = {key: initial.get(key) for key in SYSTEM_KEYS}
        self._has_pump = bool(initial[CONF_HAS_PUMP])

    def _type_field(self) -> dict[Any, Any]:
        return {
            vol.Required(
                CONF_SYSTEM_HEATING_TYPE, default=self._data[CONF_SYSTEM_HEATING_TYPE]
            ): _select(SYSTEM_HEATING_TYPES, CONF_SYSTEM_HEATING_TYPE)
        }

    def _electric(self) -> bool:
        return self._data[CONF_SYSTEM_HEATING_TYPE] == ELECTRIC

    async def _after_type(self, user_input: dict[str, Any]) -> Any:
        self._data[CONF_SYSTEM_HEATING_TYPE] = user_input[CONF_SYSTEM_HEATING_TYPE]
        if self._electric():
            self._data[CONF_ACTUATOR] = ACTUATOR_NC
            return await self.async_step_control()
        return await self.async_step_valves()

    async def async_step_valves(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            self._data[CONF_ACTUATOR] = user_input[CONF_ACTUATOR]
            return await self.async_step_control()
        schema = vol.Schema(
            {
                vol.Required(CONF_ACTUATOR, default=self._data[CONF_ACTUATOR]): _select(
                    [ACTUATOR_NC, ACTUATOR_NO], CONF_ACTUATOR
                )
            }
        )
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="valves", data_schema=schema
        )

    async def async_step_control(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            self._data[CONF_DEFAULT_MODE] = user_input[CONF_DEFAULT_MODE]
            if self._electric():
                self._data[CONF_PUMP] = None
                return await self.async_step_safety()
            return await self.async_step_pump()
        texts = await _texts(self.hass, "config")
        advice = texts.get(f"advice.{self._data[CONF_SYSTEM_HEATING_TYPE]}", "")
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DEFAULT_MODE, default=self._data[CONF_DEFAULT_MODE]
                ): _select([MODE_SIMPLE, MODE_ADVANCED], CONF_DEFAULT_MODE)
            }
        )
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="control",
            data_schema=schema,
            description_placeholders={"advice": advice},
        )

    async def async_step_pump(self, user_input: dict[str, Any] | None = None) -> Any:
        if user_input is not None:
            self._has_pump = user_input[CONF_HAS_PUMP]
            if self._has_pump:
                return await self.async_step_pump_settings()
            self._data[CONF_PUMP] = None
            return await self.async_step_safety()
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HAS_PUMP, default=self._has_pump
                ): selector.BooleanSelector()
            }
        )
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="pump", data_schema=schema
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

    async def async_step_pump_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data.update(user_input)
            if user_input[CONF_PUMP] in self._zone_relays():
                errors[CONF_PUMP] = "pump_is_zone_relay"
            else:
                return await self.async_step_safety()
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="pump_settings", data_schema=self._pump_schema(), errors=errors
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
    VERSION = 2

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
            return await self._after_type(user_input)
        schema = vol.Schema(
            {vol.Required(CONF_NAME): selector.TextSelector(), **self._type_field()}
        )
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
            return await self._after_type(user_input)
        self._begin()
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(self._type_field())
        )

    def _finish(self) -> Any:
        return self.async_create_entry(data=dict(self._data))


class ZoneSubentryFlow(ConfigSubentryFlow):
    def __init__(self) -> None:
        self._subentry: ConfigSubentry | None = None
        self._zone: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._async_zone_step("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        self._subentry = self._get_reconfigure_subentry()
        return await self._async_zone_step("reconfigure", user_input)

    def _stored(self) -> Mapping[str, Any]:
        return self._subentry.data if self._subentry else {}

    async def _async_zone_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        errors: dict[str, str] = {}
        stored = self._stored()
        if user_input is not None:
            data = _flatten(user_input, stored)
            own_id = self._subentry.subentry_id if self._subentry else None
            errors = _validate(entry, data, own_id)
            if not errors:
                self._zone = data
                return await self.async_step_schedule()
            values: Mapping[str, Any] = data
        else:
            values = stored
        system_type = {**entry.data, **entry.options}.get(
            CONF_SYSTEM_HEATING_TYPE, HEATING_MIX
        )
        default_type = system_type if system_type in PRESETS else DEFAULT_HEATING_TYPE
        return self.async_show_form(
            step_id=step_id,
            data_schema=_zone_schema(
                values,
                default_type,
                show_effective=self._subentry is not None,
                expand=SECTION_ADVANCED in errors,
            ),
            errors=errors,
            description_placeholders={
                "defaults_table": await _defaults_table(self.hass)
            },
        )

    async def async_step_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            sections = [user_input.get(name) or {} for name in INTERVAL_SECTIONS]
            stored, errors, day = _check_intervals(
                sections, self._zone[CONF_MIN_TEMP], self._zone[CONF_MAX_TEMP]
            )
            if not errors:
                data = {**self._zone, CONF_INTERVALS: stored}
                if self._subentry is None:
                    return self.async_create_entry(title=data[CONF_NAME], data=data)
                return self.async_update_and_abort(
                    self._get_entry(), self._subentry, title=data[CONF_NAME], data=data
                )
            if day is not None:
                texts = await _texts(self.hass, "selector")
                placeholders["day"] = texts.get(
                    f"weekday.options.{WEEKDAYS[day]}", WEEKDAYS[day]
                )
        else:
            existing = self._stored().get(CONF_INTERVALS) or []
            sections = [_form_interval(item) for item in existing[:MAX_INTERVALS]]
        sections = [*sections, *[{}] * (MAX_INTERVALS - len(sections))]
        return self.async_show_form(
            step_id="schedule",
            data_schema=_schedule_schema(sections, errors),
            errors=errors,
            description_placeholders=placeholders or None,
        )


def _matches(value: Any, preset: HeatingPreset | None, key: str) -> bool:
    return preset is not None and value == getattr(preset, PRESET_FIELDS[key])


def _flatten(
    user_input: Mapping[str, Any], stored: Mapping[str, Any]
) -> dict[str, Any]:
    data = {key: value for key, value in user_input.items() if key != SECTION_ADVANCED}
    data[CONF_NAME] = data[CONF_NAME].strip()
    advanced = user_input.get(SECTION_ADVANCED) or {}
    preset = PRESETS[data[CONF_HEATING_TYPE]]
    old_preset = PRESETS.get(stored.get(CONF_HEATING_TYPE, ""))
    for key in ADVANCED_KEYS:
        value = advanced.get(key)
        # A value that equals the type's default is stored blank so it keeps
        # following the heating type. A blank field that was shown filled with
        # the old type's default stays blank when the type changes.
        untouched = stored.get(key) is None and _matches(value, old_preset, key)
        if value in (None, "") or _matches(value, preset, key) or untouched:
            value = None
        data[key] = value
    return data


def _effective(data: Mapping[str, Any], key: str) -> Any:
    found = data.get(key)
    if found is not None:
        return found
    return getattr(PRESETS[data[CONF_HEATING_TYPE]], PRESET_FIELDS[key])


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
    cycle = _effective(data, CONF_CYCLE)
    # The frontend only shows errors for top-level keys, so errors about fields
    # inside the Advanced section are reported on the section itself.
    if _effective(data, CONF_MIN_PULSE) * 2 >= cycle:
        errors[SECTION_ADVANCED] = "pulse_too_long"
    elif max(_effective(data, CONF_MIN_ON), _effective(data, CONF_MIN_OFF)) >= cycle:
        errors[SECTION_ADVANCED] = "min_on_too_long"
    return errors


def _zone_schema(
    values: Mapping[str, Any], default_type: str, show_effective: bool, expand: bool
) -> vol.Schema:
    def current(key: str, default: Any = None) -> Any:
        found = values.get(key)
        return default if found is None else found

    heating_type = current(CONF_HEATING_TYPE, default_type)
    resolved = {**values, CONF_HEATING_TYPE: heating_type}
    advanced_values = {
        key: _effective(resolved, key) if show_effective else values.get(key)
        for key in ADVANCED_KEYS
    }
    ranges = {
        CONF_CYCLE: (5, 120, 1, "min"),
        CONF_MIN_PULSE: (0.5, 30, 0.5, "min"),
        CONF_PREHEAT: (0, 600, 5, "min"),
        CONF_KP: (0, 300, 1, "%/°C"),
        CONF_KI: (0, 100, 0.5, "%/°C/h"),
        CONF_HYSTERESIS: (0.1, 3, 0.1, "°C"),
        CONF_MIN_ON: (0.5, 60, 0.5, "min"),
        CONF_MIN_OFF: (0.5, 60, 0.5, "min"),
    }
    advanced = vol.Schema(
        {
            vol.Optional(key, description=_suggest(advanced_values[key])): _number(
                *ranges[key]
            )
            for key in ADVANCED_KEYS
        }
    )
    customised = any(values.get(key) is not None for key in ADVANCED_KEYS)
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=current(CONF_NAME, vol.UNDEFINED)): (
                selector.TextSelector()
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
            vol.Required(CONF_HEATING_TYPE, default=heating_type): _select(
                list(PRESETS), CONF_HEATING_TYPE, dropdown=True
            ),
            vol.Required(
                CONF_CONTROL_MODE,
                default=current(CONF_CONTROL_MODE, ZONE_DEFAULTS[CONF_CONTROL_MODE]),
            ): _select([MODE_DEFAULT, MODE_SIMPLE, MODE_ADVANCED], CONF_CONTROL_MODE),
            vol.Required(
                CONF_MIN_TEMP,
                default=current(CONF_MIN_TEMP, ZONE_DEFAULTS[CONF_MIN_TEMP]),
            ): _number(0, 35, 0.5, "°C"),
            vol.Required(
                CONF_MAX_TEMP,
                default=current(CONF_MAX_TEMP, ZONE_DEFAULTS[CONF_MAX_TEMP]),
            ): _number(5, 40, 0.5, "°C"),
            vol.Required(SECTION_ADVANCED): section(
                advanced, {"collapsed": not (customised or expand)}
            ),
        }
    )


async def _defaults_table(hass: HomeAssistant) -> str:
    texts = await _texts(hass, "config_subentries")
    names = await _texts(hass, "selector")
    separator = texts.get("zone.defaults_table.decimal_separator", ".")

    def label(key: str) -> str:
        return texts.get(f"zone.defaults_table.{key}", key)

    def number(value: float, unit: str = "") -> str:
        text = f"{value:g}".replace(".", separator)
        return f"{text} {unit}" if unit else text

    columns = (
        "heating_type",
        "cycle",
        "min_pulse",
        "preheat",
        "kp",
        "ki",
        "hysteresis",
    )
    lines = [
        "| " + " | ".join(label(column) for column in columns) + " |",
        "|" + "---|" * len(columns),
    ]
    for key, preset in PRESETS.items():
        cells = (
            names.get(f"heating_type.options.{key}", key),
            number(preset.cycle_min, "min"),
            number(preset.min_pulse_min, "min"),
            number(preset.preheat_min, "min"),
            number(preset.kp),
            number(preset.ki),
            number(preset.hysteresis, "°C"),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _form_interval(stored: Mapping[str, Any]) -> dict[str, Any]:
    def wall(value: Any) -> str:
        parsed = dt_util.parse_time(str(value))
        return parsed.strftime("%H:%M:%S") if parsed else str(value)

    return {
        INTERVAL_ENABLED: True,
        INTERVAL_START: wall(stored.get(INTERVAL_START)),
        INTERVAL_END: wall(stored.get(INTERVAL_END)),
        INTERVAL_TEMPERATURE: stored.get(INTERVAL_TEMPERATURE),
        INTERVAL_DAYS: [WEEKDAYS[day] for day in sorted(stored.get(INTERVAL_DAYS, []))],
    }


def _stored_interval(raw: Mapping[str, Any]) -> dict[str, Any]:
    def wall(value: Any) -> str:
        parsed = dt_util.parse_time(str(value))
        return parsed.strftime("%H:%M") if parsed else str(value)

    return {
        INTERVAL_START: wall(raw.get(INTERVAL_START)),
        INTERVAL_END: wall(raw.get(INTERVAL_END)),
        INTERVAL_TEMPERATURE: raw.get(INTERVAL_TEMPERATURE),
        INTERVAL_DAYS: sorted(
            WEEKDAYS.index(day) for day in raw.get(INTERVAL_DAYS) or ()
        ),
    }


def _check_intervals(
    sections: list[Mapping[str, Any]], min_temp: float, max_temp: float
) -> tuple[list[dict[str, Any]], dict[str, str], int | None]:
    stored: list[dict[str, Any]] = []
    numbers: list[int] = []
    intervals: list[Interval] = []
    for number, raw in enumerate(sections, start=1):
        if not raw.get(INTERVAL_ENABLED):
            continue
        item = _stored_interval(raw)
        for interval in parse_intervals([item]):
            stored.append(item)
            numbers.append(number)
            intervals.append(interval)
    errors: dict[str, str] = {}
    day: int | None = None
    for position, key in validate_intervals(intervals, min_temp, max_temp):
        name = INTERVAL_SECTIONS[numbers[position - 1] - 1]
        if name in errors:
            continue
        errors[name] = key
        if key == "overlap" and day is None:
            later = intervals[position - 1]
            day = next(
                (
                    found
                    for earlier in intervals[: position - 1]
                    if earlier.days and earlier.start != earlier.end
                    if (found := overlap_day(earlier, later)) is not None
                ),
                None,
            )
    return stored, errors, day


def _schedule_schema(
    sections: list[Mapping[str, Any]], errors: Mapping[str, str]
) -> vol.Schema:
    fields: dict[Any, Any] = {}
    for name, raw in zip(INTERVAL_SECTIONS, sections, strict=True):
        values = {**NEW_INTERVAL, **{k: v for k, v in raw.items() if v is not None}}
        inner = vol.Schema(
            {
                vol.Required(
                    INTERVAL_ENABLED, default=values[INTERVAL_ENABLED]
                ): selector.BooleanSelector(),
                vol.Required(
                    INTERVAL_START, default=values[INTERVAL_START]
                ): selector.TimeSelector(),
                vol.Required(
                    INTERVAL_END, default=values[INTERVAL_END]
                ): selector.TimeSelector(),
                vol.Required(
                    INTERVAL_TEMPERATURE, default=values[INTERVAL_TEMPERATURE]
                ): _number(5, 35, 0.5, "°C"),
                vol.Required(INTERVAL_DAYS, default=values[INTERVAL_DAYS]): _select(
                    list(WEEKDAYS), "weekday", multiple=True
                ),
            }
        )
        expanded = bool(values[INTERVAL_ENABLED]) or name in errors
        fields[vol.Optional(name)] = section(inner, {"collapsed": not expanded})
    return vol.Schema(fields)
