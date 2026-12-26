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
        "schedule_on": None,
        "schedule_next_event": None,
        "setback_degrees": 2.0,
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


def test_setback_while_schedule_on():
    r = effective_target(
        base(schedule_on=True, schedule_next_event=NOW + timedelta(hours=6))
    )
    assert r == TargetResult(19.0, Mode.SETBACK, False)


def test_preheat_before_schedule_ends():
    r = effective_target(
        base(schedule_on=True, schedule_next_event=NOW + timedelta(minutes=149))
    )
    assert r == TargetResult(21.0, Mode.PREHEAT, False)


def test_preheat_boundary_is_inclusive():
    r = effective_target(
        base(schedule_on=True, schedule_next_event=NOW + timedelta(minutes=150))
    )
    assert r.mode is Mode.PREHEAT


def test_schedule_on_without_next_event_is_setback():
    assert effective_target(base(schedule_on=True)).mode is Mode.SETBACK


def test_schedule_off_is_normal():
    assert effective_target(base(schedule_on=False)).mode is Mode.NORMAL


def test_schedule_unavailable_means_no_setback():
    assert effective_target(base(schedule_on=None)).mode is Mode.NORMAL


def test_vacation_beats_schedule():
    r = effective_target(
        base(
            vacation_on=True,
            vacation_target=12.0,
            schedule_on=True,
            schedule_next_event=NOW + timedelta(hours=6),
        )
    )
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


def test_vacation_preheat_window_keeps_setback_from_schedule():
    r = effective_target(
        base(
            vacation_on=True,
            vacation_return=NOW + timedelta(minutes=100),
            schedule_on=True,
            schedule_next_event=NOW + timedelta(hours=6),
        )
    )
    assert r == TargetResult(19.0, Mode.SETBACK, False)


def test_vacation_target_never_below_frost():
    r = effective_target(base(vacation_on=True, vacation_target=4.0, frost_temp=5.0))
    assert r.target == 5.0


def test_vacation_does_not_heat_an_off_zone():
    assert effective_target(base(vacation_on=True, zone_on=False)).mode is Mode.OFF
