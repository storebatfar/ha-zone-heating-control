from datetime import UTC, datetime, timedelta

from custom_components.zone_heating_control.pump import PumpLogic

T0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def P() -> PumpLogic:
    return PumpLogic(timedelta(minutes=3), timedelta(minutes=5))


def test_waits_for_start_delay():
    p = P()
    assert p.desired(T0, T0 + timedelta(minutes=2)) is False
    assert p.desired(T0, T0 + timedelta(minutes=3)) is True


def test_runs_on_after_last_loop_closes():
    p = P()
    p.desired(T0, T0 + timedelta(minutes=4))
    assert p.desired(None, T0 + timedelta(minutes=8)) is True
    assert p.desired(None, T0 + timedelta(minutes=9)) is False


def test_reopen_during_run_on_keeps_running():
    p = P()
    assert p.desired(T0, T0 + timedelta(minutes=3)) is True
    assert p.desired(None, T0 + timedelta(minutes=5)) is True
    assert p.desired(T0 + timedelta(minutes=6), T0 + timedelta(minutes=6)) is True
    assert p.desired(None, T0 + timedelta(minutes=10)) is True
    assert p.desired(None, T0 + timedelta(minutes=11)) is False


def test_never_started_pump_has_no_run_on():
    p = P()
    assert p.desired(T0, T0 + timedelta(minutes=1)) is False
    assert p.desired(None, T0 + timedelta(minutes=2)) is False
    assert p.desired(None, T0 + timedelta(hours=1)) is False
    assert p.next_check(None, T0 + timedelta(hours=1)) is None


def test_next_check_points_at_start_delay_and_run_on_end():
    p = P()
    assert p.next_check(None, T0) is None
    assert p.desired(T0, T0 + timedelta(minutes=1)) is False
    assert p.next_check(T0, T0 + timedelta(minutes=1)) == T0 + timedelta(minutes=3)
    assert p.desired(T0, T0 + timedelta(minutes=3)) is True
    assert p.next_check(T0, T0 + timedelta(minutes=3)) is None
    assert p.desired(None, T0 + timedelta(minutes=4)) is True
    assert p.next_check(None, T0 + timedelta(minutes=4)) == T0 + timedelta(minutes=8)
    assert p.desired(None, T0 + timedelta(minutes=8)) is False
    assert p.next_check(None, T0 + timedelta(minutes=8)) is None
