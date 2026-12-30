"""The only code that changes data on behalf of the chatbot. Fixed allowlist, executed by the
application from validated parameters. Personal workspace only: professional tasks need a project and
a permission, so they stay on the normal Tasks page / AI-suggestions approval flow."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from apps.personal import services as pservices
from apps.personal.models import PersonalTask, PersonalWorkspace, Routine
from apps.personal.recurrence import validate_rule


class ActionError(Exception):
    pass


def _ws(ctx) -> PersonalWorkspace:
    if ctx.workspace_type.value != "personal":
        raise ActionError("This action is only available in your Personal workspace.")
    ws = PersonalWorkspace.objects.filter(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id).first()
    if ws is None:
        raise ActionError("Personal workspace not found.")
    return ws


def create_task(ctx, p: dict, *, note: str) -> dict:
    ws = _ws(ctx)
    day = date.fromisoformat(p["date"]) if p.get("date") else pservices.today_in(ws)
    due = None
    if p.get("time"):
        h, m = map(int, p["time"].split(":"))
        due = datetime.combine(day, time(h, m), tzinfo=ZoneInfo(ws.timezone)).astimezone(UTC)
    title = str(p["title"]).strip()[:300]
    if not title:
        raise ActionError("Task title is empty.")
    t = PersonalTask.objects.create(
        workspace=ws, title=title, notes=note, due_at=due, estimate_minutes=p.get("estimate"),
        priority=int(p.get("priority") or 3), planned_date=day, current_date=day)
    pservices.log(ws, ctx.actor_user_id, "task", t.id, "chatbot_created", {"why": note[:300]})
    return {"type": "task_created", "id": t.id, "title": t.title, "date": str(day),
            "time": p.get("time"), "undo": f"/personal/tasks/{t.id}/"}


def create_routine(ctx, p: dict, *, note: str) -> dict:
    ws = _ws(ctx)
    rule = p["rule"]
    validate_rule(rule)
    start_time = None
    if p.get("start_time"):
        h, m = map(int, p["start_time"].split(":"))
        start_time = time(h, m)
    r = Routine.objects.create(
        workspace=ws, title=str(p["title"]).strip()[:300], recurrence_rule=rule,
        start_date=pservices.today_in(ws), start_time=start_time,
        duration_minutes=int(p.get("duration") or 30))
    pservices.log(ws, ctx.actor_user_id, "routine", r.id, "chatbot_created", {"why": note[:300]})
    return {"type": "routine_created", "id": r.id, "title": r.title, "rule": rule,
            "time": p.get("start_time"), "undo": f"/personal/routines/{r.id}/"}


# ---- existing items: find by title, then update / complete / delete (owner's workspace only)
def find(ctx, obj: str, name: str) -> list:
    ws = _ws(ctx)
    model = PersonalTask if obj == "task" else Routine
    qs = model.objects.filter(workspace=ws)
    exact = list(qs.filter(title__iexact=name)[:5])
    if exact:
        return exact
    return list(qs.filter(title__icontains=name).order_by("-id")[:5])


def update_task(ctx, t: PersonalTask, ch: dict, *, note: str) -> dict:
    ws = _ws(ctx)
    if "title" in ch:
        t.title = ch["title"][:300]
    if ch.get("priority"):
        t.priority = int(ch["priority"])
    if ch.get("date") or ch.get("time"):
        day = date.fromisoformat(ch["date"]) if ch.get("date") else t.current_date
        if ch.get("date"):
            t.current_date = day
            t.planned_date = day
        tm = ch.get("time") or (t.due_at.astimezone(ZoneInfo(ws.timezone)).strftime("%H:%M") if t.due_at else None)
        if tm:
            h, m = map(int, tm.split(":"))
            t.due_at = datetime.combine(day, time(h, m), tzinfo=ZoneInfo(ws.timezone)).astimezone(UTC)
    t.save()
    pservices.log(ws, ctx.actor_user_id, "task", t.id, "chatbot_updated", {"why": note[:300], "changes": ch})
    return {"type": "task_updated", "id": t.id, "title": t.title}


def update_routine(ctx, r: Routine, ch: dict, *, note: str) -> dict:
    ws = _ws(ctx)
    if "title" in ch:
        r.title = ch["title"][:300]
    if "rule" in ch:
        validate_rule(ch["rule"])
        r.recurrence_rule = ch["rule"]
    if ch.get("start_time"):
        h, m = map(int, ch["start_time"].split(":"))
        r.start_time = time(h, m)
    if ch.get("duration"):
        r.duration_minutes = int(ch["duration"])
    r.save()
    pservices.log(ws, ctx.actor_user_id, "routine", r.id, "chatbot_updated", {"why": note[:300], "changes": ch})
    return {"type": "routine_updated", "id": r.id, "title": r.title}


def complete(ctx, obj: str, item) -> dict:
    ws = _ws(ctx)
    if obj == "task":
        pservices.set_task_status(ws, ctx.actor_user_id, item, {"status": "complete"})
        return {"type": "task_completed", "id": item.id, "title": item.title}
    from apps.personal.models import RoutineOccurrence

    RoutineOccurrence.objects.update_or_create(routine=item, date=pservices.today_in(ws), defaults={"status": "complete"})
    pservices.log(ws, ctx.actor_user_id, "routine", item.id, "complete", {"via": "chatbot"})
    return {"type": "routine_completed", "id": item.id, "title": item.title}


def delete(ctx, obj: str, item_id: int) -> dict | None:
    """Same cleanup as the REST delete: the item's schedule blocks go with it."""
    from apps.personal.models import ScheduleBlock

    ws = _ws(ctx)
    model = PersonalTask if obj == "task" else Routine
    item = model.objects.filter(pk=item_id, workspace=ws).first()
    if item is None:
        return None
    title = item.title
    ScheduleBlock.objects.filter(workspace=ws, object_type=obj, object_id=item_id).delete()
    item.delete()
    pservices.log(ws, ctx.actor_user_id, obj, item_id, "chatbot_deleted", {"title": title[:100]})
    return {"type": f"{obj}_deleted", "id": item_id, "title": title}
