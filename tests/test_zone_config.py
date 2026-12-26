from datetime import timedelta

from custom_components.zone_heating_control.const import (
    CONF_CYCLE,
    CONF_HEATING_TYPE,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_NAME,
    CONF_PREHEAT,
    CONF_RELAYS,
    CONF_SCHEDULE,
    CONF_SENSORS,
    CONF_SETBACK,
)
from custom_components.zone_heating_control.control import Gains
from custom_components.zone_heating_control.zone_config import ZoneConfig

BASE = {
    CONF_NAME: "Stue",
    CONF_HEATING_TYPE: "floor_concrete",
    CONF_SENSORS: ["sensor.t"],
    CONF_RELAYS: ["switch.r"],
    CONF_MIN_TEMP: 5,
    CONF_MAX_TEMP: 30,
    CONF_SETBACK: 2.0,
}


def test_missing_advanced_values_use_the_preset():
    cfg = ZoneConfig.from_subentry("z1", BASE)
    assert (cfg.cycle_s, cfg.min_pulse_s, cfg.preheat) == (
        1800,
        300,
        timedelta(minutes=150),
    )
    assert cfg.gains == Gains(40.0, 4.0) and cfg.hydronic is True
    assert cfg.schedule is None
    assert cfg.subentry_id == "z1" and cfg.name == "Stue"
    assert cfg.sensors == ("sensor.t",) and cfg.relays == ("switch.r",)
    assert (cfg.min_temp, cfg.max_temp, cfg.setback) == (5.0, 30.0, 2.0)
    assert isinstance(cfg.min_temp, float)


def test_none_advanced_values_use_the_preset():
    data = {**BASE, CONF_CYCLE: None, CONF_KP: None, CONF_PREHEAT: None}
    cfg = ZoneConfig.from_subentry("z1", data)
    assert cfg.cycle_s == 1800 and cfg.gains.kp == 40.0
    assert cfg.preheat == timedelta(minutes=150)


def test_advanced_values_override_the_preset():
    data = {
        **BASE,
        CONF_CYCLE: 20,
        CONF_MIN_PULSE: 2,
        CONF_PREHEAT: 45,
        CONF_KP: 55,
        CONF_KI: 6,
    }
    cfg = ZoneConfig.from_subentry("z1", data)
    assert cfg.cycle_s == 1200 and cfg.min_pulse_s == 120
    assert cfg.preheat == timedelta(minutes=45)
    assert cfg.gains == Gains(55.0, 6.0)
    assert isinstance(cfg.gains.kp, float)


def test_zero_is_an_override_not_a_missing_value():
    cfg = ZoneConfig.from_subentry("z1", {**BASE, CONF_KI: 0, CONF_PREHEAT: 0})
    assert cfg.gains.ki == 0.0 and cfg.preheat == timedelta(0)


def test_electric_is_not_hydronic():
    cfg = ZoneConfig.from_subentry("z1", {**BASE, CONF_HEATING_TYPE: "electric"})
    assert cfg.hydronic is False and cfg.min_pulse_s == 60


def test_missing_basics_fall_back_to_zone_defaults():
    data = {
        CONF_NAME: "Stue",
        CONF_HEATING_TYPE: "radiator",
        CONF_SENSORS: ["sensor.t"],
        CONF_RELAYS: ["switch.r"],
    }
    cfg = ZoneConfig.from_subentry("z1", data)
    assert (cfg.min_temp, cfg.max_temp, cfg.setback, cfg.schedule) == (
        5.0,
        30.0,
        2.0,
        None,
    )


def test_schedule_is_kept():
    cfg = ZoneConfig.from_subentry("z1", {**BASE, CONF_SCHEDULE: "schedule.stue"})
    assert cfg.schedule == "schedule.stue"
