from datetime import timedelta

from custom_components.zone_heating_control.const import (
    CONF_CONTROL_MODE,
    CONF_CYCLE,
    CONF_HEATING_TYPE,
    CONF_HYSTERESIS,
    CONF_KI,
    CONF_KP,
    CONF_MAX_TEMP,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_MIN_PULSE,
    CONF_MIN_TEMP,
    CONF_NAME,
    CONF_PREHEAT,
    CONF_RELAYS,
    CONF_SENSORS,
    MODE_ADVANCED,
    MODE_DEFAULT,
    MODE_SIMPLE,
    PRESETS,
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
}


def test_missing_advanced_values_use_the_preset():
    cfg = ZoneConfig.from_subentry("z1", BASE)
    assert (cfg.cycle_s, cfg.min_pulse_s, cfg.preheat) == (
        1800,
        300,
        timedelta(minutes=150),
    )
    assert cfg.gains == Gains(40.0, 4.0) and cfg.hydronic is True
    assert cfg.subentry_id == "z1" and cfg.name == "Stue"
    assert cfg.sensors == ("sensor.t",) and cfg.relays == ("switch.r",)
    assert (cfg.min_temp, cfg.max_temp) == (5.0, 30.0)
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
    assert (cfg.min_temp, cfg.max_temp) == (5.0, 30.0)


def test_default_mode_resolves_from_system():
    assert ZoneConfig.from_subentry("z1", BASE).mode == MODE_ADVANCED
    cfg = ZoneConfig.from_subentry("z1", BASE, default_mode=MODE_SIMPLE)
    assert cfg.mode == MODE_SIMPLE
    data = {**BASE, CONF_CONTROL_MODE: MODE_DEFAULT}
    assert ZoneConfig.from_subentry("z1", data, MODE_SIMPLE).mode == MODE_SIMPLE
    assert ZoneConfig.from_subentry("z1", data, MODE_ADVANCED).mode == MODE_ADVANCED


def test_zone_mode_overrides_default():
    simple = {**BASE, CONF_CONTROL_MODE: MODE_SIMPLE}
    advanced = {**BASE, CONF_CONTROL_MODE: MODE_ADVANCED}
    assert ZoneConfig.from_subentry("z1", simple, MODE_ADVANCED).mode == MODE_SIMPLE
    assert ZoneConfig.from_subentry("z1", advanced, MODE_SIMPLE).mode == MODE_ADVANCED


def test_simple_defaults_come_from_preset():
    cfg = ZoneConfig.from_subentry("z1", BASE)
    assert (cfg.hysteresis, cfg.min_on_s, cfg.min_off_s) == (0.5, 300, 300)
    radiator = {**BASE, CONF_HEATING_TYPE: "radiator"}
    cfg = ZoneConfig.from_subentry("z1", radiator)
    assert (cfg.hysteresis, cfg.min_on_s, cfg.min_off_s) == (0.5, 180, 180)
    blank = {**radiator, CONF_HYSTERESIS: None, CONF_MIN_ON: None, CONF_MIN_OFF: None}
    cfg = ZoneConfig.from_subentry("z1", blank)
    assert (cfg.hysteresis, cfg.min_on_s, cfg.min_off_s) == (0.5, 180, 180)


def test_blank_hysteresis_is_half_a_degree_for_every_type():
    for heating_type in PRESETS:
        data = {**BASE, CONF_HEATING_TYPE: heating_type, CONF_HYSTERESIS: None}
        assert ZoneConfig.from_subentry("z1", data).hysteresis == 0.5, heating_type


def test_stored_hysteresis_is_kept():
    data = {**BASE, CONF_HYSTERESIS: 0.3}
    assert ZoneConfig.from_subentry("z1", data).hysteresis == 0.3


def test_simple_values_override_the_preset():
    data = {**BASE, CONF_HYSTERESIS: 0.8, CONF_MIN_ON: 2, CONF_MIN_OFF: 10}
    cfg = ZoneConfig.from_subentry("z1", data)
    assert (cfg.hysteresis, cfg.min_on_s, cfg.min_off_s) == (0.8, 120, 600)


def test_old_setback_keys_are_ignored():
    data = {**BASE, "setback_schedule": "schedule.stue", "setback_degrees": 3.0}
    cfg = ZoneConfig.from_subentry("z1", data)
    assert not hasattr(cfg, "schedule") and not hasattr(cfg, "setback")
    assert cfg.intervals == ()
