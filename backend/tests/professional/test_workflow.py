import pytest
from django.utils import timezone

from tests.factories import as_workspace, build_world, make_project, make_task

pytestmark = pytest.mark.django_db
PRO = "/api/v1/professional"


@pytest.fixture
def w():
    return build_world()


@pytest.fixture
def proj(w):
    return make_project(w, owner=w.m_lead, members=[w.m_emp1, w.m_emp2], leads=[w.m_lead])


def tr(c, task, to, status=200, **kw):
    r = c.post(f"{PRO}/tasks/{task.id}/transition/", {"to": to, **kw}, format="json")
    assert r.status_code == status, (to, r.status_code, r.content)
    return r.json()


def future(days=10):
    return (timezone.now() + timezone.timedelta(days=days)).isoformat()


# ---------- creation / assignment ----------
def test_manager_creates_and_assigns_task_to_project_member(api_client, w, proj):
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(
        f"{PRO}/tasks/",
        {
            "project_id": proj.id,
            "title": "Build API",
            "acceptance_criteria": "tests pass",
            "assignee_membership_id": w.m_emp1.id,
            "due_at": future(),
            "estimate_minutes": 120,
        },
        format="json",
    )
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["status"] == "assigned" and body["original_due_at"] == body["due_at"]
    assert body["assignee"]["membership_id"] == w.m_emp1.id


def test_task_without_acceptance_criteria_stays_backlog(api_client, w, proj):
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(
        f"{PRO}/tasks/",
        {"project_id": proj.id, "title": "t", "assignee_membership_id": w.m_emp1.id},
        format="json",
    )
    assert r.json()["status"] == "backlog"


def test_cannot_assign_non_project_member_or_out_of_scope(api_client, w, proj):
    other = make_project(w, owner=w.m_dm_a, members=[w.m_emp2])  # lead has no role here
    as_workspace(api_client, w.lead, "professional")
    cases = [(proj.id, w.m_emp3.id), (other.id, w.m_emp2.id)]  # non-member; out-of-scope project
    for project_id, target in cases:
        r = api_client.post(
            f"{PRO}/tasks/",
            {
                "project_id": project_id,
                "title": "t",
                "acceptance_criteria": "x",
                "assignee_membership_id": target,
            },
            format="json",
        )
        assert r.status_code in (400, 403, 404), (target, r.status_code)


def test_project_lead_may_assign_project_member_outside_reporting_line(api_client, w, proj):
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(
        f"{PRO}/tasks/",
        {
            "project_id": proj.id,
            "title": "t",
            "acceptance_criteria": "x",
            "assignee_membership_id": w.m_emp2.id,
        },
        format="json",
    )
    assert r.status_code == 201, r.content


def test_employee_cannot_create_or_assign(api_client, w, proj):
    as_workspace(api_client, w.emp1, "professional")
    r = api_client.post(f"{PRO}/tasks/", {"project_id": proj.id, "title": "t"}, format="json")
    assert r.status_code == 403


def test_task_in_other_org_project_rejected(api_client, w, proj):
    from tests.factories import OrganizationFactory, UserFactory, make_membership

    org2 = OrganizationFactory()
    m2 = make_membership(org2, UserFactory(), "team_lead")
    from apps.projects.models import Project

    p2 = Project.objects.create(organization=org2, name="Other", owner_membership=m2)
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(f"{PRO}/tasks/", {"project_id": p2.id, "title": "t"}, format="json")
    assert r.status_code in (400, 404)


# ---------- status machine ----------
ALL = [
    "backlog",
    "assigned",
    "scheduled",
    "in_progress",
    "submitted_for_review",
    "changes_requested",
    "completed",
    "blocked",
    "postponed",
]
LEGAL = {
    ("assigned", "scheduled"),
    ("assigned", "in_progress"),
    ("assigned", "blocked"),
    ("assigned", "postponed"),
    ("scheduled", "in_progress"),
    ("scheduled", "assigned"),
    ("scheduled", "blocked"),
    ("scheduled", "postponed"),
    ("in_progress", "blocked"),
    ("in_progress", "postponed"),
    ("changes_requested", "in_progress"),
    ("changes_requested", "blocked"),
    ("blocked", "in_progress"),
    ("blocked", "scheduled"),
    ("blocked", "assigned"),
    ("blocked", "postponed"),
    ("postponed", "assigned"),
    ("postponed", "scheduled"),
    ("postponed", "in_progress"),
}


