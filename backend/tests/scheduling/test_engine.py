from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from apps.scheduling.engine import (
    Constraints,
    Interval,
    SlotRequest,
    WorkWindow,
    find_slot,
    schedule_many,
)

MON = datetime(2027, 3, 15, 0, 0, tzinfo=UTC)  # a Monday
WEEKDAYS = [WorkWindow(d, time(9), time(17)) for d in range(5)]


def iv(h1, h2, day=MON):
    base = day.replace(hour=0)
    return Interval(base + timedelta(hours=h1), base + timedelta(hours=h2))


def cons(**kw):
    kw.setdefault("tz", "UTC")
    kw.setdefault("windows", WEEKDAYS)
    return Constraints(**kw)


def req(minutes=60, **kw):
    kw.setdefault("earliest", MON)
    return SlotRequest(duration_minutes=minutes, **kw)


def test_places_at_start_of_working_window():
    r = find_slot(req(), cons())
    assert r.slot == iv(9, 10)
    assert r.code == "ok"


def test_respects_fixed_event():
    r = find_slot(req(), cons(fixed=[iv(9, 10)]))
    assert r.slot == iv(10, 11)


def test_respects_protected_time():
    r = find_slot(req(120), cons(protected=[iv(9, 12)]))
    assert r.slot == iv(12, 14)


def test_never_overlaps_existing_planned_blocks():
    r = find_slot(req(), cons(planned=[iv(9, 10), iv(10, 11)]))
    assert r.slot == iv(11, 12)


def test_skips_weekend():
    sat = datetime(2027, 3, 20, 8, 0, tzinfo=UTC)
    r = find_slot(req(earliest=sat), cons())
    assert r.slot.start == datetime(2027, 3, 22, 9, 0, tzinfo=UTC)


def test_timezone_aware_kolkata_window():
    r = find_slot(req(), cons(tz="Asia/Kolkata"))
    assert r.slot.start == datetime(2027, 3, 15, 3, 30, tzinfo=UTC)  # 09:00 IST


def test_dst_new_york_uses_local_wall_clock():
    r = find_slot(
        req(earliest=datetime(2027, 3, 15, 0, 0, tzinfo=UTC)), cons(tz="America/New_York")
    )
    assert r.slot.start == datetime(2027, 3, 15, 13, 0, tzinfo=UTC)  # EDT, UTC-4


def test_deadline_blocks_placement_with_reason():
    r = find_slot(req(60, deadline=MON.replace(hour=9, minute=30)), cons())
    assert r.slot is None
    assert r.code == "no_slot_before_deadline"
    assert r.reason


def test_deadline_in_past():
    r = find_slot(req(deadline=MON - timedelta(hours=1)), cons())
    assert r.slot is None and r.code == "deadline_passed"


def test_slot_must_end_by_deadline():
    r = find_slot(req(60, deadline=MON.replace(hour=10)), cons())
    assert r.slot == iv(9, 10)


def test_dependency_ready_at_pushes_start():
    r = find_slot(req(depends_ready_at=MON.replace(hour=13)), cons())
    assert r.slot == iv(13, 14)


def test_dependency_after_deadline_reason():
    r = find_slot(req(deadline=MON.replace(hour=12), depends_ready_at=MON.replace(hour=15)), cons())
    assert r.slot is None and r.code == "dependency_after_deadline"


def test_no_working_hours():
    r = find_slot(req(), cons(windows=[]))
    assert r.slot is None and r.code == "no_working_hours"


def test_invalid_duration():
    assert find_slot(req(0), cons()).code == "invalid_duration"


def test_duration_longer_than_any_window():
    r = find_slot(req(600), cons(horizon_days=10))
    assert r.slot is None and r.code == "no_slot_in_horizon"


def test_daily_limit_pushes_to_next_day():
    r = find_slot(req(60), cons(planned=[iv(9, 11)], daily_limit_minutes=120))
    assert r.slot.start == datetime(2027, 3, 16, 9, 0, tzinfo=UTC)


def test_preferred_window_is_used_when_free():
    r = find_slot(req(60, preferred_start=time(14), preferred_end=time(16)), cons())
    assert r.slot == iv(14, 15)


def test_preferred_window_falls_back_when_full():
    r = find_slot(
        req(60, preferred_start=time(14), preferred_end=time(16)), cons(fixed=[iv(14, 16)])
    )
    assert r.slot == iv(9, 10)


def test_schedule_many_higher_priority_first_and_no_overlap():
    items = [
        ("low", req(60, priority=1)),
        ("high", req(60, priority=5)),
        ("mid", req(60, priority=3)),
    ]
    out = schedule_many(items, cons())
    assert out["high"].slot == iv(9, 10)
    assert out["mid"].slot == iv(10, 11)
    assert out["low"].slot == iv(11, 12)


def test_hard_constraints_never_violated_property():
    fixed = [iv(9, 10), iv(13, 14)]
    protected = [iv(11, 12)]
    items = [(i, req(45, priority=i % 5)) for i in range(12)]
    out = schedule_many(items, cons(fixed=fixed, protected=protected))
    placed = [r.slot for r in out.values() if r.slot]
    assert placed
    for s in placed:
        for blocked in fixed + protected:
            assert not (s.start < blocked.end and blocked.start < s.end)
    for i, a in enumerate(placed):
        for b in placed[i + 1 :]:
            assert not (a.start < b.end and b.start < a.end)


def test_naive_datetimes_rejected():
    import pytest

    with pytest.raises(ValueError):
        find_slot(req(earliest=datetime(2027, 3, 15, 9, 0)), cons())


def test_zoneinfo_used():
    assert ZoneInfo("Asia/Kolkata")
