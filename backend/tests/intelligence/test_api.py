import pytest

from tests.factories import (
    UserFactory,
    as_workspace,
    build_world,
    make_personal_workspace,
    make_project,
)

from .fakes import DEFAULT_REPLY  # noqa: F401

pytestmark = pytest.mark.django_db


def make_p(user, ws_type="personal", **kw):
    from apps.intelligence.models import ActionProposal
    from apps.organizations.models import OrganizationMembership
    from apps.personal.models import PersonalWorkspace

    if ws_type == "personal":
        ws = PersonalWorkspace.objects.filter(owner_user=user).first() or make_personal_workspace(user)
        d = dict(workspace_type="personal", workspace_id=ws.id, owner_user=user, policy_class="personal_draft_task",
                 payload={"tool": "personal.create_task", "params": {"title": "Pay rent", "priority": 2}})
    else:
        m = OrganizationMembership.objects.get(user=user, status="active")
        d = dict(workspace_type="professional", workspace_id=m.organization_id, owner_user=user, membership=m,
                 policy_class="professional_task",
                 payload={"tool": "professional.create_task", "params": {"title": "Follow up", "priority": 3}})
    d.update(proposal_type="create_task", approval_state="pending", confidence=0.9,
             explanation="why", evidence=[{"quote": "q"}])
    d.update(kw)
    return ActionProposal.objects.create(**d)


@pytest.fixture
def owner(api_client):
    u = UserFactory()
    make_personal_workspace(u)
    as_workspace(api_client, u, "personal")
    return u


def test_list_requires_selected_workspace(api_client):
    api_client.force_login(UserFactory())
    assert api_client.get("/api/v1/ai/proposals/").status_code == 403


def test_list_returns_own_proposals_with_evidence_and_no_internals(api_client, owner):
    p = make_p(owner)
    r = api_client.get("/api/v1/ai/proposals/")
    assert r.status_code == 200
    row = r.json()[0]
    assert row["id"] == p.id and row["confidence"] == 0.9 and row["explanation"] == "why"
    assert row["evidence"] == [{"quote": "q"}] and row["payload"]["params"]["title"] == "Pay rent"
    assert not {"owner_user", "workspace_id", "membership"} & set(row)


def test_other_users_cannot_list_approve_or_reject(api_client, owner):
    p = make_p(owner)
    api_client.logout()
    other = UserFactory()
    make_personal_workspace(other)
    as_workspace(api_client, other, "personal")
    assert api_client.get("/api/v1/ai/proposals/").json() == []
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {}, format="json").status_code == 404
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/reject/", {}, format="json").status_code == 404
    p.refresh_from_db()
    assert p.approval_state == "pending"


def test_workspace_types_do_not_leak_into_each_other(api_client):
    w = build_world()
    make_personal_workspace(w.lead)
    make_p(w.lead, "personal")
    make_p(w.lead, "professional")
    as_workspace(api_client, w.lead, "personal")
    assert [x["payload"]["tool"] for x in api_client.get("/api/v1/ai/proposals/").json()] == ["personal.create_task"]
    as_workspace(api_client, w.lead, "professional")
    assert [x["payload"]["tool"] for x in api_client.get("/api/v1/ai/proposals/").json()] == ["professional.create_task"]


def test_managers_and_admins_cannot_see_an_employees_proposals(api_client):
    w = build_world()
    make_p(w.emp1, "professional")
    for u in (w.lead, w.dm_a, w.exec_, w.admin):
        as_workspace(api_client, u, "professional")
        assert api_client.get("/api/v1/ai/proposals/").json() == []
        api_client.logout()


def test_approve_creates_task_and_records_audit(api_client, owner):
    from apps.audit.models import AuditEvent
    from apps.personal.models import PersonalTask

    p = make_p(owner)
    r = api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {}, format="json")
    assert r.status_code == 200, r.content
    p.refresh_from_db()
    assert p.approval_state == "executed" and p.decided_by_id == owner.id and p.decided_at
    t = PersonalTask.objects.get()
    assert t.title == "Pay rent" and r.json()["created_object_id"] == t.id
    ev = AuditEvent.objects.filter(action="ai.proposal.approved").get()
    assert ev.actor_id == owner.id and "Pay rent" not in str(ev.metadata)


def test_approve_twice_conflicts_and_creates_one_task(api_client, owner):
    from apps.personal.models import PersonalTask

    p = make_p(owner)
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {}, format="json").status_code == 200
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {}, format="json").status_code == 409
    assert PersonalTask.objects.count() == 1


