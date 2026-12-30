from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from django.core import mail

from tests.factories import UserFactory, as_workspace, build_world, make_personal_workspace

pytestmark = pytest.mark.django_db


def pws(user, tz="UTC", **prefs):
    ws = make_personal_workspace(user)
    ws.timezone = tz
    ws.save()
    if prefs:
        p = ws.preferences
        p.notification_settings = prefs
        p.save()
    return ws


# ---------- recipient integrity ----------
def test_personal_notification_only_to_owner():
    from apps.notifications.services import notify

    a, b = UserFactory(), UserFactory()
    ws = pws(a)
    n = notify(workspace_type="personal", workspace_id=ws.id, recipient=a, type="reminder", title="x")
    assert n.recipient_id == a.id
    with pytest.raises(PermissionError):
        notify(workspace_type="personal", workspace_id=ws.id, recipient=b, type="reminder", title="x")


def test_personal_notification_never_reaches_a_manager_or_org():
    from apps.notifications.services import notify

    w = build_world()
    ws = pws(w.emp1)
    for manager in (w.lead, w.dm_a, w.exec_, w.admin):
        with pytest.raises(PermissionError):
            notify(workspace_type="personal", workspace_id=ws.id, recipient=manager, type="reminder", title="x")


def test_professional_notification_only_to_active_members_of_that_org():
    from apps.notifications.services import notify

    w = build_world()
    outsider = UserFactory()
    notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.emp1, type="task_assigned", title="t")
    with pytest.raises(PermissionError):
        notify(workspace_type="professional", workspace_id=w.org.id, recipient=outsider, type="task_assigned", title="t")
    w.m_emp2.status = "ended"
    w.m_emp2.save()
    with pytest.raises(PermissionError):
        notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.emp2, type="task_assigned", title="t")


def test_dedupe_key_prevents_duplicates():
    from apps.notifications.models import Notification
    from apps.notifications.services import notify

    u = UserFactory()
    ws = pws(u)
    kw = dict(workspace_type="personal", workspace_id=ws.id, recipient=u, type="reminder", title="x", dedupe_key="k1")
    assert notify(**kw) is not None and notify(**kw) is None
    assert Notification.objects.count() == 1


# ---------- API ----------
def test_list_is_scoped_to_selected_workspace_and_recipient(api_client):
    from apps.notifications.services import notify

    w = build_world()
    ws = pws(w.emp1)
    notify(workspace_type="personal", workspace_id=ws.id, recipient=w.emp1, type="reminder", title="HOME-NOTE")
    notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.emp1, type="task_assigned", title="WORK-NOTE")
    notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.emp2, type="task_assigned", title="OTHER-NOTE")
    as_workspace(api_client, w.emp1, "personal")
    body = api_client.get("/api/v1/notifications/").json()
    titles = [n["title"] for n in body["results"]]
    assert titles == ["HOME-NOTE"] and body["unread"] == 1
    as_workspace(api_client, w.emp1, "professional")
    titles = [n["title"] for n in api_client.get("/api/v1/notifications/").json()["results"]]
    assert titles == ["WORK-NOTE"]


def test_mark_read_only_own(api_client):
    from apps.notifications.models import Notification
    from apps.notifications.services import notify

    w = build_world()
    mine = notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.emp1, type="t", title="a")
    theirs = notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.emp2, type="t", title="b")
    as_workspace(api_client, w.emp1, "professional")
    assert api_client.post(f"/api/v1/notifications/{theirs.id}/read/", {}, format="json").status_code == 404
    assert api_client.post(f"/api/v1/notifications/{mine.id}/read/", {}, format="json").status_code == 200
    assert Notification.objects.get(pk=mine.id).read_at and not Notification.objects.get(pk=theirs.id).read_at
    assert api_client.post("/api/v1/notifications/read-all/", {}, format="json").status_code == 200


def test_notifications_require_selected_workspace(api_client):
    api_client.force_login(UserFactory())
    assert api_client.get("/api/v1/notifications/").status_code == 403


