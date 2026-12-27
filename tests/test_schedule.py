from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from custom_components.zone_heating_control.schedule import (
    Interval,
    active,
    next_change,
    occurrences,
    overlap_day,
    parse_intervals,
    validate_intervals,
)

CPH = ZoneInfo("Europe/Copenhagen")
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]


def local(*args, fold=0):
    return datetime(*args, tzinfo=CPH, fold=fold)


def raw(start, end, temperature=22.0, days=ALL_DAYS, **extra):
    return {
        "start": start,
        "end": end,
        "temperature": temperature,
        "days": days,
        **extra,
    }


def test_bedroom_example():
    intervals = parse_intervals([raw("16:00", "05:00")])

    assert active(intervals, local(2027, 1, 4, 17, 0)).temperature == 22
    assert active(intervals, local(2027, 1, 5, 4, 59)).temperature == 22
    assert active(intervals, local(2027, 1, 5, 5, 0)) is None

    when, temp, occ = next_change(intervals, local(2027, 1, 4, 10, 0), 21.0)
    assert (when, temp) == (local(2027, 1, 4, 16, 0), 22.0)
    assert occ.index == 1

    when, temp, occ = next_change(intervals, local(2027, 1, 4, 17, 0), 21.0)
    assert (when, temp, occ) == (local(2027, 1, 5, 5, 0), 21.0, None)


def test_midnight_crossing_belongs_to_start_day():
    intervals = parse_intervals([raw("22:00", "06:00", days=[4])])

    assert active(intervals, local(2027, 1, 9, 3, 0)) is not None
    assert active(intervals, local(2027, 1, 9, 23, 0)) is None
    assert active(intervals, local(2027, 1, 7, 23, 0)) is None


def test_next_change_skips_boundaries_without_temperature_change():
    intervals = parse_intervals([raw("06:00", "08:00"), raw("08:00", "10:00")])

    when, temp, occ = next_change(intervals, local(2027, 1, 4, 7, 0), 21.0)
    assert (when, temp, occ) == (local(2027, 1, 4, 10, 0), 21.0, None)


def test_next_change_reports_the_starting_interval_on_back_to_back_change():
    intervals = parse_intervals(
        [raw("06:00", "08:00", 22.0), raw("08:00", "10:00", 19.0)]
    )

    when, temp, occ = next_change(intervals, local(2027, 1, 4, 7, 0), 21.0)
    assert (when, temp, occ.index) == (local(2027, 1, 4, 8, 0), 19.0, 2)


def test_next_change_none_without_intervals():
    assert next_change((), local(2027, 1, 4, 7, 0), 21.0) is None


def test_overlap_rejected_on_shared_day():
    intervals = parse_intervals(
        [raw("06:00", "09:00", days=[0, 2]), raw("08:00", "10:00", days=[2, 4])]
    )

    assert validate_intervals(intervals, 5, 30) == [(2, "overlap")]
    assert overlap_day(intervals[0], intervals[1]) == 2


def test_overlap_across_midnight_into_next_week():
    intervals = parse_intervals(
        [raw("22:00", "06:00", days=[6]), raw("05:00", "07:00", days=[0])]
    )

    assert validate_intervals(intervals, 5, 30) == [(2, "overlap")]
    assert overlap_day(intervals[0], intervals[1]) == 0


def test_no_overlap_on_disjoint_days():
    intervals = parse_intervals(
        [raw("06:00", "09:00", days=[0, 1]), raw("08:00", "10:00", days=[2, 3])]
    )

    assert validate_intervals(intervals, 5, 30) == []
    assert overlap_day(intervals[0], intervals[1]) is None


def test_back_to_back_is_not_overlap():
    intervals = parse_intervals([raw("06:00", "08:00"), raw("08:00", "10:00")])

    assert validate_intervals(intervals, 5, 30) == []


def test_validate_same_start_end():
    intervals = parse_intervals([raw("06:00", "09:00"), raw("07:00", "07:00")])

    assert validate_intervals(intervals, 5, 30) == [(2, "same_start_end")]


def test_validate_no_days():
    intervals = parse_intervals([raw("06:00", "09:00", days=[])])

    assert validate_intervals(intervals, 5, 30) == [(1, "no_days")]


