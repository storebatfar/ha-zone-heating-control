"""Zone sensors: share, the values in use, and the schedule."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import ZoneHeatingConfigEntry
from .const import DOMAIN, MAX_INTERVALS, MODE_ADVANCED, MODE_SIMPLE, PRESETS
from .entity import ZoneEntity
from .problem_text import problem_message
from .system import SystemController
from .target import Mode
from .texts import async_texts
from .zone import ZoneController

ACTIVE_INTERVAL_OPTIONS = [
    "normal",
    *(f"interval_{n}" for n in range(1, MAX_INTERVALS + 1)),
    "hold",
    "vacation",
    "preheat",
    "off",
    "frost",
]


@dataclass(frozen=True)
class ConfigValue:
    key: str
    value: Callable[[ZoneController], float | str]
    unit: str | None = None
    options: list[str] | None = None
    modes: tuple[str, ...] = (MODE_SIMPLE, MODE_ADVANCED)


CONFIG_VALUES = (
    ConfigValue(
        "control_mode",
        lambda zone: zone.config.mode,
        options=[MODE_SIMPLE, MODE_ADVANCED],
    ),
    ConfigValue(
        "heating_type",
        lambda zone: zone.config.heating_type,
        options=list(PRESETS),
    ),
    ConfigValue(
        "cycle_length",
        lambda zone: zone.config.cycle_s / 60,
        UnitOfTime.MINUTES,
        modes=(MODE_ADVANCED,),
    ),
    ConfigValue(
        "min_pulse",
        lambda zone: zone.config.min_pulse_s / 60,
        UnitOfTime.MINUTES,
        modes=(MODE_ADVANCED,),
    ),
    ConfigValue(
        "preheat_lead",
        lambda zone: zone.config.preheat.total_seconds() / 60,
        UnitOfTime.MINUTES,
    ),
    ConfigValue(
        "hysteresis",
        lambda zone: zone.config.hysteresis,
        UnitOfTemperature.CELSIUS,
        modes=(MODE_SIMPLE,),
    ),
    ConfigValue(
        "min_on_time",
        lambda zone: zone.config.min_on_s / 60,
        UnitOfTime.MINUTES,
        modes=(MODE_SIMPLE,),
    ),
    ConfigValue(
        "min_off_time",
        lambda zone: zone.config.min_off_s / 60,
        UnitOfTime.MINUTES,
        modes=(MODE_SIMPLE,),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZoneHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    system = entry.runtime_data
    registry = er.async_get(hass)
    for subentry_id, zone in system.zones.items():
        for value in CONFIG_VALUES:
            if zone.config.mode not in value.modes and (
                entity_id := registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{subentry_id}_{value.key}"
                )
            ):
                registry.async_remove(entity_id)
        async_add_entities(
            [
                ZoneShareSensor(system, zone),
                ZoneActiveIntervalSensor(system, zone),
                ZoneNextChangeSensor(system, zone),
                ZoneScheduleText(system, zone),
                ZoneStatusText(system, zone),
                *(
                    ZoneConfigSensor(system, zone, value)
                    for value in CONFIG_VALUES
                    if zone.config.mode in value.modes
                ),
            ],
            config_subentry_id=subentry_id,
        )


class ZoneShareSensor(ZoneEntity, SensorEntity):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "share"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "share")

    @property
    def native_value(self) -> float:
        return round(self.zone.share, 1)


class ZoneConfigSensor(ZoneEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, system: SystemController, zone: ZoneController, spec: ConfigValue
    ) -> None:
        super().__init__(system, zone, spec.key)
        self._spec = spec
        self._attr_translation_key = spec.key
        self._attr_native_unit_of_measurement = spec.unit
        if spec.options is not None:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = spec.options
        elif spec.unit == UnitOfTime.MINUTES:
            self._attr_device_class = SensorDeviceClass.DURATION

    @property
    def native_value(self) -> float | str:
        return self._spec.value(self.zone)


class ZoneActiveIntervalSensor(ZoneEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ACTIVE_INTERVAL_OPTIONS
    _attr_translation_key = "active_interval"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "active_interval")

    @property
    def native_value(self) -> str:
        mode = self.zone.result.mode
        if mode is Mode.INTERVAL:
            return f"interval_{self.zone.active_interval}"
        return mode.value


class ZoneNextChangeSensor(ZoneEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "next_change"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "next_change")

    @property
    def native_value(self) -> datetime | None:
        change = self.zone.shown_change
        return change[0] if change else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        change = self.zone.shown_change
        return {
            "temperature": change[1] if change else None,
            "status": self.zone.change_status,
        }


WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MONTH_KEYS = (
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
)
DATE_FROM_DAYS = 7


class ZoneScheduleText(ZoneEntity, SensorEntity):
    _attr_translation_key = "schedule_text"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "schedule_text")
        self._texts: dict[str, str] = {}

    async def async_added_to_hass(self) -> None:
        self._texts = await async_texts(self.hass, "exceptions")
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(
                self.hass, self._midnight, hour=0, minute=0, second=0
            )
        )

    async def _midnight(self, _now: datetime) -> None:
        self._texts = await async_texts(self.hass, "exceptions")
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        if not self._texts:
            return None
        if self.zone.result.mode is Mode.FROST:
            return self._texts["schedule_frost.message"]
        if self.zone.change_status == "off":
            return self._texts["schedule_off.message"]
        change = self.zone.shown_change
        if change is None:
            return self._texts["schedule_none.message"]
        at = dt_util.as_local(change[0])
        today = dt_util.now().date()
        values = {
            "time": at.strftime("%H:%M"),
            "temperature": self._temperature(change[1]),
        }
        if at.date() == today:
            key = "schedule_today"
        elif at.date() == today + timedelta(days=1):
            key = "schedule_tomorrow"
        elif (at.date() - today).days >= DATE_FROM_DAYS:
            key = "schedule_date"
            values["day"] = str(at.day)
            values["month"] = self._texts[
                f"month_short_{MONTH_KEYS[at.month - 1]}.message"
            ]
        else:
            key = "schedule_weekday"
            values["weekday"] = self._texts[
                f"weekday_short_{WEEKDAY_KEYS[at.weekday()]}.message"
            ]
        return self._texts[f"{key}.message"].format(**values)

    def _temperature(self, value: float) -> str:
        number = f"{round(value, 1):g}"
        point = self._texts["schedule_decimal_point.message"]
        return f"{number.replace('.', point)} °C"


STATE_MAX_LENGTH = 255


class ZoneStatusText(ZoneEntity, SensorEntity):
    _attr_translation_key = "status_text"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "status_text")
        self._texts: dict[str, str] = {}

    async def async_added_to_hass(self) -> None:
        self._texts = await async_texts(self.hass, "exceptions")
        await super().async_added_to_hass()

    def _message(self) -> str | None:
        return problem_message(self.hass, self._texts, self.zone.problems)

    @property
    def native_value(self) -> str | None:
        message = self._message()
        if message is not None and len(message) > STATE_MAX_LENGTH:
            return f"{message[: STATE_MAX_LENGTH - 1]}…"
        return message

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"message": self._message()}
