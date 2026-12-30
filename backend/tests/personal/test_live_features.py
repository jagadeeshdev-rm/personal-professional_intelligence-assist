from datetime import timedelta

import pytest
from django.utils import timezone

from apps.integrations.models import SourceItem
from apps.notifications.models import Notification
from apps.personal.models import ImportedItem, PersonalTask, PersonalWorkspace, Reminder, Routine
from tests.factories import UserFactory, as_workspace, make_personal_workspace
from tests.integrations.conftest import make_conn

pytestmark = pytest.mark.django_db
P = "/api/v1/personal"


@pytest.fixture
def owner(api_client):
    u = UserFactory()
    make_personal_workspace(u, "UTC")
    as_workspace(api_client, u, "personal")
    return u


def _event(conn, pid, start, mins=30, title="Standup"):
    return SourceItem.objects.create(
        connection=conn, provider_item_id=pid, workspace_type="personal", workspace_id=conn.workspace_id,
        source_type="calendar_event", title=title, start_at=start, end_at=start + timedelta(minutes=mins))


def _soon(days=1, hour=9):
    return (timezone.now() + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def test_single_event_becomes_one_task_and_is_not_duplicated(owner):
    from apps.personal.importer import import_events

    ws = PersonalWorkspace.objects.get(owner_user=owner)
    _event(make_conn(owner), "evt1", _soon(), title="Dentist")
    assert import_events(ws)["tasks"] == 1
    assert import_events(ws) == {"tasks": 0, "routines": 0}  # idempotent
    t = PersonalTask.objects.get(workspace=ws, title="Dentist")
    assert "Imported from your calendar" in t.notes
    t.delete()
    assert import_events(ws)["tasks"] == 0  # deleted stays deleted


def test_repeating_daily_series_becomes_a_routine(owner):
    from apps.personal.importer import import_events

    ws = PersonalWorkspace.objects.get(owner_user=owner)
    c = make_conn(owner)
    for i in range(4):
        _event(c, f"series1_{i}", _soon(days=i + 1))
    out = import_events(ws)
    assert out == {"tasks": 0, "routines": 1}
    r = Routine.objects.get(workspace=ws)
    assert r.recurrence_rule["freq"] == "daily" and r.title == "Standup"
    assert ImportedItem.objects.filter(workspace=ws, kind="routine").count() == 4


def test_import_only_touches_the_owners_workspace(owner):
    from apps.personal.importer import import_events

    other = UserFactory()
    ows = make_personal_workspace(other, "UTC")
    _event(make_conn(other), "evt9", _soon(), title="Secret")
    import_events(PersonalWorkspace.objects.get(owner_user=owner))
    assert not PersonalTask.objects.filter(title="Secret").exists()
    assert not PersonalTask.objects.filter(workspace=ows).exists()  # only an explicit sync of THEIR connection imports


def test_sync_all_syncs_only_stale_own_connections(api_client, owner, monkeypatch):
    called = []
    monkeypatch.setattr("apps.integrations.tasks.sync_changes", lambda cid: called.append(cid))
    mine = make_conn(owner)
    other = make_conn(UserFactory(), email="other@example.com")
    r = api_client.post(f"{P}/connections/sync-all/", {}, format="json")
    assert r.status_code == 202 and r.json()["started"] == 1
    assert called == [mine.id] and other.id not in called
    from apps.integrations.models import IntegrationConnection

    IntegrationConnection.objects.filter(pk=mine.pk).update(last_sync_at=timezone.now())
    called.clear()
    assert api_client.post(f"{P}/connections/sync-all/", {}, format="json").json()["started"] == 0  # fresh: skipped


def test_post_sync_hook_imports_events(owner):
    from apps.integrations.signals import sync_completed

    c = make_conn(owner)
    _event(c, "evtH", _soon(), title="Review")
    sync_completed.send(sender=None, connection_id=c.id)
    assert PersonalTask.objects.filter(title="Review").exists()


def test_tasks_pagination_and_filters(api_client, owner):
    for i in range(12):
        api_client.post(f"{P}/tasks/", {"title": f"alpha {i}" if i % 2 else f"beta {i}", "priority": 1 if i < 3 else 3}, format="json")
    assert len(api_client.get(f"{P}/tasks/").json()) == 12  # unchanged plain array
    r = api_client.get(f"{P}/tasks/?page=1&page_size=5").json()
    assert r["count"] == 12 and r["pages"] == 3 and len(r["results"]) == 5
    assert len(api_client.get(f"{P}/tasks/?page=3&page_size=5").json()["results"]) == 2
    assert api_client.get(f"{P}/tasks/?page=1&q=alpha").json()["count"] == 6
    assert api_client.get(f"{P}/tasks/?page=1&priority=1").json()["count"] == 3
    assert api_client.get(f"{P}/tasks/?page=1&status=complete").json()["count"] == 0
    assert api_client.get(f"{P}/tasks/?page=x").status_code == 400


def test_pagination_never_leaks_other_users_rows(api_client, owner):
    other = make_personal_workspace(UserFactory(), "UTC")
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=other, title="not mine")
    assert api_client.get(f"{P}/tasks/?page=1&q=not").json()["count"] == 0


