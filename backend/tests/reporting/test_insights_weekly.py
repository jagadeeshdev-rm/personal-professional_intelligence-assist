import pytest
from django.core import mail

from tests.factories import as_workspace, make_task

pytestmark = pytest.mark.django_db
R = "/api/v1/reports"


def get(client, user, path):
    as_workspace(client, user, "professional")
    r = client.get(f"{R}{path}")
    assert r.status_code == 200, r.content
    return r.json()


def test_recurring_blockers_grouped_by_normalized_reason(api_client, w, data):
    d = get(api_client, w.lead, "/insights/")
    rb = [i for i in d["observed"] if i["type"] == "recurring_blocker"]
    assert len(rb) == 1 and rb[0]["count"] == 2
    assert set(rb[0]["source_task_ids"]) == {data.blocked1.id, data.blocked2.id}


def test_single_blocker_is_not_recurring(api_client, w, proj):
    make_task(w, proj, w.m_emp1, status="blocked", blocked_reason="only once")
    assert not [i for i in get(api_client, w.lead, "/insights/")["observed"] if i["type"] == "recurring_blocker"]


def test_postponement_summary_lists_recorded_reasons(api_client, w, data):
    from apps.professional_tasks.models import DueDateHistory

    DueDateHistory.objects.create(task=data.postponed, from_due_at=None, to_due_at=data.postponed.due_at,
                                  reason="vendor delay", revised_estimate_minutes=60, requested_by=w.m_emp1)
    ps = [i for i in get(api_client, w.lead, "/insights/")["observed"] if i["type"] == "postponement"]
    assert ps and ps[0]["reasons"] == ["vendor delay"] and ps[0]["source_task_ids"] == [data.postponed.id]


def test_overload_and_redistribution_suggestion_needs_review(api_client, w, proj):
    from apps.professional_tasks.models import WorkAvailability

    wins = [{"weekday": d, "start": "09:00", "end": "17:00"} for d in range(5)]
    for m in (w.m_emp1, w.m_emp2):
        WorkAvailability.objects.create(membership=m, timezone="UTC", weekly_windows=wins)
    big = [make_task(w, proj, w.m_emp1, status="assigned", due_in_days=5, estimate_minutes=3000, title=f"B{i}") for i in range(2)]
    d = get(api_client, w.lead, "/insights/")
    ov = next(i for i in d["observed"] if i["type"] == "overload")
    assert ov["membership_id"] == w.m_emp1.id and ov["effort_minutes"] > ov["capacity_minutes"]
    sg = d["suggestions"][0]
    assert sg["type"] == "redistribute" and sg["from_membership_id"] == w.m_emp1.id and sg["to_membership_id"] == w.m_emp2.id
    assert sg["task_id"] in {t.id for t in big} and sg["requires_manager_review"] is True
    from apps.professional_tasks.models import Task

    assert Task.objects.get(pk=sg["task_id"]).assignee_id == w.m_emp1.id  # nothing was changed


def test_suggestions_never_target_people_outside_scope_or_project(api_client, w, proj):
    from apps.professional_tasks.models import WorkAvailability

    wins = [{"weekday": d, "start": "09:00", "end": "17:00"} for d in range(5)]
    for m in (w.m_emp1, w.m_emp3):
        WorkAvailability.objects.create(membership=m, timezone="UTC", weekly_windows=wins)
    for i in range(2):
        make_task(w, proj, w.m_emp1, status="assigned", due_in_days=5, estimate_minutes=3000, title=f"B{i}")
    d = get(api_client, w.lead, "/insights/")
    assert all(s["to_membership_id"] != w.m_emp3.id for s in d["suggestions"])


def test_observed_facts_and_interpretation_are_separate_and_linked(api_client, w, data, settings):
    d = get(api_client, w.lead, "/insights/")
    assert all(i["kind"] == "observed" and i["source_task_ids"] for i in d["observed"])
    assert all(s["kind"] == "suggestion" for s in d["suggestions"])
    assert d["interpretation"] is None  # AI off: nothing invented
    assert "decision support" in d["disclaimer"].lower()


def test_ai_interpretation_is_labelled_and_sees_only_scoped_facts(api_client, w, data, settings):
    from tests.intelligence.fakes import FakeProvider

    settings.AI_ENABLED = True
    settings.AI_PROVIDER_CLASS = "tests.intelligence.fakes.FakeProvider"
    FakeProvider.prompts, FakeProvider.reply = [], {"summary": "Two tasks are stuck on the same vendor."}
    d = get(api_client, w.lead, "/insights/")
    assert d["interpretation"]["kind"] == "interpretation" and d["interpretation"]["text"]
    assert "DEPT-B-SECRET-TASK" not in " ".join(FakeProvider.prompts) and FakeProvider.prompts


def test_ai_failure_falls_back_to_no_interpretation(api_client, w, data, settings):
    from tests.intelligence.fakes import FakeProvider

    settings.AI_ENABLED = True
    settings.AI_PROVIDER_CLASS = "tests.intelligence.fakes.FakeProvider"
    FakeProvider.reply = RuntimeError("down")
    assert get(api_client, w.lead, "/insights/")["interpretation"] is None


# ---------- weekly summary ----------
def test_weekly_endpoint_counts_recent_completions_and_upcoming(api_client, w, data):
    d = get(api_client, w.lead, "/weekly/")
    assert d["completed_last_7_days"]["count"] == 1 and d["completed_last_7_days"]["task_ids"] == [data.done.id]
    assert d["blocked_now"]["count"] == 2 and d["overdue_now"]["count"] == 1
    assert d["due_next_7_days"]["task_ids"]


def test_weekly_endpoint_available_to_any_member_for_own_work(api_client, w, data):
    d = get(api_client, w.emp1, "/weekly/")
    assert d["scope"] == "own"
    assert set(d["blocked_now"]["task_ids"]) == {data.blocked1.id}


def test_weekly_task_notifies_each_member_once_per_week_professional_only(w, data, settings):
    from apps.notifications.models import Notification
    from apps.reporting import tasks

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    n = tasks.weekly_summaries()["sent"]
    assert n >= 4
    assert tasks.weekly_summaries()["sent"] == 0  # deduped within the ISO week
    qs = Notification.objects.filter(type="weekly_summary")
    assert set(qs.values_list("workspace_type", flat=True)) == {"professional"}
    lead_note = qs.get(recipient=w.lead)
    assert "DEPT-B-SECRET-TASK" not in lead_note.body and lead_note.body
    assert not mail.outbox  # weekly summaries are in-app only


def test_weekly_task_registered_and_scheduled():
    from django.conf import settings

    from config.celery import app

    app.loader.import_default_modules()
    assert "reporting.weekly_summaries" in app.tasks and "reporting-weekly-summaries" in settings.CELERY_BEAT_SCHEDULE


# ---------- export ----------
def test_csv_export_is_scoped_and_neutralizes_formulas(api_client, w, proj, data):
    make_task(w, proj, w.m_emp1, status="assigned", title="=HYPERLINK(\"http://evil\")")
    as_workspace(api_client, w.lead, "professional")
    r = api_client.get(f"{R}/team/export/")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    body = r.content.decode()
    assert "Build API" in body and "DEPT-B-SECRET-TASK" not in body
    import csv
    import io

    cells = [c for row in csv.reader(io.StringIO(body)) for c in row]
    assert any(c.startswith("'=HYPERLINK") for c in cells) and not any(c.startswith("=") for c in cells)
    from apps.audit.models import AuditEvent

    assert AuditEvent.objects.filter(action="report.export", actor=w.lead).exists()