def test_approve_ignores_client_supplied_workspace_or_owner(api_client, owner):
    from apps.personal.models import PersonalTask

    victim = UserFactory()
    vws = make_personal_workspace(victim)
    p = make_p(owner)
    api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/",
                    {"workspace_id": vws.id, "owner_id": victim.id, "params": {"title": "hijack"}}, format="json")
    assert not PersonalTask.objects.filter(workspace=vws).exists()
    assert PersonalTask.objects.get().title == "Pay rent"


def test_reject_records_reason_and_blocks_later_approval(api_client, owner):
    from apps.personal.models import PersonalTask

    p = make_p(owner)
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/reject/", {"reason": "not mine"}, format="json").status_code == 200
    p.refresh_from_db()
    assert p.approval_state == "rejected" and p.decision_reason == "not mine"
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {}, format="json").status_code == 409
    assert not PersonalTask.objects.exists()


def test_professional_approval_needs_manage_tasks_and_a_scoped_project(api_client):
    from apps.professional_tasks.models import Task

    w = build_world()
    proj = make_project(w, leads=[w.m_lead])
    p = make_p(w.lead, "professional")
    as_workspace(api_client, w.lead, "professional")
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {}, format="json").status_code == 400  # no project
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {"project_id": 99999}, format="json").status_code in (400, 404)
    assert api_client.post(f"/api/v1/ai/proposals/{p.id}/approve/", {"project_id": proj.id}, format="json").status_code == 200
    assert Task.objects.get().project_id == proj.id
    api_client.logout()
    q = make_p(w.emp1, "professional")
    as_workspace(api_client, w.emp1, "professional")
    assert api_client.post(f"/api/v1/ai/proposals/{q.id}/approve/", {"project_id": proj.id}, format="json").status_code == 403
    q.refresh_from_db()
    assert q.approval_state == "pending"


# ---------- settings (auto-create rule) ----------
def test_auto_create_rule_is_personal_owner_only_and_default_off(api_client, owner):
    assert api_client.get("/api/v1/ai/settings/").json() == {"auto_create_tasks": False}
    assert api_client.put("/api/v1/ai/settings/", {"auto_create_tasks": True}, format="json").status_code == 200
    assert api_client.get("/api/v1/ai/settings/").json() == {"auto_create_tasks": True}


def test_professional_has_no_auto_create_rule(api_client):
    w = build_world()
    as_workspace(api_client, w.lead, "professional")
    assert api_client.put("/api/v1/ai/settings/", {"auto_create_tasks": True}, format="json").status_code == 403


# ---------- briefing ----------
def test_briefing_uses_only_current_workspace_data(api_client, ai):
    from django.utils import timezone

    from apps.personal.models import PersonalTask, PersonalWorkspace

    from .fakes import FakeProvider

    w = build_world()
    ws = make_personal_workspace(w.lead)
    today = timezone.now().date()
    PersonalTask.objects.create(workspace=ws, title="HOME-ONLY-TASK", planned_date=today, current_date=today)
    other = UserFactory()
    ows = make_personal_workspace(other)
    PersonalTask.objects.create(workspace=ows, title="OTHER-USER-TASK", planned_date=today, current_date=today)
    FakeProvider.reply = lambda prompt: {"summary": "Your day: 1 task."}
    as_workspace(api_client, w.lead, "professional")
    r = api_client.get("/api/v1/ai/briefing/")
    assert r.status_code == 200
    joined = " ".join(FakeProvider.prompts) + str(r.json())
    assert "HOME-ONLY-TASK" not in joined and "OTHER-USER-TASK" not in joined
    as_workspace(api_client, w.lead, "personal")
    FakeProvider.prompts.clear()
    r = api_client.get("/api/v1/ai/briefing/")
    joined = " ".join(FakeProvider.prompts)
    assert "HOME-ONLY-TASK" in joined and "OTHER-USER-TASK" not in joined and PersonalWorkspace
    assert r.json()["facts"] and r.json()["summary"]


def test_briefing_falls_back_to_deterministic_text_when_ai_off(api_client, owner, settings):
    settings.AI_ENABLED = False
    r = api_client.get("/api/v1/ai/briefing/")
    assert r.status_code == 200 and r.json()["summary"] and r.json()["generated_by"] == "rules"