@pytest.mark.parametrize("frm", ALL)
@pytest.mark.parametrize("to", ALL)
def test_transition_matrix_for_assignee(api_client, w, proj, frm, to):
    if frm == to:
        pytest.skip("no-op")
    t = make_task(w, proj, w.m_emp1, status=frm)
    as_workspace(api_client, w.emp1, "professional")
    extra = {}
    if to == "blocked":
        extra = {"reason": "waiting on infra"}
    if to == "postponed":
        extra = {"reason": "scope", "new_due_at": future(20), "revised_estimate_minutes": 90}
    r = api_client.post(f"{PRO}/tasks/{t.id}/transition/", {"to": to, **extra}, format="json")
    if (frm, to) in LEGAL:
        assert r.status_code == 200, (frm, to, r.content)
        assert r.json()["status"] == to
    else:
        assert r.status_code in (400, 403, 409), (frm, to, r.status_code)
        t.refresh_from_db()
        assert t.status == frm


def test_blocked_requires_reason(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.emp1, "professional")
    tr(api_client, t, "blocked", 400)
    r = tr(api_client, t, "blocked", reason="waiting on API keys")
    assert r["blocked_reason"] == "waiting on API keys"
    r = tr(api_client, t, "in_progress")
    assert r["blocked_reason"] == ""


def test_status_history_recorded_with_actor_and_reason(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="assigned")
    as_workspace(api_client, w.emp1, "professional")
    tr(api_client, t, "in_progress")
    tr(api_client, t, "blocked", reason="r1")
    from apps.professional_tasks.models import TaskStatusHistory

    rows = list(TaskStatusHistory.objects.filter(task=t).order_by("id"))
    assert [(x.from_status, x.to_status) for x in rows] == [
        ("assigned", "in_progress"),
        ("in_progress", "blocked"),
    ]
    assert rows[1].actor_membership_id == w.m_emp1.id and rows[1].reason == "r1"


def test_history_rows_are_immutable(w, proj):
    from apps.professional_tasks.models import TaskStatusHistory

    t = make_task(w, proj, w.m_emp1)
    h = TaskStatusHistory.objects.create(
        task=t, from_status="a", to_status="b", actor_membership=w.m_emp1
    )
    h.reason = "tampered"
    with pytest.raises(PermissionError):
        h.save()
    with pytest.raises(PermissionError):
        h.delete()


def test_other_employee_cannot_transition_task(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="assigned")
    as_workspace(api_client, w.emp2, "professional")
    r = api_client.post(f"{PRO}/tasks/{t.id}/transition/", {"to": "in_progress"}, format="json")
    assert r.status_code == 404  # not visible at all


