import pytest
from pydantic import ValidationError

from tests.factories import UserFactory, build_world, make_personal_workspace, make_project

pytestmark = pytest.mark.django_db


def good(**kw):
    d = {"classification": "action_request", "requires_action": True, "confidence": 0.9, "risk_flags": [],
         "tasks": [{"title": "T", "evidence": "x", "priority": 3}]}
    d.update(kw)
    return d


def test_schema_accepts_valid_and_rejects_bad_values():
    from apps.intelligence.schemas import ExtractionOutput

    ExtractionOutput.model_validate(good())
    for bad in (good(classification="drop_tables"), good(confidence=1.5), good(confidence=-0.1),
                good(tasks=[{"title": "", "evidence": "x"}]), good(tasks=[{"title": "T", "evidence": "x", "priority": 9}]),
                good(extra_field="boom"), good(tasks=[{"title": "T", "evidence": "x", "tool": "delete_all"}])):
        with pytest.raises(ValidationError):
            ExtractionOutput.model_validate(bad)


def test_schema_caps_task_count_and_lengths():
    from apps.intelligence.schemas import ExtractionOutput

    with pytest.raises(ValidationError):
        ExtractionOutput.model_validate(good(tasks=[{"title": "T", "evidence": "x"}] * 11))
    with pytest.raises(ValidationError):
        ExtractionOutput.model_validate(good(tasks=[{"title": "T" * 400, "evidence": "x"}]))


def test_registry_is_a_fixed_allowlist_with_no_generic_tools():
    from apps.intelligence.tools import REGISTRY

    assert set(REGISTRY) == {"personal.create_task", "professional.create_task"}
    for name in REGISTRY:
        assert not any(w in name for w in ("sql", "shell", "exec", "orm", "delete", "raw"))


def test_allowed_tools_derive_from_workspace_and_permission():
    from apps.intelligence.context import ai_context_for_membership, ai_context_for_personal

    w = build_world()
    ws = make_personal_workspace(w.emp1)
    assert ai_context_for_personal(w.emp1, ws).allowed_tools == ("personal.create_task",)
    assert ai_context_for_membership(w.m_emp1).allowed_tools == ()  # employee: no manage_tasks
    assert ai_context_for_membership(w.m_lead).allowed_tools == ("professional.create_task",)


def test_ai_context_is_not_buildable_from_client_ids():
    import inspect

    from apps.intelligence import context

    for fn in (context.ai_context_for_personal, context.ai_context_for_membership):
        names = set(inspect.signature(fn).parameters)
        assert not names & {"workspace_id", "owner_id", "organization_id", "owner_user_id"}


def _proposal(ctx_kind="personal", **over):
    from apps.intelligence.models import ActionProposal

    u = UserFactory()
    ws = make_personal_workspace(u)
    d = dict(workspace_type="personal", workspace_id=ws.id, owner_user=u,
             proposal_type="create_task", policy_class="personal_draft_task", approval_state="pending",
             payload={"tool": "personal.create_task", "params": {"title": "Pay rent", "priority": 2}},
             confidence=0.9, explanation="because", evidence=[{"quote": "pay rent"}])
    d.update(over)
    return u, ws, ActionProposal.objects.create(**d)


def test_execute_personal_tool_creates_task_with_provenance():
    from apps.intelligence.context import ai_context_for_personal
    from apps.intelligence.tools import execute_proposal
    from apps.personal.models import PersonalTask

    u, ws, p = _proposal()
    ex = execute_proposal(ai_context_for_personal(u, ws), p, actor=u)
    p.refresh_from_db()
    t = PersonalTask.objects.get(workspace=ws)
    assert t.title == "Pay rent" and "AI-proposed" in t.notes and "because" in t.notes
    assert p.approval_state == "executed" and p.created_object_id == t.id and p.created_object_type == "personal_task"
    assert ex.tool_name == "personal.create_task" and ex.result_status == "ok"


def test_execution_is_single_shot():
    from apps.intelligence.context import ai_context_for_personal
    from apps.intelligence.tools import ToolError, execute_proposal
    from apps.personal.models import PersonalTask

    u, ws, p = _proposal()
    ctx = ai_context_for_personal(u, ws)
    execute_proposal(ctx, p, actor=u)
    with pytest.raises(ToolError):
        execute_proposal(ctx, p, actor=u)
    assert PersonalTask.objects.filter(workspace=ws).count() == 1


@pytest.mark.parametrize("payload", [
    {"tool": "personal.delete_everything", "params": {}},
    {"tool": "raw_sql", "params": {"q": "DROP TABLE x"}},
    {"tool": "personal.create_task", "params": {"title": ""}},
    {"tool": "personal.create_task", "params": {"title": "ok", "workspace_id": 5}},
    {"tool": "personal.create_task", "params": {"title": "ok", "priority": 99}},
    {},
])
def test_forged_or_invalid_payload_never_executes(payload):
    from apps.intelligence.context import ai_context_for_personal
    from apps.intelligence.models import ToolExecution
    from apps.intelligence.tools import ToolError, execute_proposal
    from apps.personal.models import PersonalTask

    u, ws, p = _proposal(payload=payload)
    with pytest.raises(ToolError):
        execute_proposal(ai_context_for_personal(u, ws), p, actor=u)
    assert PersonalTask.objects.count() == 0
    assert ToolExecution.objects.filter(proposal=p, result_status="ok").count() == 0


def test_proposal_from_another_workspace_is_refused():
    from apps.intelligence.context import ai_context_for_personal
    from apps.intelligence.tools import ToolError, execute_proposal

    u, ws, p = _proposal()
    other = UserFactory()
    ows = make_personal_workspace(other)
    with pytest.raises(ToolError):
        execute_proposal(ai_context_for_personal(other, ows), p, actor=other)


def test_professional_tool_needs_permission_and_project_in_scope():
    from apps.intelligence.context import ai_context_for_membership
    from apps.intelligence.models import ActionProposal
    from apps.intelligence.tools import ToolError, execute_proposal
    from apps.professional_tasks.models import Task

    w = build_world()
    proj = make_project(w, leads=[w.m_lead])
    mk = lambda m: ActionProposal.objects.create(  # noqa: E731
        workspace_type="professional", workspace_id=w.org.id, membership=m, owner_user=m.user,
        proposal_type="create_task", policy_class="professional_task", approval_state="pending",
        payload={"tool": "professional.create_task", "params": {"title": "Follow up", "priority": 3}},
        confidence=0.9, explanation="e", evidence=[])
    with pytest.raises(ToolError):  # employee lacks professional.manage_tasks
        execute_proposal(ai_context_for_membership(w.m_emp1), mk(w.m_emp1), actor=w.emp1,
                         project_id=proj.id)
    p = mk(w.m_lead)
    with pytest.raises(ToolError):  # project required, chosen by the human at approval
        execute_proposal(ai_context_for_membership(w.m_lead), p, actor=w.lead)
    execute_proposal(ai_context_for_membership(w.m_lead), p, actor=w.lead, project_id=proj.id)
    t = Task.objects.get(title="Follow up")
    assert t.organization_id == w.org.id and t.assignee_id is None and t.status == "backlog"
    assert t.created_by_id == w.m_lead.id and "AI-proposed" in t.description
