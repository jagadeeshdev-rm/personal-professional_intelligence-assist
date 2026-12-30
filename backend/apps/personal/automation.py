"""Rule-based personal schedule automation. Hard constraints are never violated: fixed meetings and
protected time are immovable; flexible blocks move only into slots the deterministic engine validates."""

from django.utils import timezone

from apps.integrations.models import SourceItem
from apps.notifications.services import notify
from apps.scheduling.engine import Constraints, Interval, SlotRequest, find_slot

from .models import ImportedItem, PersonalTask, ScheduleBlock
from .services import _windows, log


def import_calendar_events(ws) -> dict:
    """Mirror this owner's imported calendar events into fixed schedule blocks (idempotent)."""
    counts = {"created": 0, "updated": 0, "removed": 0}
    items = SourceItem.objects.filter(
        workspace_type="personal", workspace_id=ws.id, source_type="calendar_event",
        connection__owner_user_id=ws.owner_user_id)
    as_routine = set(ImportedItem.objects.filter(workspace=ws, kind="routine").values_list("source_item_id", flat=True))
    live = {i.id: i for i in items.filter(status="active", all_day=False, start_at__isnull=False,
                                         end_at__isnull=False).exclude(id__in=as_routine)}
    existing = {b.source_item_id: b for b in ScheduleBlock.objects.filter(
        workspace=ws, source_item__isnull=False)}
    for iid, it in live.items():
        b = existing.get(iid)
        if b is None:
            ScheduleBlock.objects.create(
                workspace=ws, object_type="event", title=it.title or "(event)", start_at=it.start_at,
                end_at=it.end_at, is_fixed=True, source_item=it)
            counts["created"] += 1
        elif (b.title, b.start_at, b.end_at) != (it.title or "(event)", it.start_at, it.end_at):
            b.title, b.start_at, b.end_at = it.title or "(event)", it.start_at, it.end_at
            b.save()
            counts["updated"] += 1
    for iid, b in existing.items():
        if iid not in live:
            b.delete()
            counts["removed"] += 1
    return counts


def _constraints(ws, immovable, others) -> Constraints:
    rules = ws.preferences.schedule_rules or {}
    return Constraints(
        tz=ws.timezone, windows=_windows(rules),
        fixed=[Interval(b.start_at, b.end_at) for b in immovable if not b.is_protected],
        protected=[Interval(b.start_at, b.end_at) for b in immovable if b.is_protected],
        planned=[Interval(b.start_at, b.end_at) for b in others],
        daily_limit_minutes=rules.get("daily_limit_minutes"))


def reflow(ws) -> dict:
    """Move flexible future blocks that overlap fixed/protected time to the next allowed slot."""
    now = timezone.now()
    blocks = list(ScheduleBlock.objects.filter(workspace=ws, end_at__gt=now).order_by("start_at", "id"))
    immovable = [b for b in blocks if b.is_fixed or b.is_protected]
    flexible = [b for b in blocks if not (b.is_fixed or b.is_protected)]
    moved = unplaced = 0
    for b in flexible:
        hits = [i for i in immovable if i.start_at < b.end_at and i.end_at > b.start_at]
        if not hits:
            continue
        deadline, priority = None, 3
        if b.object_type == "task" and b.object_id:
            t = PersonalTask.objects.filter(pk=b.object_id, workspace=ws).first()
            if t:
                deadline, priority = t.due_at, t.priority
        req = SlotRequest(duration_minutes=int((b.end_at - b.start_at).total_seconds() // 60),
                          earliest=max(now, b.start_at), deadline=deadline, priority=priority)
        res = find_slot(req, _constraints(ws, immovable, [x for x in flexible if x.id != b.id]))
        because = ", ".join(sorted({h.title for h in hits}))
        if res.slot is None:
            unplaced += 1
            notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user,
                   type="schedule_conflict", title=f"Could not move “{b.title}”",
                   body=f"{res.code}: overlaps {because}", object_ref=f"block:{b.id}",
                   dedupe_key=f"conflict:{b.id}:{b.start_at.isoformat()}")
            continue
        old = b.start_at
        if b.original_start_at is None:
            b.original_start_at, b.original_end_at = b.start_at, b.end_at
        b.start_at, b.end_at = res.slot.start, res.slot.end
        b.save()
        moved += 1
        log(ws, ws.owner_user_id, "block", b.id, "auto_moved", {"reason": "overlap"})
        notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user, type="schedule_changed",
               title=f"Moved “{b.title}”", body=f"From {old:%a %H:%M} to {b.start_at:%a %H:%M} UTC; it overlapped {because}.",
               object_ref=f"block:{b.id}", dedupe_key=f"reflow:{b.id}:{b.start_at.isoformat()}")
    return {"moved": moved, "unplaced": unplaced}


def refresh(ws) -> dict:
    imported = import_calendar_events(ws)
    return {"imported": imported, "reflow": reflow(ws)}