# ---------- postponement ----------
def test_postpone_keeps_original_due_and_records_history(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    original = t.original_due_at
    as_workspace(api_client, w.emp1, "professional")
    tr(api_client, t, "postponed", 400)  # needs reason, date, estimate
    tr(api_client, t, "postponed", 400, reason="x", new_due_at=future(20))
    r = tr(
        api_client,
        t,
        "postponed",
        reason="vendor delay",
        new_due_at=future(20),
        revised_estimate_minutes=180,
    )
    t.refresh_from_db()
    assert t.original_due_at == original and t.due_at > original
    hist = r["due_date_history"]
    assert len(hist) == 1 and hist[0]["reason"] == "vendor delay"
    assert hist[0]["revised_estimate_minutes"] == 180
    assert hist[0]["requested_by"] == w.m_emp1.id and hist[0]["approved_by"] is None
    # second postponement keeps both entries and the same original
    tr(api_client, t, "assigned")
    r = tr(
        api_client,
        t,
        "postponed",
        reason="again",
        new_due_at=future(40),
        revised_estimate_minutes=200,
    )
    assert len(r["due_date_history"]) == 2
    t.refresh_from_db()
    assert t.original_due_at == original


def test_due_dates_cannot_be_changed_by_patch(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1)
    as_workspace(api_client, w.lead, "professional")
    api_client.patch(
        f"{PRO}/tasks/{t.id}/", {"due_at": future(99), "original_due_at": future(99)}, format="json"
    )
    before = (t.due_at, t.original_due_at)
    t.refresh_from_db()
    assert (t.due_at, t.original_due_at) == before


def test_original_due_at_immutable_on_model(w, proj):
    t = make_task(w, proj, w.m_emp1)
    t.original_due_at = t.original_due_at + timezone.timedelta(days=5)
    with pytest.raises(PermissionError):
        t.save()


def test_manager_postponement_records_approver(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="assigned")
    as_workspace(api_client, w.lead, "professional")
    r = tr(
        api_client,
        t,
        "postponed",
        reason="re-plan",
        new_due_at=future(15),
        revised_estimate_minutes=60,
    )
    assert r["due_date_history"][0]["approved_by"] == w.m_lead.id
    assert r["due_date_history"][0]["requested_by"] == w.m_lead.id


# ---------- dependencies ----------
def test_dependency_blocks_start_until_prerequisite_complete(api_client, w, proj):
    pre = make_task(w, proj, w.m_emp2, status="in_progress", title="pre")
    t = make_task(w, proj, w.m_emp1, status="assigned", title="main")
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(
        f"{PRO}/tasks/{t.id}/dependencies/", {"depends_on_id": pre.id}, format="json"
    )
    assert r.status_code == 201, r.content
    as_workspace(api_client, w.emp1, "professional")
    r = api_client.post(f"{PRO}/tasks/{t.id}/transition/", {"to": "in_progress"}, format="json")
    assert r.status_code == 409 and r.json()["code"] == "blocked_by_dependency"
    detail = api_client.get(f"{PRO}/tasks/{t.id}/").json()
    assert detail["is_blocked_by_dependency"] is True
    assert detail["blocked_by"][0]["id"] == pre.id and detail["blocked_by"][0]["title"] == "pre"
    pre.status = "completed"
    pre.save()
    assert (
        api_client.post(
            f"{PRO}/tasks/{t.id}/transition/", {"to": "in_progress"}, format="json"
        ).status_code
        == 200
    )


def test_dependency_hidden_blocker_details_not_leaked(api_client, w, proj):
    other_proj = make_project(w, owner=w.m_dm_a, members=[w.m_emp3])
    secret = make_task(w, other_proj, w.m_emp3, status="in_progress", title="SECRET-PRE")
    t = make_task(w, proj, w.m_emp1, status="assigned")
    from apps.professional_tasks.models import TaskDependency

    TaskDependency.objects.create(task=t, depends_on=secret)
    as_workspace(api_client, w.emp1, "professional")
    d = api_client.get(f"{PRO}/tasks/{t.id}/").json()
    assert d["is_blocked_by_dependency"] is True
    assert "SECRET-PRE" not in str(d) and d["hidden_blockers"] == 1


def test_dependency_cycle_and_self_rejected(api_client, w, proj):
    a = make_task(w, proj, w.m_emp1)
    b = make_task(w, proj, w.m_emp1)
    as_workspace(api_client, w.lead, "professional")
    assert (
        api_client.post(
            f"{PRO}/tasks/{a.id}/dependencies/", {"depends_on_id": a.id}, format="json"
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            f"{PRO}/tasks/{a.id}/dependencies/", {"depends_on_id": b.id}, format="json"
        ).status_code
        == 201
    )
    assert (
        api_client.post(
            f"{PRO}/tasks/{b.id}/dependencies/", {"depends_on_id": a.id}, format="json"
        ).status_code
        == 400
    )


# ---------- submission / review ----------
def _submit(c, t, **kw):
    return c.post(f"{PRO}/tasks/{t.id}/submit/", kw, format="json")


def test_submit_review_approve_flow(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.emp1, "professional")
    assert _submit(api_client, t).status_code == 400  # needs notes or evidence
    r = _submit(
        api_client, t, notes="done", evidence_type="link", evidence_reference="https://ci/1"
    )
    assert r.status_code == 201, r.content
    t.refresh_from_db()
    assert t.status == "submitted_for_review"
    # assignee cannot review own work
    r = api_client.post(
        "/api/v1/manager/reviews/", {"task_id": t.id, "decision": "approved"}, format="json"
    )
    assert r.status_code in (403, 404)
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(
        "/api/v1/manager/reviews/",
        {"task_id": t.id, "decision": "approved", "comments": "nice"},
        format="json",
    )
    assert r.status_code == 201, r.content
    t.refresh_from_db()
    assert t.status == "completed"


def test_changes_requested_needs_comments_and_employee_sees_feedback(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="submitted_for_review")
    as_workspace(api_client, w.lead, "professional")
    bad = api_client.post(
        "/api/v1/manager/reviews/",
        {"task_id": t.id, "decision": "changes_requested"},
        format="json",
    )
    assert bad.status_code == 400
    ok = api_client.post(
        "/api/v1/manager/reviews/",
        {"task_id": t.id, "decision": "changes_requested", "comments": "add tests"},
        format="json",
    )
    assert ok.status_code == 201
    as_workspace(api_client, w.emp1, "professional")
    d = api_client.get(f"{PRO}/tasks/{t.id}/").json()
    assert d["status"] == "changes_requested" and d["reviews"][0]["comments"] == "add tests"
    assert (
        api_client.post(
            f"{PRO}/tasks/{t.id}/transition/", {"to": "in_progress"}, format="json"
        ).status_code
        == 200
    )


def test_review_requires_submitted_state_and_scope(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(
        "/api/v1/manager/reviews/", {"task_id": t.id, "decision": "approved"}, format="json"
    )
    assert r.status_code == 409
    other = make_project(w, owner=w.m_dm_a, members=[w.m_emp3])
    t2 = make_task(w, other, w.m_emp3, status="submitted_for_review")
    r = api_client.post(
        "/api/v1/manager/reviews/", {"task_id": t2.id, "decision": "approved"}, format="json"
    )
    assert r.status_code == 404  # emp3 not in lead's scope


def test_manager_cannot_submit_for_employee_and_employee_cannot_review(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.lead, "professional")
    assert _submit(api_client, t, notes="forged").status_code == 403
    t.status = "submitted_for_review"
    t.save()
    as_workspace(api_client, w.emp2, "professional")
    r = api_client.post(
        "/api/v1/manager/reviews/", {"task_id": t.id, "decision": "approved"}, format="json"
    )
    assert r.status_code in (403, 404)


def test_evidence_required_by_project_policy(api_client, w):
    p = make_project(w, owner=w.m_lead, members=[w.m_emp1], require_evidence=True)
    t = make_task(w, p, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.emp1, "professional")
    assert _submit(api_client, t, notes="done").status_code == 400
    assert (
        _submit(
            api_client, t, notes="done", evidence_type="test_result", evidence_reference="run-9"
        ).status_code
        == 201
    )


def test_self_completion_only_if_policy_allows(api_client, w):
    p = make_project(w, owner=w.m_lead, members=[w.m_emp1])
    t = make_task(w, p, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.emp1, "professional")
    tr(api_client, t, "completed", 403)
    p.allow_self_completion = True
    p.save()
    assert tr(api_client, t, "completed")["status"] == "completed"


# ---------- scheduling (professional) ----------
def test_professional_schedule_uses_availability_and_moves_to_scheduled(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="assigned", estimate_minutes=60)
    as_workspace(api_client, w.emp1, "professional")
    r = api_client.post(f"{PRO}/tasks/{t.id}/suggest-slot/", {}, format="json")
    assert r.status_code == 200 and r.json()["slot"] and r.json()["code"] == "ok"
    r = api_client.post(f"{PRO}/tasks/{t.id}/schedule/", {}, format="json")
    assert r.status_code == 201, r.content
    t.refresh_from_db()
    assert t.status == "scheduled"
    from apps.professional_tasks.models import ProfessionalScheduleBlock

    assert ProfessionalScheduleBlock.objects.filter(task=t, membership=w.m_emp1).count() == 1


def test_professional_schedule_unplaceable_returns_reason(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="assigned", estimate_minutes=60, due_in_days=0)
    as_workspace(api_client, w.emp1, "professional")
    r = api_client.post(f"{PRO}/tasks/{t.id}/schedule/", {"earliest": future(30)}, format="json")
    assert r.status_code == 409 and r.json()["reason"]
