from datetime import UTC, date, datetime, time, timedelta  # noqa: F401
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.scheduling.engine import Constraints, Interval, SlotRequest, WorkWindow, find_slot

from .models import ActivityHistory, PersonalTask, ScheduleBlock


def today_in(ws) -> date:
    return timezone.now().astimezone(ZoneInfo(ws.timezone)).date()


def log(ws, actor_id, object_type, object_id, event_type, data=None):
    return ActivityHistory.objects.create(
        workspace=ws,
        object_type=object_type,
        object_id=object_id,
        event_type=event_type,
        actor_user_id=actor_id,
        data=data or {},
    )


def set_task_status(ws, actor_id, task: PersonalTask, d: dict) -> PersonalTask:
    from_status, from_date = task.status, task.current_date
    status = d["status"]
    task.status = status
    task.percent_complete = {"complete": 100, "todo": 0}.get(
        status, d.get("percent", task.percent_complete)
    )
    if status == "postponed":
        task.current_date = d["to_date"]  # carry forward; planned_date stays
    task.save()
    log(
        ws,
        actor_id,
        "task",
        task.id,
        status,
        {
            "from_status": from_status,
            "to_status": status,
            "from_date": str(from_date),
            "to_date": str(task.current_date),
            "reason": d.get("reason", ""),
        },
    )
    return task


def conflicts_for(ws, start, end, exclude_id=None):
    qs = ScheduleBlock.objects.filter(workspace=ws, start_at__lt=end, end_at__gt=start)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    return [
        {"id": b.id, "title": b.title, "is_protected": b.is_protected, "is_fixed": b.is_fixed}
        for b in qs.order_by("start_at")
    ]


def _windows(rules) -> list[WorkWindow]:
    raw = rules.get("windows")
    if not raw:
        return [WorkWindow(d, time(8), time(22)) for d in range(7)]
    out = []
    for w in raw:
        h1, m1 = map(int, w["start"].split(":"))
        h2, m2 = map(int, w["end"].split(":"))
        out.append(WorkWindow(int(w["weekday"]), time(h1, m1), time(h2, m2)))
    return out


def plan_task(ws, task: PersonalTask, earliest=None):
    """Ask the deterministic engine for a slot inside the owner's windows."""
    now = timezone.now()
    earliest = max(earliest or now, now) if earliest is None else earliest
    rules = ws.preferences.schedule_rules or {}
    blocks = ScheduleBlock.objects.filter(workspace=ws, end_at__gt=now).exclude(
        object_type="task", object_id=task.id
    )
    cons = Constraints(
        tz=ws.timezone,
        windows=_windows(rules),
        fixed=[Interval(b.start_at, b.end_at) for b in blocks if b.is_fixed and not b.is_protected],
        protected=[Interval(b.start_at, b.end_at) for b in blocks if b.is_protected],
        planned=[
            Interval(b.start_at, b.end_at) for b in blocks if not b.is_fixed and not b.is_protected
        ],
        daily_limit_minutes=rules.get("daily_limit_minutes"),
    )
    req = SlotRequest(
        duration_minutes=task.estimate_minutes or 30,
        earliest=earliest,
        deadline=task.due_at,
        priority=task.priority,
    )
    return find_slot(req, cons)


def plan_day(ws, actor_id) -> dict:
    """Place today's open, unscheduled tasks into free time with the deterministic slot engine
    (highest priority first). Never touches fixed meetings or protected time; nothing is moved."""
    now = timezone.now()
    today = today_in(ws)
    open_tasks = (
        PersonalTask.objects.filter(workspace=ws, current_date__lte=today)
        .exclude(status__in=["complete", "skipped"]).order_by("priority", "due_at", "id")[:15]
    )
    planned, unplaced = [], []
    for t in open_tasks:
        if ScheduleBlock.objects.filter(workspace=ws, object_type="task", object_id=t.id, end_at__gt=now).exists():
            continue
        r = plan_task(ws, t)
        if r.slot is None:
            unplaced.append({"id": t.id, "title": t.title, "reason": r.reason or r.code})
            continue
        b = ScheduleBlock.objects.create(workspace=ws, object_type="task", object_id=t.id, title=t.title,
                                         start_at=r.slot.start, end_at=r.slot.end)
        log(ws, actor_id, "task", t.id, "auto_planned", {"block": b.id})
        planned.append({"id": t.id, "title": t.title, "start": r.slot.start, "end": r.slot.end})
    return {"planned": planned, "unplaced": unplaced}


def progress_level(ws) -> dict:
    """Falcon Score: derived only from the owner's real completions (no stored counter to cheat or drift)."""
    from .models import HabitCompletion, RoutineOccurrence

    tasks_done = PersonalTask.objects.filter(workspace=ws, status="complete").count()
    routines_done = RoutineOccurrence.objects.filter(routine__workspace=ws, status="complete").count()
    habits_done = HabitCompletion.objects.filter(habit__workspace=ws).count()
    xp = 10 * tasks_done + 5 * routines_done + 3 * habits_done
    level = int((xp / 40) ** 0.5) + 1
    return {"xp": xp, "level": level, "level_start": 40 * (level - 1) ** 2, "next_level_at": 40 * level**2,
            "tasks_done": tasks_done, "routines_done": routines_done, "habits_done": habits_done}


def _range(ws, view: str, d: date):
    tz = ZoneInfo(ws.timezone)
    if view == "day":
        lo, hi = d, d + timedelta(days=1)
    elif view == "week":
        lo = d - timedelta(days=d.weekday())
        hi = lo + timedelta(days=7)
    elif view == "month":  # the visible month grid (up to 6 weeks)
        lo, hi = d, d + timedelta(days=42)
    else:  # agenda
        lo, hi = d, d + timedelta(days=14)
    to_utc = lambda x: datetime.combine(x, time(0), tzinfo=tz).astimezone(UTC)  # noqa: E731
    return lo, hi, to_utc(lo), to_utc(hi)