# ---------- reminders ----------
def test_reminders_fire_once_at_local_time_to_owner_only():
    from apps.notifications.models import Notification
    from apps.notifications.services import fire_due_reminders
    from apps.personal.models import Reminder

    u = UserFactory()
    ws = pws(u, tz="Asia/Kolkata")
    Reminder.objects.create(workspace=ws, reminder_type="medication", title="Vitamin D",
                            schedule={"times": ["08:00", "20:00"]})
    Reminder.objects.create(workspace=ws, reminder_type="general", title="Off", schedule={"times": ["08:00"]}, enabled=False)
    ist = ZoneInfo("Asia/Kolkata")
    assert fire_due_reminders(datetime(2027, 3, 2, 7, 55, tzinfo=ist)) == 0
    assert fire_due_reminders(datetime(2027, 3, 2, 8, 2, tzinfo=ist)) == 1
    assert fire_due_reminders(datetime(2027, 3, 2, 8, 4, tzinfo=ist)) == 0  # deduped
    assert fire_due_reminders(datetime(2027, 3, 2, 20, 1, tzinfo=ist)) == 1
    assert fire_due_reminders(datetime(2027, 3, 3, 8, 1, tzinfo=ist)) == 1  # next day
    ns = Notification.objects.all()
    assert {n.recipient_id for n in ns} == {u.id} and {n.workspace_type for n in ns} == {"personal"}
    assert all(n.title == "Vitamin D" and n.body == "" for n in ns)  # no medical content beyond owner's own title


def test_reminder_not_fired_long_after_its_time():
    from apps.notifications.services import fire_due_reminders
    from apps.personal.models import Reminder

    u = UserFactory()
    ws = pws(u)
    Reminder.objects.create(workspace=ws, title="Old", schedule={"times": ["08:00"]})
    assert fire_due_reminders(datetime(2027, 3, 2, 15, 0, tzinfo=UTC)) == 0  # missed window: do not spam late


# ---------- daily summary ----------
def test_daily_summary_at_user_time_once_per_day_owner_only():
    from apps.notifications.models import Notification
    from apps.notifications.services import send_daily_summaries
    from apps.personal.models import PersonalTask

    w = build_world()
    ws = pws(w.emp1, daily_summary_time="07:30")
    pws(w.emp2)  # no preference set -> no summary
    PersonalTask.objects.create(workspace=ws, title="Write report", planned_date=datetime(2027, 3, 2).date(),
                                current_date=datetime(2027, 3, 2).date())
    assert send_daily_summaries(datetime(2027, 3, 2, 7, 0, tzinfo=UTC)) == 0
    assert send_daily_summaries(datetime(2027, 3, 2, 7, 31, tzinfo=UTC)) == 1
    assert send_daily_summaries(datetime(2027, 3, 2, 9, 0, tzinfo=UTC)) == 0
    n = Notification.objects.get()
    assert n.type == "daily_summary" and n.recipient_id == w.emp1.id and n.workspace_type == "personal" and n.body


def test_summary_not_sent_to_professional_audience():
    from apps.notifications.models import Notification
    from apps.notifications.services import send_daily_summaries

    w = build_world()
    pws(w.lead, daily_summary_time="07:00")
    send_daily_summaries(datetime(2027, 3, 2, 8, 0, tzinfo=UTC))
    assert not Notification.objects.exclude(recipient=w.lead).exists()
    assert not Notification.objects.filter(workspace_type="professional").exists()


# ---------- email ----------
def test_email_delivery_only_for_professional_approval_types(settings):
    from apps.notifications.services import notify
    from apps.notifications.tasks import deliver_email

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    w = build_world()
    ws = pws(w.emp1)
    p = notify(workspace_type="professional", workspace_id=w.org.id, recipient=w.lead,
               type="deadline_approval_requested", title="Approval needed")
    q = notify(workspace_type="personal", workspace_id=ws.id, recipient=w.emp1, type="reminder", title="Pills")
    assert deliver_email(p.id)["status"] == "sent" and deliver_email(p.id)["status"] == "skipped"  # once
    assert deliver_email(q.id)["status"] == "skipped"
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [w.lead.email]
    assert "Approval needed" in mail.outbox[0].subject


def test_tasks_registered_and_scheduled():
    from django.conf import settings

    from config.celery import app

    app.loader.import_default_modules()
    for n in ("notifications.fire_reminders", "notifications.daily_summaries", "notifications.deliver_email",
              "personal.refresh_schedules"):
        assert n in app.tasks
    for k in ("notifications-fire-reminders", "notifications-daily-summaries", "personal-refresh-schedules"):
        assert k in settings.CELERY_BEAT_SCHEDULE
