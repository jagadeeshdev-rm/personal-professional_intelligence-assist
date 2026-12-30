"""Turns this owner's synced calendar events into personal tasks, and clearly repeating series into routines.
Idempotent: ImportedItem remembers each event, so repeated syncs add nothing and deleted items stay deleted."""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.integrations.models import SourceItem

from . import services
from .models import ImportedItem, PersonalTask, PersonalWorkspace, Routine

PAST_GRACE = timedelta(days=1)
MIN_SERIES = 3


def _series_key(it: SourceItem) -> str | None:
    # Google instances of a recurring event look like "<eventId>_<timestamp>"; Microsoft uses a series id in the item id.
    pid = it.provider_item_id
    return pid.rsplit("_", 1)[0] if "_" in pid else None


def _infer_rule(starts, tz: ZoneInfo) -> dict | None:
    days = sorted({s.astimezone(tz).date() for s in starts})
    if len(days) < MIN_SERIES:
        return None
    gaps = {(b - a).days for a, b in zip(days, days[1:], strict=False)}
    if gaps == {1}:
        return {"freq": "daily"}
    if gaps <= {1, 2, 3} and all(d.weekday() < 5 for d in days):
        return {"freq": "weekdays"}
    if gaps == {7}:
        return {"freq": "weekly", "days": [days[0].weekday()]}
    return None


def import_events(ws: PersonalWorkspace) -> dict:
    counts = {"tasks": 0, "routines": 0}
    tz = ZoneInfo(ws.timezone)
    now = timezone.now()
    done = set(ImportedItem.objects.filter(workspace=ws).values_list("source_item_id", flat=True))
    items = [i for i in SourceItem.objects.filter(
        workspace_type="personal", workspace_id=ws.id, source_type="calendar_event", status="active",
        connection__owner_user_id=ws.owner_user_id, start_at__isnull=False,
        start_at__gte=now - PAST_GRACE).order_by("start_at") if i.id not in done]

    series: dict[str, list[SourceItem]] = {}
    for i in items:
        k = _series_key(i)
        if k:
            series.setdefault(k, []).append(i)
    as_routine: set[int] = set()
    for members in series.values():
        if len(members) < MIN_SERIES or len({m.start_at.astimezone(tz).time() for m in members}) != 1:
            continue
        rule = _infer_rule([m.start_at for m in members], tz)
        if rule is None:
            continue
        first = members[0]
        mins = int((first.end_at - first.start_at).total_seconds() // 60) if first.end_at else 30
        r = Routine.objects.create(
            workspace=ws, title=(first.title or "(event)")[:300], recurrence_rule=rule,
            start_date=first.start_at.astimezone(tz).date(), start_time=first.start_at.astimezone(tz).time(),
            duration_minutes=max(5, min(mins, 600)), flexibility="fixed")
        services.log(ws, ws.owner_user_id, "routine", r.id, "imported", {"from": "calendar series"})
        for m in members:
            ImportedItem.objects.get_or_create(workspace=ws, source_item_id=m.id,
                                               defaults={"kind": "routine", "object_id": r.id})
            as_routine.add(m.id)
        counts["routines"] += 1

    for i in items:
        if i.id in as_routine:
            continue
        local = i.start_at.astimezone(tz)
        mins = int((i.end_at - i.start_at).total_seconds() // 60) if i.end_at and not i.all_day else None
        t = PersonalTask.objects.create(
            workspace=ws, title=(i.title or "(event)")[:300],
            notes=f"Imported from your calendar (event “{i.title}”). Edit or delete freely; it will not be re-created.",
            due_at=None if i.all_day else i.start_at, estimate_minutes=mins,
            planned_date=local.date(), current_date=local.date())
        services.log(ws, ws.owner_user_id, "task", t.id, "imported", {"from": "calendar event"})
        ImportedItem.objects.get_or_create(workspace=ws, source_item_id=i.id,
                                           defaults={"kind": "task", "object_id": t.id})
        counts["tasks"] += 1
    return counts
