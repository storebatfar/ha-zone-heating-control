from datetime import UTC, datetime, timedelta

from custom_components.zone_heating_control.target import (
    Mode,
    TargetInputs,
    TargetResult,
    effective_target,
)

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def base(**overrides) -> TargetInputs:
    values = {
        "now": NOW,
        "season_on": True,
        "zone_on": True,
        "zone_target": 21.0,
        "current_temp": 20.0,
        "frost_temp": None,
        "frost_latched": False,
        "vacation_on": False,
        "vacation_target": 12.0,
        "vacation_return": None,
        "interval_temp": None,
        "hold_temp": None,
        "upcoming": None,
        "preheat": timedelta(minutes=150),
    }
    values.update(overrides)
    return TargetInputs(**values)


def test_normal():
    assert effective_target(base()) == TargetResult(21.0, Mode.NORMAL, False)


def test_zone_off_without_frost():
    assert effective_target(base(zone_on=False)).target is None


def test_season_off_without_frost():
    assert effective_target(base(season_on=False)).mode is Mode.OFF


def test_frost_latches_below_and_releases_above_hysteresis():
    r = effective_target(base(zone_on=False, frost_temp=5.0, current_temp=4.9))
    assert r == TargetResult(5.5, Mode.FROST, True)
    r = effective_target(
        base(zone_on=False, frost_temp=5.0, current_temp=5.3, frost_latched=True)
    )
    assert r.mode is Mode.FROST
    r = effective_target(
        base(zone_on=False, frost_temp=5.0, current_temp=5.5, frost_latched=True)
    )
    assert r == TargetResult(None, Mode.OFF, False)


def test_frost_season_off_also_latches():
    r = effective_target(base(season_on=False, frost_temp=5.0, current_temp=4.0))
    assert r == TargetResult(5.5, Mode.FROST, True)


def test_frost_latch_kept_when_temp_unknown():
    r = effective_target(
        base(zone_on=False, frost_temp=5.0, current_temp=None, frost_latched=True)
    )
    assert r == TargetResult(5.5, Mode.FROST, True)


def test_frost_not_latched_when_temp_unknown():
    r = effective_target(base(zone_on=False, frost_temp=5.0, current_temp=None))
    assert r == TargetResult(None, Mode.OFF, False)


def test_frost_does_not_latch_at_exactly_frost_temp():
    r = effective_target(base(zone_on=False, frost_temp=5.0, current_temp=5.0))
    assert r.mode is Mode.OFF


def test_active_zone_reports_latch_false():
    r = effective_target(base(frost_temp=5.0, current_temp=4.0, frost_latched=True))
    assert r == TargetResult(21.0, Mode.NORMAL, False)


def test_hold_beats_interval():
    r = effective_target(base(hold_temp=22.5, interval_temp=19.0))
    assert r == TargetResult(22.5, Mode.HOLD, False)


def test_interval_beats_normal():
    r = effective_target(base(interval_temp=22.0))
    assert r == TargetResult(22.0, Mode.INTERVAL, False)


def test_interval_may_be_lower_than_normal():
    r = effective_target(base(interval_temp=18.0))
    assert r == TargetResult(18.0, Mode.INTERVAL, False)


def test_preheat_only_for_increase():
    r = effective_target(
        base(upcoming=(NOW + timedelta(minutes=30), 19.0)),
    )
    assert r == TargetResult(21.0, Mode.NORMAL, False)


def test_preheat_inside_window():
    r = effective_target(base(upcoming=(NOW + timedelta(minutes=149), 22.0)))
    assert r == TargetResult(22.0, Mode.PREHEAT, False)


def test_preheat_boundary_is_inclusive():
    r = effective_target(base(upcoming=(NOW + timedelta(minutes=150), 22.0)))
    assert r.mode is Mode.PREHEAT


def test_no_preheat_outside_window():
    r = effective_target(base(upcoming=(NOW + timedelta(minutes=151), 22.0)))
    assert r == TargetResult(21.0, Mode.NORMAL, False)


def test_preheat_equal_temperature_is_not_preheat():
    r = effective_target(base(upcoming=(NOW + timedelta(minutes=30), 21.0)))
    assert r.mode is Mode.NORMAL


def test_preheat_compares_against_active_interval():
    soon = NOW + timedelta(minutes=30)
    r = effective_target(base(interval_temp=22.0, upcoming=(soon, 21.0)))
    assert r == TargetResult(22.0, Mode.INTERVAL, False)
    r = effective_target(base(interval_temp=19.0, upcoming=(soon, 21.0)))
    assert r == TargetResult(21.0, Mode.PREHEAT, False)


def test_hold_beats_preheat():
    r = effective_target(
        base(hold_temp=20.0, upcoming=(NOW + timedelta(minutes=30), 23.0))
    )
    assert r == TargetResult(20.0, Mode.HOLD, False)


def test_vacation_still_beats_hold():
    r = effective_target(base(vacation_on=True, hold_temp=22.5, interval_temp=19.0))
    assert r == TargetResult(12.0, Mode.VACATION, False)


def test_vacation_beats_interval():
    r = effective_target(base(vacation_on=True, interval_temp=22.0))
    assert r == TargetResult(12.0, Mode.VACATION, False)


def test_vacation_without_return_date_stays_vacation():
    r = effective_target(base(vacation_on=True))
    assert r == TargetResult(12.0, Mode.VACATION, False)


def test_vacation_preheat_before_return():
    r = effective_target(
        base(vacation_on=True, vacation_return=NOW + timedelta(minutes=100))
    )
    assert r == TargetResult(21.0, Mode.PREHEAT, False)


def test_vacation_before_preheat_window_is_vacation():
    r = effective_target(
        base(vacation_on=True, vacation_return=NOW + timedelta(minutes=151))
    )
    assert r.mode is Mode.VACATION


def test_vacation_return_window_uses_interval():
    r = effective_target(
        base(
            vacation_on=True,
            vacation_return=NOW + timedelta(minutes=100),
            interval_temp=19.0,
        )
    )
    assert r == TargetResult(19.0, Mode.INTERVAL, False)


def test_vacation_return_window_uses_hold():
    r = effective_target(
        base(
            vacation_on=True,
            vacation_return=NOW + timedelta(minutes=100),
            hold_temp=22.5,
        )
    )
    assert r == TargetResult(22.5, Mode.HOLD, False)


def test_vacation_target_never_below_frost():
    r = effective_target(base(vacation_on=True, vacation_target=4.0, frost_temp=5.0))
    assert r.target == 5.0


def test_vacation_does_not_heat_an_off_zone():
    assert effective_target(base(vacation_on=True, zone_on=False)).mode is Mode.OFF