def test_routines_filter(api_client, owner):
    for title, freq in (("run", "daily"), ("swim", "weekdays")):
        api_client.post(f"{P}/routines/", {"title": title, "recurrence_rule": {"freq": freq}, "start_date": "2030-01-01", "duration_minutes": 30}, format="json")
    assert api_client.get(f"{P}/routines/?page=1&freq=weekdays").json()["count"] == 1
    assert api_client.get(f"{P}/routines/?page=1&q=ru").json()["results"][0]["title"] == "run"


def test_manual_reminder_creates_notification_only_for_owner(api_client, owner):
    rid = api_client.post(f"{P}/reminders/", {"title": "Vitamins", "reminder_type": "general", "schedule": {"times": ["08:00"]}}, format="json").json()["id"]
    assert api_client.post(f"{P}/reminders/{rid}/remind-now/", {}, format="json").status_code == 200
    assert Notification.objects.filter(recipient=owner, type="reminder", title="Vitamins").count() == 1
    stranger = Reminder.objects.create(workspace=make_personal_workspace(UserFactory(), "UTC"), title="x", schedule={})
    assert api_client.post(f"{P}/reminders/{stranger.id}/remind-now/", {}, format="json").status_code == 404


def test_tick_fires_due_task_alert_once(api_client, owner):
    ws = PersonalWorkspace.objects.get(owner_user=owner)
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=ws, title="Call mum", due_at=timezone.now() + timedelta(minutes=10))
    for _ in range(2):
        assert api_client.post("/api/v1/notifications/tick/", {}, format="json").status_code == 200
    assert Notification.objects.filter(recipient=owner, type="task_due").count() == 1  # deduped


def test_overview_has_dashboard_data(api_client, owner):
    ws = PersonalWorkspace.objects.get(owner_user=owner)
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=ws, title="x")
    d = api_client.get(f"{P}/overview/").json()
    assert len(d["days"]) == 7 and d["counts"] == {"tasks": 1, "routines": 0}
    assert {"streak", "today_tasks", "today_routines"} <= d.keys()


def test_plan_day_places_tasks_without_overlap_and_is_idempotent(api_client, owner):
    ws = PersonalWorkspace.objects.get(owner_user=owner)
    today = timezone.now().date()
    for i in range(3):
        PersonalTask.objects.create(workspace=ws, title=f"t{i}", planned_date=today, current_date=today, estimate_minutes=30, priority=i + 1)
    r = api_client.post(f"{P}/plan-day/", {}, format="json")
    assert r.status_code == 200
    out = r.json()
    assert len(out["planned"]) + len(out["unplaced"]) == 3
    from apps.personal.models import ScheduleBlock

    blocks = list(ScheduleBlock.objects.filter(workspace=ws, object_type="task").order_by("start_at"))
    assert all(a.end_at <= b.start_at for a, b in zip(blocks, blocks[1:], strict=False))  # no overlaps
    again = api_client.post(f"{P}/plan-day/", {}, format="json").json()
    assert again["planned"] == []  # already planned: nothing duplicated


def test_plan_day_is_owner_only(api_client, owner):
    other = make_personal_workspace(UserFactory(), "UTC")
    today = timezone.now().date()
    PersonalTask.objects.create(workspace=other, title="theirs", planned_date=today, current_date=today)
    api_client.post(f"{P}/plan-day/", {}, format="json")
    from apps.personal.models import ScheduleBlock

    assert not ScheduleBlock.objects.filter(workspace=other).exists()


def test_overview_level_and_achievements_are_derived_from_real_work(api_client, owner):
    ws = PersonalWorkspace.objects.get(owner_user=owner)
    today = timezone.now().date()
    for i in range(3):
        PersonalTask.objects.create(workspace=ws, title=f"d{i}", status="complete", planned_date=today, current_date=today)
    lv = api_client.get(f"{P}/overview/").json()["level"]
    assert lv["xp"] == 30 and lv["level"] == 1 and lv["next_level_at"] == 40
    got = {a["id"]: a for a in lv["achievements"]}
    assert got["first_step"]["earned"] and not got["ten_done"]["earned"] and got["ten_done"]["progress"] == 3
