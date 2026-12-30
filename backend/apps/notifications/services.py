import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction

from .models import Notification

log = logging.getLogger(__name__)
EMAIL_TYPES = {"deadline_approval_requested", "deadline_decision"}  # professional only; never personal
REMINDER_WINDOW = timedelta(minutes=10)
SUMMARY_WINDOW = timedelta(hours=3)


def _allowed(workspace_type, workspace_id, recipient) -> bool:
    if workspace_type == "personal":
        from apps.personal.models import PersonalWorkspace

        return PersonalWorkspace.objects.filter(id=workspace_id, owner_user_id=recipient.id).exists()
    if workspace_type == "professional":
        from apps.organizations.models import OrganizationMembership

        return OrganizationMembership.objects.filter(
            organization_id=workspace_id, user_id=recipient.id, status="active").exists()
    return False


def notify(*, workspace_type, workspace_id, recipient, type, title, body="", object_ref="", dedupe_key=None):
    """Recipient must belong to the workspace: personal => the owner only; professional => an active member.
    Returns None when deduplicated."""
    if not _allowed(workspace_type, workspace_id, recipient):
        raise PermissionError("recipient does not belong to this workspace")
    try:
        with transaction.atomic():
            n = Notification.objects.create(
                workspace_type=workspace_type, workspace_id=workspace_id, recipient=recipient, type=type,
                title=title[:300], body=body, object_ref=object_ref, dedupe_key=dedupe_key)
    except IntegrityError:
        return None
    if workspace_type == "professional" and type in EMAIL_TYPES:
        from .tasks import deliver_email

        def _go():
            try:
                deliver_email.delay(n.id)
            except Exception:  # noqa: BLE001 - broker outage must not break the action
                log.warning("email enqueue failed for notification %s", n.id)

        transaction.on_commit(_go)
    return n


def _local_time(raw):
    try:
        h, m = map(int, raw.split(":"))
        return time(h, m)
    except (ValueError, AttributeError):
        return None


def fire_due_reminders(now: datetime, workspace_id: int | None = None) -> int:
    """Fires reminders that are due. `workspace_id` limits it to one personal workspace (used by the app's own tick)."""
    from apps.personal.models import PersonalWorkspace, Reminder

    fired = 0
    qs = Reminder.objects.filter(enabled=True).select_related("workspace__owner_user")
    if workspace_id is not None:
        qs = qs.filter(workspace_id=workspace_id)
    for r in qs:
        ws: PersonalWorkspace = r.workspace
        tz = ZoneInfo(ws.timezone)
        local = now.astimezone(tz)
        for raw in (r.schedule or {}).get("times", []):
            t = _local_time(raw)
            if t is None:
                continue
            due = datetime.combine(local.date(), t, tzinfo=tz)
            if due <= local < due + REMINDER_WINDOW:
                n = notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user, type="reminder",
                           title=r.title, object_ref=f"reminder:{r.id}",
                           dedupe_key=f"reminder:{r.id}:{local.date()}:{raw}")
                fired += 1 if n else 0
    return fired


def send_daily_summaries(now: datetime) -> int:
    """Personal workspaces only; each owner's own time. Professional summaries are separate (Phase 6)."""
    from apps.intelligence.briefing import make_briefing
    from apps.intelligence.context import ai_context_for_personal
    from apps.personal.models import PersonalPreferences

    sent = 0
    for pref in PersonalPreferences.objects.select_related("workspace__owner_user"):
        ws = pref.workspace
        t = _local_time((pref.notification_settings or {}).get("daily_summary_time"))
        if t is None:
            continue
        tz = ZoneInfo(ws.timezone)
        local = now.astimezone(tz)
        due = datetime.combine(local.date(), t, tzinfo=tz)
        key = f"summary:{local.date()}"
        if not (due <= local < due + SUMMARY_WINDOW) or Notification.objects.filter(
                recipient=ws.owner_user, dedupe_key=key).exists():
            continue
        brief = make_briefing(ai_context_for_personal(ws.owner_user, ws))
        n = notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user, type="daily_summary",
                   title="Your day", body=brief["summary"], dedupe_key=key)
        sent += 1 if n else 0
    return sent


TASK_LEAD = timedelta(minutes=30)


def fire_task_and_routine_alerts(now: datetime, workspace_id: int | None = None) -> int:
    """Personal only: tasks due within 30 minutes and routines starting within 10 minutes (once each)."""
    from apps.personal.models import PersonalTask, PersonalWorkspace, Routine, RoutineOccurrence
    from apps.personal.recurrence import occurrences

    fired = 0
    wss = PersonalWorkspace.objects.select_related("owner_user")
    if workspace_id is not None:
        wss = wss.filter(id=workspace_id)
    for ws in wss:
        tz = ZoneInfo(ws.timezone)
        local = now.astimezone(tz)
        for t in PersonalTask.objects.filter(workspace=ws, status__in=["todo", "partial"], due_at__gt=now - REMINDER_WINDOW,
                                             due_at__lte=now + TASK_LEAD):
            n = notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user, type="task_due",
                       title=f"Due soon: {t.title}", body=f"Due {t.due_at.astimezone(tz):%H:%M}", object_ref=f"task:{t.id}",
                       dedupe_key=f"taskdue:{t.id}:{t.due_at.isoformat()}")
            fired += 1 if n else 0
        for r in Routine.objects.filter(workspace=ws, active=True, start_time__isnull=False):
            if local.date() not in occurrences(r.recurrence_rule, r.start_date, r.end_date, local.date(), local.date()):
                continue
            start = datetime.combine(local.date(), r.start_time, tzinfo=tz)
            lead = timedelta(minutes=r.reminder_minutes_before if r.reminder_minutes_before is not None else 10)
            if start - lead <= local < start + REMINDER_WINDOW and not RoutineOccurrence.objects.filter(
                    routine=r, date=local.date(), status="complete").exists():
                n = notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user, type="routine_start",
                           title=f"Time for: {r.title}", body=f"Starts {r.start_time:%H:%M}", object_ref=f"routine:{r.id}",
                           dedupe_key=f"routine:{r.id}:{local.date()}")
                fired += 1 if n else 0
    return fired
