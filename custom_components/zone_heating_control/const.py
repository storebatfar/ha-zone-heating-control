"""Constants and heating presets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

DOMAIN = "zone_heating_control"

SUBENTRY_ZONE = "zone"

CONF_ACTUATOR = "actuator_type"
ACTUATOR_NC = "nc"
ACTUATOR_NO = "no"
CONF_PUMP = "pump_switch"
CONF_PUMP_START_DELAY = "pump_start_delay"
CONF_PUMP_RUN_ON = "pump_run_on"
CONF_USE_WATCHDOG = "use_watchdog"
CONF_FALLBACK_SHARE = "fallback_share"
CONF_HEARTBEAT_TIMEOUT = "heartbeat_timeout"
CONF_FROST_TEMP = "frost_temp"
CONF_SYSTEM_HEATING_TYPE = "system_heating_type"
CONF_DEFAULT_MODE = "default_control_mode"

HEATING_MIX = "mix"

MODE_SIMPLE = "simple"
MODE_ADVANCED = "advanced"
MODE_DEFAULT = "default"

MAX_INTERVALS = 3

CONF_NAME = "name"
CONF_HEATING_TYPE = "heating_type"
CONF_SENSORS = "sensors"
CONF_RELAYS = "relays"
CONF_MIN_TEMP = "min_temp"
CONF_MAX_TEMP = "max_temp"
CONF_CONTROL_MODE = "control_mode"
CONF_HYSTERESIS = "hysteresis"
CONF_MIN_ON = "min_on_minutes"
CONF_MIN_OFF = "min_off_minutes"
CONF_INTERVALS = "intervals"
CONF_CYCLE = "cycle_minutes"
CONF_MIN_PULSE = "min_pulse_minutes"
CONF_PREHEAT = "preheat_minutes"
CONF_KP = "kp"
CONF_KI = "ki"

SYSTEM_DEFAULTS: dict[str, Any] = {
    CONF_PUMP_START_DELAY: 3,
    CONF_PUMP_RUN_ON: 5,
    CONF_USE_WATCHDOG: True,
    CONF_FALLBACK_SHARE: 30,
    CONF_HEARTBEAT_TIMEOUT: 15,
    CONF_FROST_TEMP: None,
    CONF_SYSTEM_HEATING_TYPE: HEATING_MIX,
    CONF_DEFAULT_MODE: MODE_ADVANCED,
}

ZONE_DEFAULTS: dict[str, Any] = {
    CONF_MIN_TEMP: 5,
    CONF_MAX_TEMP: 30,
    CONF_CONTROL_MODE: MODE_DEFAULT,
    CONF_INTERVALS: [],
}

STORAGE_VERSION = 1


@dataclass(frozen=True)
class HeatingPreset:
    """Starting-point control tuning for one kind of heating.

    kp is in % per degree C of error, ki in % per degree C per hour.
    """

    cycle_min: int
    min_pulse_min: int
    preheat_min: int
    kp: float
    ki: float
    hydronic: bool
    hysteresis: float


SIMPLE_HYSTERESIS = 0.5

PRESETS: dict[str, HeatingPreset] = {
    "floor_concrete": HeatingPreset(30, 5, 150, 40.0, 4.0, True, SIMPLE_HYSTERESIS),
    "floor_light": HeatingPreset(20, 4, 60, 50.0, 8.0, True, SIMPLE_HYSTERESIS),
    "radiator": HeatingPreset(15, 3, 20, 60.0, 15.0, True, SIMPLE_HYSTERESIS),
    "electric": HeatingPreset(15, 1, 60, 50.0, 8.0, False, SIMPLE_HYSTERESIS),
}

SENSOR_LOSS_AFTER = timedelta(minutes=10)
DEAD_HEAD_AFTER = timedelta(minutes=2)
DEAD_HEAD_WATTS = 0.5
INTEGRAL_MAX_AGE = timedelta(hours=6)
HEARTBEAT_INTERVAL = timedelta(seconds=60)
SHELLY_FULL_PULSE_MARGIN_S = 60
FROST_HYSTERESIS = 0.5
DEFAULT_TARGET = 21.0
DEFAULT_VACATION_TARGET = 12.0
ZONE_STAGGER_S = 20
