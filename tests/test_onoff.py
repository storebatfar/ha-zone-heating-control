"""Simple on/off control logic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.zone_heating_control.onoff import OnOffLogic

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
LONG_AGO = NOW - timedelta(hours=1)


def logic() -> OnOffLogic:
    return OnOffLogic(0.3, timedelta(minutes=5), timedelta(minutes=4))


def test_opens_below_hysteresis_band():
    assert logic().decide(20.6, 21.0, False, LONG_AGO, NOW) is True
    assert logic().decide(20.6, 21.0, False, None, NOW) is True


def test_keeps_state_inside_band():
    assert logic().decide(20.8, 21.0, False, LONG_AGO, NOW) is False
    assert logic().decide(20.8, 21.0, True, LONG_AGO, NOW) is True
    assert logic().decide(20.7, 21.0, False, LONG_AGO, NOW) is False


def test_closes_at_target():
    assert logic().decide(21.0, 21.0, True, LONG_AGO, NOW) is False
    assert logic().decide(21.4, 21.0, True, LONG_AGO, NOW) is False


def test_min_on_delays_close():
    changed = NOW - timedelta(minutes=4)
    assert logic().decide(21.0, 21.0, True, changed, NOW) is True
    later = NOW + timedelta(minutes=1)
    assert logic().decide(21.0, 21.0, True, changed, later) is False


def test_min_off_delays_open():
    changed = NOW - timedelta(minutes=3)
    assert logic().decide(20.0, 21.0, False, changed, NOW) is False
    later = NOW + timedelta(minutes=1)
    assert logic().decide(20.0, 21.0, False, changed, later) is True


def test_target_none_closes_immediately():
    assert logic().decide(18.0, None, True, NOW, NOW) is False


def test_keeps_state_without_a_reading():
    assert logic().decide(None, 21.0, True, LONG_AGO, NOW) is True
    assert logic().decide(None, 21.0, False, LONG_AGO, NOW) is False


def test_next_check_at_min_time_expiry():
    changed = NOW - timedelta(minutes=4)
    assert logic().next_check(21.0, 21.0, True, changed, NOW) == changed + timedelta(
        minutes=5
    )
    changed = NOW - timedelta(minutes=1)
    assert logic().next_check(20.0, 21.0, False, changed, NOW) == changed + timedelta(
        minutes=4
    )
    assert logic().next_check(20.8, 21.0, True, changed, NOW) is None
    assert logic().next_check(21.0, 21.0, True, LONG_AGO, NOW) is None
    assert logic().next_check(21.0, None, True, changed, NOW) is None
    assert logic().next_check(None, 21.0, True, changed, NOW) is None
    assert logic().next_check(21.0, 21.0, True, None, NOW) is None
