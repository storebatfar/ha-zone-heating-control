import pytest

from custom_components.zone_heating_control.control import (
    Gains,
    compute_share,
    open_seconds,
)

G = Gains(kp=40.0, ki=4.0)


def test_proportional_only_with_zero_dt():
    assert compute_share(0.5, 0.0, G, 0.0) == (20.0, 0.0)


def test_integral_grows_while_below_target():
    share, integral = compute_share(1.0, 10.0, G, 0.5)
    assert integral == 12.0 and share == 52.0


def test_integral_freezes_when_saturated_high():
    share, integral = compute_share(3.0, 30.0, G, 1.0)
    assert share == 100.0 and integral == 30.0


def test_integral_holds_when_far_above_target():
    # An overshoot must not erase the share the room has learned.
    assert compute_share(-0.5, 20.0, G, 1.0) == (0.0, 20.0)


def test_integral_shrinks_when_slightly_above_target():
    share, integral = compute_share(-0.1, 20.0, G, 1.0)
    assert integral == pytest.approx(19.6) and share == pytest.approx(15.6)


@pytest.mark.parametrize(
    ("share", "expected"), [(5, 0), (20, 360), (95, 1800), (100, 1800), (0, 0)]
)
def test_open_seconds_rounds_to_whole_cycle_or_nothing(share, expected):
    assert open_seconds(share, 1800, 300) == expected
