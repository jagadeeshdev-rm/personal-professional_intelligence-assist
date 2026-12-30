import pytest
from django.utils import timezone

from tests.factories import as_workspace, build_world, make_project, make_task

pytestmark = pytest.mark.django_db
PRO = "/api/v1/professional"
POLICY = "/api/v1/org/scheduling-policy/"
APPR = "/api/v1/manager/approvals/"


@pytest.fixture
def w():
    return build_world()


@pytest.fixture
def proj(w):
    return make_project(w, owner=w.m_lead, members=[w.m_emp1, w.m_emp2], leads=[w.m_lead])


def days(n):
    return (timezone.now() + timezone.timedelta(days=n)).isoformat()


def set_policy(client, w, hours=24, **extra):
    as_workspace(client, w.admin, "professional")
    r = client.put(POLICY, {"deadline_approval_threshold_hours": hours, **extra}, format="json")
    assert r.status_code == 200, r.content
    client.logout()


def postpone(client, task, who, to_days=20, status=None, **kw):
    as_workspace(client, who, "professional")
    r = client.post(f"{PRO}/tasks/{task.id}/transition/", {
        "to": "postponed", "reason": kw.pop("reason", "vendor delay"), "new_due_at": days(to_days),
        "revised_estimate_minutes": 180, **kw}, format="json")
    if status:
        assert r.status_code == status, r.content
    return r


# ---------- policy ----------
def test_only_org_configurers_can_set_policy(api_client, w):
    for u in (w.lead, w.dm_a, w.emp1, w.cand):
        as_workspace(api_client, u, "professional")
        assert api_client.put(POLICY, {"deadline_approval_threshold_hours": 1}, format="json").status_code == 403
        api_client.logout()
    set_policy(api_client, w, 12)
    as_workspace(api_client, w.admin, "professional")
    assert api_client.get(POLICY).json()["deadline_approval_threshold_hours"] == 12


def test_policy_is_per_organization(api_client, w):
    from apps.professional_tasks.models import OrgSchedulingPolicy
    from tests.factories import OrganizationFactory

    other = OrganizationFactory()
    set_policy(api_client, w, 5)
    assert not OrgSchedulingPolicy.objects.filter(organization=other).exists()


def test_policy_validates_input(api_client, w):
    as_workspace(api_client, w.admin, "professional")
    assert api_client.put(POLICY, {"deadline_approval_threshold_hours": -3}, format="json").status_code == 400
    assert api_client.put(POLICY, {"deadline_approval_threshold_hours": "abc"}, format="json").status_code == 400
    assert api_client.put(POLICY, {"deadline_approval_threshold_hours": None}, format="json").status_code == 200


# ---------- request flow ----------
def test_without_policy_postponement_applies_immediately_as_before(api_client, w, proj):
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    assert postpone(api_client, t, w.emp1, status=200)
    t.refresh_from_db()
    assert t.status == "postponed"


def test_large_shift_creates_request_and_leaves_task_untouched(api_client, w, proj):
    from apps.professional_tasks.models import DeadlineChangeRequest

    set_policy(api_client, w, 24)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    before = (t.status, t.due_at, t.estimate_minutes)
    r = postpone(api_client, t, w.emp1, status=202)
    assert r.json()["approval_required"] is True
    t.refresh_from_db()
    assert (t.status, t.due_at, t.estimate_minutes) == before
    req = DeadlineChangeRequest.objects.get()
    assert req.state == "pending" and req.requested_by_id == w.m_emp1.id and req.reason == "vendor delay"
    assert req.from_due_at == before[1]


def test_small_shift_under_threshold_applies_immediately(api_client, w, proj):
    set_policy(api_client, w, 24 * 30)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    postpone(api_client, t, w.emp1, to_days=12, status=200)
    t.refresh_from_db()
    assert t.status == "postponed"


def test_only_one_pending_request_per_task(api_client, w, proj):
    set_policy(api_client, w, 24)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    postpone(api_client, t, w.emp1, status=202)
    assert postpone(api_client, t, w.emp1).status_code == 409


def test_incomplete_request_is_rejected_before_creation(api_client, w, proj):
    set_policy(api_client, w, 24)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    as_workspace(api_client, w.emp1, "professional")
    r = api_client.post(f"{PRO}/tasks/{t.id}/transition/", {"to": "postponed", "reason": "x"}, format="json")
    assert r.status_code == 400


