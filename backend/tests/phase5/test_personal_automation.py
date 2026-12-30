from datetime import timedelta

import pytest
from django.utils import timezone

from tests.factories import UserFactory, as_workspace, build_world, make_personal_workspace
from tests.integrations.conftest import make_conn

pytestmark = pytest.mark.django_db


def at(h, days=1):
    d = (timezone.now() + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    return d + timedelta(hours=h)


@pytest.fixture
def ws():
    u = UserFactory()
    w = make_personal_workspace(u)
    w.preferences.schedule_rules = {"windows": [{"weekday": d, "start": "08:00", "end": "20:00"} for d in range(7)]}
    w.preferences.save()
    return w


def event(ws, pid, start, end, title="Standup", status="active", all_day=False, conn=None):
    from apps.integrations.models import SourceItem

    conn = conn or make_conn(ws.owner_user)
    return SourceItem.objects.create(
        connection=conn, provider_item_id=pid, source_type="calendar_event", title=title, start_at=start,
        end_at=end, status=status, all_day=all_day, workspace_type="personal", workspace_id=ws.id, source_hash=pid)


def block(ws, title, start, end, **kw):
    from apps.personal.models import ScheduleBlock

    return ScheduleBlock.objects.create(workspace=ws, title=title, start_at=start, end_at=end, **kw)


# ---------- import ----------
def test_imported_events_become_fixed_blocks_linked_to_source(ws):
    from apps.personal.automation import import_calendar_events
    from apps.personal.models import ScheduleBlock

    it = event(ws, "e1", at(10), at(11))
    assert import_calendar_events(ws) == {"created": 1, "updated": 0, "removed": 0}
    b = ScheduleBlock.objects.get()
    assert b.is_fixed and not b.is_protected and b.object_type == "event" and b.source_item_id == it.id
    assert (b.start_at, b.end_at, b.title) == (it.start_at, it.end_at, "Standup")
    assert import_calendar_events(ws) == {"created": 0, "updated": 0, "removed": 0}  # idempotent


def test_import_tracks_changes_and_deletions(ws):
    from apps.personal.automation import import_calendar_events
    from apps.personal.models import ScheduleBlock

    it = event(ws, "e1", at(10), at(11))
    import_calendar_events(ws)
    it.start_at, it.end_at, it.title = at(13), at(14), "Moved meeting"
    it.save()
    assert import_calendar_events(ws)["updated"] == 1
    assert ScheduleBlock.objects.get().title == "Moved meeting"
    it.status = "deleted"
    it.save()
    assert import_calendar_events(ws)["removed"] == 1 and not ScheduleBlock.objects.exists()


def test_import_skips_all_day_events_and_other_workspaces(ws):
    from apps.personal.automation import import_calendar_events
    from apps.personal.models import ScheduleBlock

    event(ws, "ad", at(0), at(24), all_day=True)
    other = make_personal_workspace(UserFactory())
    event(other, "o1", at(10), at(11))
    import_calendar_events(ws)
    assert not ScheduleBlock.objects.filter(workspace=ws).exists()


# ---------- reflow ----------
def test_flexible_block_overlapping_meeting_moves_to_next_allowed_slot(ws):
    from apps.notifications.models import Notification
    from apps.personal.automation import reflow
    from apps.personal.models import ScheduleBlock

    meeting = block(ws, "Meeting", at(10), at(11), object_type="event", is_fixed=True)
    study = block(ws, "Study", at(10), at(11), object_type="task")
    res = reflow(ws)
    study.refresh_from_db()
    assert res["moved"] == 1 and (study.start_at, study.end_at) != (at(10), at(11))
    assert study.end_at <= meeting.start_at or study.start_at >= meeting.end_at
    assert (study.original_start_at, study.original_end_at) == (at(10), at(11))  # original preserved
    assert 8 <= study.start_at.hour < 20
    n = Notification.objects.get(type="schedule_changed")
    assert n.recipient_id == ws.owner_user_id and n.workspace_type == "personal" and "Study" in n.title
    assert reflow(ws)["moved"] == 0  # idempotent
    assert ScheduleBlock.objects.count() == 2


def test_original_times_survive_multiple_moves(ws):
    from apps.personal.automation import reflow

    block(ws, "M1", at(10), at(11), object_type="event", is_fixed=True)
    study = block(ws, "Study", at(10), at(11), object_type="task")
    reflow(ws)
    study.refresh_from_db()
    first_new = study.start_at
    block(ws, "M2", first_new, first_new + timedelta(hours=1), object_type="event", is_fixed=True)
    reflow(ws)
    study.refresh_from_db()
    assert (study.original_start_at, study.original_end_at) == (at(10), at(11))


def test_never_moves_fixed_or_protected_blocks(ws):
    from apps.personal.automation import reflow

    block(ws, "Meeting", at(10), at(11), object_type="event", is_fixed=True)
    fixed2 = block(ws, "Other fixed", at(10), at(11), object_type="event", is_fixed=True)
    prot = block(ws, "Sleep-in", at(10), at(11), object_type="protected", is_protected=True)
    assert reflow(ws)["moved"] == 0
    fixed2.refresh_from_db()
    prot.refresh_from_db()
    assert (fixed2.start_at, prot.start_at) == (at(10), at(10))


def test_flexible_block_avoids_protected_time_when_moving(ws):
    from apps.personal.automation import reflow

    block(ws, "Meeting", at(10), at(11), object_type="event", is_fixed=True)
    block(ws, "Lunch", at(11), at(13), object_type="protected", is_protected=True)
    study = block(ws, "Study", at(10), at(11), object_type="task")
    reflow(ws)
    study.refresh_from_db()
    assert study.start_at >= at(13) or study.end_at <= at(10)


def test_no_slot_keeps_block_and_explains(ws):
    from apps.notifications.models import Notification
    from apps.personal.automation import reflow
    from apps.personal.models import PersonalTask

    day = (timezone.now() + timedelta(days=1)).date()
    t = PersonalTask.objects.create(workspace=ws, title="Study", planned_date=day, current_date=day,
                                    due_at=at(11), estimate_minutes=60)
    block(ws, "Meeting", at(8), at(11), object_type="event", is_fixed=True)
    study = block(ws, "Study", at(9), at(10), object_type="task", object_id=t.id)
    res = reflow(ws)
    study.refresh_from_db()
    assert study.start_at == at(9) and res["unplaced"] == 1
    n = Notification.objects.get(type="schedule_conflict")
    assert n.recipient_id == ws.owner_user_id and n.body  # reason code included


def test_task_block_respects_task_deadline(ws):
    from apps.personal.automation import reflow
    from apps.personal.models import PersonalTask

    day = (timezone.now() + timedelta(days=1)).date()
    t = PersonalTask.objects.create(workspace=ws, title="Due soon", planned_date=day, current_date=day,
                                    due_at=at(12), estimate_minutes=60)
    block(ws, "Meeting", at(10), at(11), object_type="event", is_fixed=True)
    b = block(ws, "Due soon", at(10), at(11), object_type="task", object_id=t.id)
    reflow(ws)
    b.refresh_from_db()
    assert b.end_at <= at(12)


def test_past_blocks_are_left_alone(ws):
    from apps.personal.automation import reflow

    block(ws, "Old meeting", at(10, days=-3), at(11, days=-3), object_type="event", is_fixed=True)
    old = block(ws, "Old study", at(10, days=-3), at(11, days=-3), object_type="task")
    assert reflow(ws)["moved"] == 0
    old.refresh_from_db()
    assert old.start_at == at(10, days=-3)


# ---------- API / task / privacy ----------
def test_refresh_endpoint_is_owner_only_and_takes_no_ids(api_client, ws):
    from apps.personal.models import ScheduleBlock

    event(ws, "e1", at(10), at(11))
    block(ws, "Study", at(10), at(11), object_type="task")
    as_workspace(api_client, ws.owner_user, "personal")
    r = api_client.post("/api/v1/personal/schedule/refresh/", {"workspace_id": 999}, format="json")
    assert r.status_code == 200 and r.json()["imported"]["created"] == 1 and r.json()["reflow"]["moved"] == 1
    assert ScheduleBlock.objects.filter(workspace=ws).count() == 2


def test_refresh_denied_to_others_and_professional_context(api_client, ws):
    w = build_world()
    as_workspace(api_client, w.lead, "professional")
    assert api_client.post("/api/v1/personal/schedule/refresh/", {}, format="json").status_code == 403


def test_refresh_schedules_task_processes_all_workspaces_separately(ws):
    from apps.personal import tasks
    from apps.personal.models import ScheduleBlock

    other = make_personal_workspace(UserFactory())
    event(ws, "e1", at(10), at(11))
    event(other, "e2", at(10), at(11))
    assert tasks.refresh_schedules()["workspaces"] >= 2
    assert ScheduleBlock.objects.filter(workspace=ws).count() == 1
    assert ScheduleBlock.objects.filter(workspace=other).count() == 1


def test_automation_never_touches_other_workspaces_blocks(ws):
    from apps.personal.automation import reflow

    other = make_personal_workspace(UserFactory())
    block(other, "Their meeting", at(10), at(11), object_type="event", is_fixed=True)
    theirs = block(other, "Their study", at(10), at(11), object_type="task")
    block(ws, "Mine", at(15), at(16), object_type="task")
    reflow(ws)
    theirs.refresh_from_db()
    assert theirs.start_at == at(10)
