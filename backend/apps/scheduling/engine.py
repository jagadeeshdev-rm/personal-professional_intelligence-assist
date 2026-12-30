"""Deterministic rule-based slot selection. Pure Python: no ORM, no personal/professional imports.

Hard constraints (never violated): fixed events, protected time, already planned blocks,
working windows, duration, deadline, dependency-ready time, daily work limit.
Returns a slot or a machine-readable reason. The LLM (later phases) may only suggest
constraints; this engine decides validity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

GRANULARITY_MIN = 15
_REASONS = {
    "invalid_duration": "Duration must be a positive number of minutes.",
    "no_working_hours": "No working hours are configured.",
    "deadline_passed": "The deadline is not after the earliest allowed start.",
    "dependency_after_deadline": "Prerequisite work finishes after the deadline.",
    "no_slot_before_deadline": "No free time fits before the deadline.",
    "no_slot_in_horizon": "No free time of that length in the planning horizon.",
}


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime

    def __post_init__(self):
        _aware(self.start, self.end)
        if self.end <= self.start:
            raise ValueError("interval end must be after start")

    def overlaps(self, other: Interval) -> bool:
        return self.start < other.end and other.start < self.end


@dataclass(frozen=True)
class WorkWindow:
    weekday: int  # 0=Monday
    start: time
    end: time


@dataclass(frozen=True)
class SlotRequest:
    duration_minutes: int
    earliest: datetime
    deadline: datetime | None = None
    priority: int = 3
    depends_ready_at: datetime | None = None
    preferred_start: time | None = None
    preferred_end: time | None = None


@dataclass
class Constraints:
    tz: str
    windows: list[WorkWindow]
    fixed: list[Interval] = field(default_factory=list)
    protected: list[Interval] = field(default_factory=list)
    planned: list[Interval] = field(default_factory=list)
    daily_limit_minutes: int | None = None
    horizon_days: int = 60


@dataclass(frozen=True)
class SlotResult:
    slot: Interval | None
    code: str
    reason: str = ""


def _aware(*values):
    for v in values:
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):
            raise ValueError("timezone-aware datetimes required")


def _ceil(dt: datetime) -> datetime:
    dt = dt.astimezone(UTC)
    step = GRANULARITY_MIN * 60
    ts = dt.timestamp()
    rounded = -(-ts // step) * step
    return datetime.fromtimestamp(rounded, UTC)


def _fail(code: str) -> SlotResult:
    return SlotResult(None, code, _REASONS[code])


def _merge(intervals: list[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for i in sorted(intervals, key=lambda x: x.start):
        if out and i.start <= out[-1].end:
            if i.end > out[-1].end:
                out[-1] = Interval(out[-1].start, i.end)
        else:
            out.append(i)
    return out


def _gaps(lo: datetime, hi: datetime, busy: list[Interval]):
    cur = lo
    for b in busy:
        if b.end <= cur:
            continue
        if b.start >= hi:
            break
        if b.start > cur:
            yield cur, min(b.start, hi)
        cur = max(cur, b.end)
        if cur >= hi:
            return
    if cur < hi:
        yield cur, hi


def _local_window(d: date, w: WorkWindow, tz: ZoneInfo) -> tuple[datetime, datetime]:
    lo = datetime.combine(d, w.start, tzinfo=tz).astimezone(UTC)
    hi = datetime.combine(d, w.end, tzinfo=tz).astimezone(UTC)
    return lo, hi


def _first_fit(lo, hi, busy, minutes):
    need = timedelta(minutes=minutes)
    for g0, g1 in _gaps(lo, hi, busy):
        s = _ceil(g0)
        if s + need <= g1:
            return Interval(s, s + need)
    return None


def find_slot(req: SlotRequest, cons: Constraints) -> SlotResult:
    _aware(req.earliest, req.deadline, req.depends_ready_at)
    if req.duration_minutes <= 0:
        return _fail("invalid_duration")
    if not cons.windows:
        return _fail("no_working_hours")
    if req.deadline is not None and req.deadline <= req.earliest:
        return _fail("deadline_passed")
    lower = req.earliest
    if req.depends_ready_at is not None:
        if req.deadline is not None and req.depends_ready_at >= req.deadline:
            return _fail("dependency_after_deadline")
        lower = max(lower, req.depends_ready_at)
    upper = req.deadline

    tz = ZoneInfo(cons.tz)
    busy = _merge(cons.fixed + cons.protected + cons.planned)
    by_day: dict[int, list[WorkWindow]] = {}
    for w in cons.windows:
        by_day.setdefault(w.weekday, []).append(w)
    first = lower.astimezone(tz).date()
    last = first + timedelta(days=cons.horizon_days)
    if upper is not None:
        last = min(last, upper.astimezone(tz).date())

    d = first
    while d <= last:
        day_planned = sum(
            (p.end - p.start).total_seconds() / 60
            for p in cons.planned
            if p.start.astimezone(tz).date() == d
        )
        over_limit = (
            cons.daily_limit_minutes is not None
            and day_planned + req.duration_minutes > cons.daily_limit_minutes
        )
        if not over_limit:
            for w in sorted(by_day.get(d.weekday(), []), key=lambda x: x.start):
                wlo, whi = _local_window(d, w, tz)
                lo, hi = max(wlo, lower), whi if upper is None else min(whi, upper)
                if lo >= hi:
                    continue
                spans = []
                if req.preferred_start and req.preferred_end:
                    p_lo, p_hi = _local_window(
                        d, WorkWindow(d.weekday(), req.preferred_start, req.preferred_end), tz
                    )
                    if max(lo, p_lo) < min(hi, p_hi):
                        spans.append((max(lo, p_lo), min(hi, p_hi)))
                spans.append((lo, hi))
                for s_lo, s_hi in spans:
                    slot = _first_fit(s_lo, s_hi, busy, req.duration_minutes)
                    if slot:
                        return SlotResult(slot, "ok")
        d += timedelta(days=1)
    return _fail("no_slot_before_deadline" if upper is not None else "no_slot_in_horizon")


def schedule_many(items: list[tuple[object, SlotRequest]], cons: Constraints) -> dict:
    """Place by priority (high first), then earliest deadline, then input order. No overlaps."""
    far = datetime.max.replace(tzinfo=UTC)
    order = sorted(
        enumerate(items),
        key=lambda t: (-t[1][1].priority, t[1][1].deadline or far, t[0]),
    )
    planned = list(cons.planned)
    results: dict = {}
    for _, (key, req) in order:
        c = Constraints(
            tz=cons.tz,
            windows=cons.windows,
            fixed=cons.fixed,
            protected=cons.protected,
            planned=planned,
            daily_limit_minutes=cons.daily_limit_minutes,
            horizon_days=cons.horizon_days,
        )
        r = find_slot(req, c)
        results[key] = r
        if r.slot:
            planned.append(r.slot)
    return {key: results[key] for key, _ in items}