def test_manager_postponing_directly_needs_no_approval(api_client, w, proj):
    set_policy(api_client, w, 24)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    postpone(api_client, t, w.lead, status=200)
    t.refresh_from_db()
    assert t.status == "postponed"


# ---------- decisions ----------
def decide(client, req, who, decision="approve", status=None, **kw):
    as_workspace(client, who, "professional")
    r = client.post(f"{APPR}{req.id}/decide/", {"decision": decision, **kw}, format="json")
    if status:
        assert r.status_code == status, r.content
    return r


@pytest.fixture
def pending(api_client, w, proj):
    from apps.professional_tasks.models import DeadlineChangeRequest

    set_policy(api_client, w, 24)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    postpone(api_client, t, w.emp1, status=202)
    api_client.logout()
    return t, DeadlineChangeRequest.objects.get()


def test_scoped_manager_sees_and_approves_request(api_client, w, pending):
    from apps.audit.models import AuditEvent
    from apps.professional_tasks.models import DueDateHistory

    t, req = pending
    as_workspace(api_client, w.lead, "professional")
    rows = api_client.get(APPR).json()
    assert [r["id"] for r in rows] == [req.id]
    decide(api_client, req, w.lead, "approve", 200, comment="ok")
    t.refresh_from_db()
    req.refresh_from_db()
    assert req.state == "approved" and req.decided_by_id == w.m_lead.id and req.decided_at
    assert t.status == "postponed" and t.due_at > t.original_due_at and t.estimate_minutes == 180
    h = DueDateHistory.objects.get()
    assert h.approved_by_id == w.m_lead.id and h.requested_by_id == w.m_emp1.id
    ev = AuditEvent.objects.get(action="task.deadline.decided")
    assert ev.actor_id == w.lead.id and ev.metadata["decision"] == "approve"


def test_decision_is_final_and_single_shot(api_client, w, pending):
    t, req = pending
    decide(api_client, req, w.lead, "approve", 200)
    assert decide(api_client, req, w.lead, "reject", comment="no").status_code == 409


def test_reject_and_request_revision_require_comment_and_keep_task(api_client, w, pending):
    t, req = pending
    before = t.due_at
    decide(api_client, req, w.lead, "reject", 400)  # comment missing
    decide(api_client, req, w.lead, "reject", 200, comment="Too long, split it")
    t.refresh_from_db()
    req.refresh_from_db()
    assert req.state == "rejected" and t.status == "in_progress" and t.due_at == before and req.decision_comment


def test_request_revision_allows_a_new_request(api_client, w, pending):
    from apps.professional_tasks.models import DeadlineChangeRequest

    t, req = pending
    decide(api_client, req, w.lead, "request_revision", 200, comment="shorter please")
    req.refresh_from_db()
    assert req.state == "revision_requested"
    postpone(api_client, t, w.emp1, to_days=15, status=202)
    assert DeadlineChangeRequest.objects.count() == 2


def test_unauthorized_people_cannot_see_or_decide(api_client, w, pending):
    t, req = pending
    for u in (w.emp1, w.emp2, w.emp3, w.cand):  # requester can't approve own; peers lack permission
        r = decide(api_client, req, u, "approve")
        assert r.status_code in (403, 404), (u.full_name, r.status_code)
        api_client.logout()
    for u in (w.emp2, w.cand):
        as_workspace(api_client, u, "professional")
        assert api_client.get(APPR).status_code in (200, 403)
        if api_client.get(APPR).status_code == 200:
            assert api_client.get(APPR).json() == []
        api_client.logout()
    req.refresh_from_db()
    assert req.state == "pending"


def test_manager_outside_the_reporting_scope_cannot_decide(api_client, w, pending):
    t, req = pending
    from tests.factories import UserFactory, make_membership

    other = UserFactory()
    make_membership(w.org, other, "team_lead")  # has approve permission, but emp1 is not in their scope
    assert decide(api_client, req, other, "approve").status_code == 404
    as_workspace(api_client, other, "professional")
    assert api_client.get(APPR).json() == []


