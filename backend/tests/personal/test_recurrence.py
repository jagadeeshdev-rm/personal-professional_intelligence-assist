from datetime import date

from apps.personal.recurrence import occurrences

START = date(2027, 3, 1)  # Monday


def test_daily():
    got = occurrences({"freq": "daily"}, START, None, date(2027, 3, 1), date(2027, 3, 3))
    assert got == [date(2027, 3, 1), date(2027, 3, 2), date(2027, 3, 3)]


def test_weekdays_skips_weekend():
    got = occurrences({"freq": "weekdays"}, START, None, date(2027, 3, 5), date(2027, 3, 9))
    assert got == [date(2027, 3, 5), date(2027, 3, 8), date(2027, 3, 9)]


def test_weekly_selected_days():
    got = occurrences({"freq": "weekly", "days": [0, 2]}, START, None, START, date(2027, 3, 14))
    assert got == [date(2027, 3, 1), date(2027, 3, 3), date(2027, 3, 8), date(2027, 3, 10)]


def test_every_other_week():
    got = occurrences(
        {"freq": "weekly", "interval": 2, "days": [0]}, START, None, START, date(2027, 3, 22)
    )
    assert got == [date(2027, 3, 1), date(2027, 3, 15)]


def test_custom_every_n_days():
    got = occurrences({"freq": "custom", "interval": 3}, START, None, START, date(2027, 3, 10))
    assert got == [date(2027, 3, 1), date(2027, 3, 4), date(2027, 3, 7), date(2027, 3, 10)]


def test_respects_start_and_end_dates():
    got = occurrences(
        {"freq": "daily"}, date(2027, 3, 3), date(2027, 3, 4), START, date(2027, 3, 10)
    )
    assert got == [date(2027, 3, 3), date(2027, 3, 4)]


def test_one_time_routine():
    assert occurrences({"freq": "once"}, START, None, START, date(2027, 3, 10)) == [START]


def test_invalid_rule_rejected():
    import pytest

    with pytest.raises(ValueError):
        occurrences({"freq": "hourly"}, START, None, START, START)
    with pytest.raises(ValueError):
        occurrences({"freq": "weekly", "days": [9]}, START, None, START, START)
    with pytest.raises(ValueError):
        occurrences({"freq": "daily", "interval": 0}, START, None, START, START)
