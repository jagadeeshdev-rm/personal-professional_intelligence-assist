import pytest
from django.utils import timezone

from tests.factories import as_workspace, make_task

from .conftest import hist

pytestmark = pytest.mark.django_db
R = "/api/v1/reports"


def get(client, user, path, status=200):
    as_workspace(client, user, "professional")
    r = client.get(f"{R}{path}")
    assert r.status_code == status, (path, r.status_code, r.content)
    return r.json() if status == 200 else r


# ---------- team ----------
def test_team_report_counts_overdue_blockers_and_links_records(api_client, w, data):
    d = get(api_client, w.lead, "/team/")
    assert d["totals"]["by_status"] == {"in_progress": 1, "completed": 1, "blocked": 2, "postponed": 1}
    assert d["totals"]["overdue"]["count"] == 1 and d["totals"]["overdue"]["task_ids"] == [data.blocked1.id]
    ids = {b["task_id"] for b in d["blockers"]}
    assert ids == {data.blocked1.id, data.blocked2.id} and d["blockers"][0]["reason"]
    proj = next(p for p in d["by_project"] if p["project_id"] == data.project.id)
    assert proj["by_status"]["blocked"] == 2 and set(proj["task_ids"]) >= {data.progress.id, data.done.id}


def test_team_report_only_includes_in_scope_work(api_client, w, data):
    body = str(get(api_client, w.lead, "/team/"))
    assert "DEPT-B-SECRET-TASK" not in body and w.emp3.email not in body
    assert data.theirs.id not in {i for p in get(api_client, w.lead, "/team/")["by_project"] for i in p["task_ids"]}


def test_exec_sees_org_wide(api_client, w, data):
    d = get(api_client, w.exec_, "/team/")
    assert data.theirs.id in {i for p in d["by_project"] for i in p["task_ids"]}


def test_report_explains_data_and_does_not_rank_people(api_client, w, data):
    d = get(api_client, w.lead, "/team/")
    assert d["explanation"]["data_used"] and d["explanation"]["definitions"] and d["explanation"]["notes"]
    def keys(x):
        if isinstance(x, dict):
            for k, v in x.items():
                yield k
                yield from keys(v)
        elif isinstance(x, list):
            for v in x:
                yield from keys(v)

    assert not any(w in str(k).lower() for k in keys(d) for w in ("rank", "score", "leaderboard", "performer"))
    assert [m["membership_id"] for m in d["members"]] == sorted(m["membership_id"] for m in d["members"])
    for m in d["members"]:  # context accompanies counts, so completion count alone is never the story
        assert {"open_effort_minutes", "postponed", "blocked"} <= set(m)


def test_review_section_turnaround_and_queue(api_client, w, proj):
    from apps.professional_tasks.models import ManagerReview, TaskSubmission

    t1 = make_task(w, proj, w.m_emp1, status="submitted_for_review", title="Awaiting")
    t2 = make_task(w, proj, w.m_emp1, status="changes_requested", title="Changes")
    t3 = make_task(w, proj, w.m_emp1, status="completed", title="Reviewed")
    s = TaskSubmission.objects.create(task=t3, submitted_by=w.m_emp1, notes="n")
    TaskSubmission.objects.filter(pk=s.pk).update(submitted_at=timezone.now() - timezone.timedelta(hours=10))
    ManagerReview.objects.create(task=t3, reviewer=w.m_lead, decision="approved", comments="")
    d = get(api_client, w.lead, "/team/")["reviews"]
    assert d["awaiting_review"]["task_ids"] == [t1.id] and d["changes_requested"]["task_ids"] == [t2.id]
    assert d["turnaround_hours"]["sample_size"] == 1 and 9.5 < d["turnaround_hours"]["average"] < 10.5


def test_workload_capacity_warning_with_numbers_and_unknown_capacity(api_client, w, proj):
    from apps.professional_tasks.models import WorkAvailability

    WorkAvailability.objects.create(membership=w.m_emp1, timezone="UTC", weekly_windows=[
        {"weekday": d, "start": "09:00", "end": "17:00"} for d in range(5)])  # 2400 min/week
    for i in range(2):
        make_task(w, proj, w.m_emp1, status="assigned", due_in_days=5, estimate_minutes=3000, title=f"Big{i}")
    make_task(w, proj, w.m_emp2, status="assigned", due_in_days=5, estimate_minutes=9999, title="NoAvail")
    d = get(api_client, w.lead, "/team/")["workload"]
    e1 = next(m for m in d["members"] if m["membership_id"] == w.m_emp1.id)
    assert e1["capacity_known"] and e1["capacity_minutes"] == 4800 and e1["effort_minutes"] == 6000
    assert e1["warning"] == "over_capacity" and len(e1["task_ids"]) == 2
    e2 = next(m for m in d["members"] if m["membership_id"] == w.m_emp2.id)
    assert e2["capacity_known"] is False and e2["warning"] is None  # no guessing without stated capacity


def test_schedule_adherence_compares_planned_blocks_to_actual(api_client, w, proj):
    from apps.professional_tasks.models import ProfessionalScheduleBlock

    now = timezone.now()
    ontime = make_task(w, proj, w.m_emp1, status="completed", title="OnTime")
    late = make_task(w, proj, w.m_emp1, status="completed", title="Late")
    open_ = make_task(w, proj, w.m_emp1, status="blocked", title="Open", blocked_reason="vendor")
    for t, done_ago in ((ontime, 50), (late, 1)):
        hist(t, "completed", days_ago=0)
        from apps.professional_tasks.models import TaskStatusHistory

        TaskStatusHistory.objects.filter(task=t, to_status="completed").update(
            changed_at=now - timezone.timedelta(hours=done_ago))
    for t in (ontime, late, open_):
        ProfessionalScheduleBlock.objects.create(
            organization=w.org, membership=w.m_emp1, task=t, title=t.title,
            start_at=now - timezone.timedelta(hours=30), end_at=now - timezone.timedelta(hours=26))
    ad = get(api_client, w.lead, "/team/")["adherence"]
    assert ad["completed_by_block_end"]["task_ids"] == [ontime.id]
    assert ad["completed_late"]["task_ids"] == [late.id]
    assert ad["not_completed"]["task_ids"] == [open_.id] and "vendor" in str(ad["not_completed"]["context"])