def test_requester_cannot_approve_even_if_they_hold_the_permission(api_client, w, proj):
    set_policy(api_client, w, 24)
    t = make_task(w, proj, w.m_emp1, status="in_progress")
    from apps.professional_tasks.models import DeadlineChangeRequest

    req = DeadlineChangeRequest.objects.create(
        task=t, requested_by=w.m_lead, from_due_at=t.due_at, to_due_at=t.due_at + timezone.timedelta(days=40),
        reason="r", revised_estimate_minutes=60)
    assert decide(api_client, req, w.lead, "approve").status_code in (403, 404)


def test_my_requests_lists_only_own(api_client, w, pending):
    t, req = pending
    as_workspace(api_client, w.emp1, "professional")
    assert [r["id"] for r in api_client.get(f"{PRO}/my-requests/").json()] == [req.id]
    api_client.logout()
    as_workspace(api_client, w.emp2, "professional")
    assert api_client.get(f"{PRO}/my-requests/").json() == []


# ---------- notifications from approvals ----------
def test_request_notifies_in_scope_approvers_only_and_decision_notifies_requester(api_client, w, pending):
    from apps.notifications.models import Notification

    t, req = pending
    got = set(Notification.objects.filter(type="deadline_approval_requested").values_list("recipient_id", flat=True))
    assert w.lead.id in got and w.emp1.id not in got and w.emp2.id not in got and w.cand.id not in got
    decide(api_client, req, w.lead, "approve", 200)
    assert Notification.objects.filter(type="deadline_decision", recipient=w.emp1).count() == 1


def test_approval_notifies_owners_of_dependent_tasks(api_client, w, proj, pending):
    from apps.notifications.models import Notification
    from apps.professional_tasks.models import TaskDependency

    t, req = pending
    dep = make_task(w, proj, w.m_emp2, status="assigned")
    TaskDependency.objects.create(task=dep, depends_on=t)
    decide(api_client, req, w.lead, "approve", 200)
    assert Notification.objects.filter(type="dependency_deadline_changed", recipient=w.emp2).count() == 1


# ---------- auto planning on assignment ----------
def test_assignment_notifies_assignee(api_client, w, proj):
    from apps.notifications.models import Notification

    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(f"{PRO}/tasks/", {
        "project_id": proj.id, "title": "Build", "acceptance_criteria": "ok",
        "assignee_membership_id": w.m_emp1.id, "due_at": days(10), "estimate_minutes": 60}, format="json")
    assert r.status_code == 201
    assert Notification.objects.filter(type="task_assigned", recipient=w.emp1).count() == 1
    assert r.json()["status"] == "assigned"  # auto-scheduling is opt-in per organization


def test_auto_schedule_on_assign_when_enabled(api_client, w, proj):
    from apps.notifications.models import Notification
    from apps.professional_tasks.models import ProfessionalScheduleBlock, WorkAvailability

    WorkAvailability.objects.create(membership=w.m_emp1, timezone="UTC", weekly_windows=[
        {"weekday": d, "start": "00:00", "end": "23:59"} for d in range(7)])
    set_policy(api_client, w, None, auto_schedule_on_assign=True)
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(f"{PRO}/tasks/", {
        "project_id": proj.id, "title": "Build", "acceptance_criteria": "ok",
        "assignee_membership_id": w.m_emp1.id, "due_at": days(10), "estimate_minutes": 60}, format="json")
    assert r.json()["status"] == "scheduled"
    assert ProfessionalScheduleBlock.objects.filter(membership=w.m_emp1).count() == 1
    assert Notification.objects.filter(type="task_scheduled", recipient=w.emp1).exists()


def test_auto_schedule_failure_notifies_manager_with_reason_and_leaves_task_assigned(api_client, w, proj):
    from apps.notifications.models import Notification
    from apps.professional_tasks.models import WorkAvailability

    WorkAvailability.objects.create(membership=w.m_emp1, timezone="UTC", weekly_windows=[
        {"weekday": d, "start": "09:00", "end": "09:15"} for d in range(7)])
    set_policy(api_client, w, None, auto_schedule_on_assign=True)
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(f"{PRO}/tasks/", {
        "project_id": proj.id, "title": "Huge", "acceptance_criteria": "ok",
        "assignee_membership_id": w.m_emp1.id, "due_at": days(2), "estimate_minutes": 600}, format="json")
    assert r.status_code == 201 and r.json()["status"] == "assigned"
    n = Notification.objects.get(type="task_unscheduled")
    assert n.recipient_id == w.lead.id and n.body  # reason code present