def test_validate_temp_range():
    intervals = parse_intervals(
        [
            raw("01:00", "02:00", 4.5),
            raw("03:00", "04:00", 5.0),
            raw("05:00", "06:00", 30.5),
        ]
    )

    assert validate_intervals(intervals, 5, 30) == [
        (1, "temp_out_of_range"),
        (3, "temp_out_of_range"),
    ]


def test_dst_spring_forward_boundary():
    """2027-03-28 02:00-03:00 does not exist in Copenhagen.

    A non-existent wall time is taken as the transition instant (03:00 CEST),
    the first moment the wall clock passes it, so an interval starting 02:30
    starts at 03:00 and one ending 02:30 ends at 03:00.
    """
    starts_in_gap = parse_intervals([raw("02:30", "05:00", days=[6])])
    (occ,) = occurrences(starts_in_gap, local(2027, 3, 28, 12, 0), 0, 0)
    assert occ.start.astimezone(UTC) == datetime(2027, 3, 28, 1, 0, tzinfo=UTC)
    assert occ.start.utcoffset() == timedelta(hours=2)
    assert occ.end - occ.start == timedelta(hours=2)
    assert active(starts_in_gap, local(2027, 3, 28, 3, 10)) is not None
    assert active(starts_in_gap, local(2027, 3, 28, 1, 59)) is None

    ends_in_gap = parse_intervals([raw("01:00", "02:30", days=[6])])
    (occ,) = occurrences(ends_in_gap, local(2027, 3, 28, 12, 0), 0, 0)
    assert occ.end.astimezone(UTC) == datetime(2027, 3, 28, 1, 0, tzinfo=UTC)

    overnight = parse_intervals([raw("22:00", "06:00", days=[5])])
    (occ,) = occurrences(overnight, local(2027, 3, 27, 23, 0), 0, 0)
    assert occ.end.astimezone(UTC) - occ.start.astimezone(UTC) == timedelta(hours=7)

    when, temp, _ = next_change(starts_in_gap, local(2027, 3, 28, 1, 0), 21.0)
    assert (when.astimezone(UTC), temp) == (
        datetime(2027, 3, 28, 1, 0, tzinfo=UTC),
        22.0,
    )


def test_dst_autumn_repeated_hour():
    """2027-10-31 02:00-03:00 happens twice in Copenhagen.

    An ambiguous wall time is taken as its first occurrence (CEST), so an
    interval starting 02:30 starts at the first 02:30 and covers the repeat.
    """
    intervals = parse_intervals([raw("02:30", "04:00", days=[6])])
    (occ,) = occurrences(intervals, local(2027, 10, 31, 12, 0), 0, 0)
    assert occ.start.astimezone(UTC) == datetime(2027, 10, 31, 0, 30, tzinfo=UTC)
    assert occ.end.astimezone(UTC) == datetime(2027, 10, 31, 3, 0, tzinfo=UTC)

    assert active(intervals, local(2027, 10, 31, 2, 15, fold=0)) is None
    assert active(intervals, local(2027, 10, 31, 2, 15, fold=1)) is not None

    overnight = parse_intervals([raw("22:00", "06:00", days=[5])])
    (occ,) = occurrences(overnight, local(2027, 10, 30, 23, 0), 0, 0)
    assert occ.end.astimezone(UTC) - occ.start.astimezone(UTC) == timedelta(hours=9)


def test_disabled_and_incomplete_items_skipped():
    intervals = parse_intervals(
        [
            raw("06:00", "08:00", 20.0, enabled=False),
            {"start": "09:00", "temperature": 22.0, "days": ALL_DAYS},
            raw("10:00", "nonsense"),
            raw("11:00", "12:00", None),
            raw("13:00:30", "14:00", 23.5, days=[1, 3], enabled=True),
        ]
    )

    assert intervals == (
        Interval(time(13, 0, 30), time(14, 0), 23.5, frozenset({1, 3})),
    )


def test_none_is_no_intervals():
    assert parse_intervals(None) == ()


def test_occurrences_sorted_and_indexed_by_position():
    intervals = parse_intervals([raw("18:00", "20:00", 19.0), raw("06:00", "08:00")])

    occs = occurrences(intervals, local(2027, 1, 4, 12, 0), 0, 0)
    assert [(o.index, o.start.hour) for o in occs] == [(2, 6), (1, 18)]
