"""One thermostat per zone."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZoneHeatingConfigEntry
from .entity import ZoneEntity
from .system import SystemController
from .target import Mode
from .zone import ZoneController

# Vacation, frost and off targets are not what the user dials in, and a card
# change in those modes sets the normal temperature, so the card shows that.
SCHEDULED_MODES = (Mode.HOLD, Mode.INTERVAL, Mode.PREHEAT)

# Newer HA deprecates overriding target_temperature, current_temperature and
# temperature_unit in favour of native_* ones; HA 2026.2 only knows the old names.
NATIVE_TEMPERATURES = hasattr(ClimateEntity, "native_target_temperature")


def temperature_api(*, native: bool) -> type:
    if native:

        class NativeTemperatureApi:
            _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

            @property
            def native_target_temperature(self) -> float:
                return self.shown_target()

            @property
            def native_current_temperature(self) -> float | None:
                return self.shown_current()

        return NativeTemperatureApi

    class LegacyTemperatureApi:
        _attr_temperature_unit = UnitOfTemperature.CELSIUS

        @property
        def target_temperature(self) -> float:
            return self.shown_target()

        @property
        def current_temperature(self) -> float | None:
            return self.shown_current()

    return LegacyTemperatureApi


TemperatureApi = temperature_api(native=NATIVE_TEMPERATURES)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZoneHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    system = entry.runtime_data
    for subentry_id, zone in system.zones.items():
        async_add_entities([ZoneClimate(system, zone)], config_subentry_id=subentry_id)


class ZoneClimate(ZoneEntity, TemperatureApi, ClimateEntity):
    _attr_name = None
    _attr_hvac_modes: ClassVar[list[HVACMode]] = [HVACMode.HEAT, HVACMode.OFF]
    _attr_target_temperature_step = 0.5
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "climate")
        self._attr_min_temp = zone.config.min_temp
        self._attr_max_temp = zone.config.max_temp

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.system.add_listener(self.async_write_ha_state))

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.HEAT if self.zone.runtime.hvac_on else HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction:
        if self.zone.is_open and not self.system.watch_only:
            return HVACAction.HEATING
        if not self.zone.runtime.hvac_on or self.zone.result.mode is Mode.OFF:
            return HVACAction.OFF
        return HVACAction.IDLE

    def shown_target(self) -> float:
        result = self.zone.result
        if result.mode in SCHEDULED_MODES and result.target is not None:
            return result.target
        return self.zone.runtime.target

    def shown_current(self) -> float | None:
        return self.zone.current_temperature

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self.zone.result
        return {
            "normal_target": self.zone.runtime.target,
            "effective_target": result.target,
            "mode": result.mode.value,
            "active_interval": self.zone.active_interval,
            "hold_until": self.zone.hold_until,
            "share": round(self.zone.share, 1),
            "control_mode": self.zone.config.mode,
            "preheating": result.mode is Mode.PREHEAT,
            "test_mode": self.system.watch_only,
        }

    async def async_set_temperature(self, **kwargs: Any) -> None:
        mode = kwargs.get("hvac_mode")
        if mode is not None:
            await self.zone.async_set_hvac_on(mode == HVACMode.HEAT)
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.zone.async_set_target(temperature)
        elif mode is None:
            await self.zone.async_recalculate()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.zone.async_set_hvac_on(hvac_mode == HVACMode.HEAT)