# ---------- project ----------
def test_project_health_milestones_dependencies_and_acceptance(api_client, w, proj, data):
    from apps.professional_tasks.models import TaskDependency
    from apps.projects.models import Milestone

    ms = Milestone.objects.create(project=proj, title="Beta release",
                                  target_date=(timezone.now() + timezone.timedelta(days=2)).date())
    data.progress.milestone = ms
    data.progress.save()
    TaskDependency.objects.create(task=data.progress, depends_on=data.blocked1)  # prerequisite is blocked + overdue
    d = get(api_client, w.lead, f"/project/{proj.id}/")
    risk = next(r for r in d["dependency_risks"] if r["task_id"] == data.progress.id)
    assert {"prerequisite_blocked", "prerequisite_overdue"} <= set(risk["reasons"])
    assert risk["prerequisite_task_ids"] == [data.blocked1.id]
    m = next(m for m in d["milestones"] if m["milestone_id"] == ms.id)
    assert m["at_risk"] is True and m["reasons"] and data.progress.id in m["task_ids"]
    assert d["acceptance"]["total"] >= 5 and d["acceptance"]["completed"] == 1
    assert d["open_blockers"] and d["explanation"]["definitions"]


def test_project_report_hides_unauthorized_tasks_but_reports_hidden_count(api_client, w, proj):
    hidden = make_task(w, proj, w.m_emp3, status="assigned", title="SECRET-HIDDEN")  # assignee emp3 is not in dm_a? dept B
    from apps.projects.models import ProjectMember

    ProjectMember.objects.create(project=proj, membership=w.m_emp3, project_role="member")
    make_task(w, proj, w.m_emp2, status="assigned", title="Visible")
    # emp-level manager without project lead role: dm_a sees reports' work only
    d = get(api_client, w.dm_a, f"/project/{proj.id}/")
    assert "SECRET-HIDDEN" not in str(d) and hidden.id not in d["task_ids"]
    assert d["coverage"]["hidden_task_count"] >= 1


def test_dependency_on_hidden_prerequisite_is_counted_not_named(api_client, w, proj):
    from apps.professional_tasks.models import TaskDependency

    pre = make_task(w, proj, w.m_emp3, status="in_progress", title="SECRET-PREREQ")
    mine = make_task(w, proj, w.m_emp1, status="assigned", title="Mine")
    TaskDependency.objects.create(task=mine, depends_on=pre)
    d = get(api_client, w.dm_a, f"/project/{proj.id}/")
    assert "SECRET-PREREQ" not in str(d)
    risk = next(r for r in d["dependency_risks"] if r["task_id"] == mine.id)
    assert risk["hidden_prerequisites"] == 1


def test_project_outside_scope_is_404(api_client, w, data):
    get(api_client, w.lead, f"/project/{data.other.id}/", status=404)


# ---------- member ----------
def test_member_report_for_report_and_audit(api_client, w, data):
    from apps.audit.models import AuditEvent
    from apps.professional_tasks.models import DueDateHistory, TaskSubmission

    TaskSubmission.objects.create(task=data.done, submitted_by=w.m_emp1, notes="done it", evidence_type="link")
    DueDateHistory.objects.create(task=data.postponed, from_due_at=data.postponed.due_at, to_due_at=data.postponed.due_at,
                                  reason="vendor delay", revised_estimate_minutes=90, requested_by=w.m_emp1)
    d = get(api_client, w.lead, f"/member/{w.m_emp1.id}/")
    assert d["banner"].startswith("Viewing professional workspace for")
    assert d["counts"]["by_status"]["blocked"] == 1 and d["counts"]["by_status"]["completed"] == 1
    assert d["submissions"][0]["task_id"] == data.done.id
    assert d["postponements"][0]["reason"] == "vendor delay"
    assert any(u["task_id"] == data.progress.id for u in d["upcoming"])
    assert AuditEvent.objects.filter(action="report.member.viewed", actor=w.lead).exists()


def test_member_report_scope(api_client, w, data):
    get(api_client, w.lead, f"/member/{w.m_emp3.id}/", status=404)  # other department
    get(api_client, w.lead, f"/member/{w.m_emp2.id}/", status=200)  # on a project the lead leads
    get(api_client, w.emp1, f"/member/{w.m_emp2.id}/", status=403)  # employees have no report permission


def test_employee_can_read_only_their_own_report(api_client, w, data):
    d = get(api_client, w.emp1, f"/member/{w.m_emp1.id}/")
    assert d["employee"]["membership_id"] == w.m_emp1.id


# ---------- permissions ----------
@pytest.mark.parametrize("path", ["/team/", "/insights/", "/team/export/"])
def test_employees_and_candidates_cannot_use_team_reports(api_client, w, data, path):
    for u in (w.emp1, w.emp2, w.cand):
        get(api_client, u, path, status=403)
        api_client.logout()


def test_reports_require_professional_context(api_client, w):
    api_client.force_login(w.lead)
    assert api_client.get(f"{R}/team/").status_code == 403
