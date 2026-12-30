"""Fixed tool allowlist. The model never names or calls these: the application maps a validated
proposal to a tool, re-checks identity/workspace/permission/state, and executes."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from apps.audit.services import record

from .models import ActionProposal, ToolExecution


class ToolError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class _TaskParams(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2000)
    due_at: datetime | None = None
    estimate_minutes: int | None = Field(default=None, ge=1, le=100000)
    priority: int = Field(default=3, ge=1, le=5)


def _provenance(p: ActionProposal) -> str:
    src = p.source_item
    where = f" Source: email “{src.title}” from {src.sender}." if src else ""
    return f"AI-proposed task (proposal #{p.id}).{where} Why: {p.explanation}"


def _personal_create_task(ctx, p: ActionProposal, params: _TaskParams, actor, **_):
    from apps.personal.models import PersonalTask, PersonalWorkspace
    from apps.personal.services import log, today_in

    ws = PersonalWorkspace.objects.get(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id)
    day = params.due_at.date() if params.due_at else today_in(ws)
    t = PersonalTask.objects.create(
        workspace=ws, title=params.title, notes=f"{params.description}\n\n{_provenance(p)}".strip(),
        due_at=params.due_at, estimate_minutes=params.estimate_minutes, priority=params.priority,
        planned_date=day, current_date=day)
    log(ws, actor.id, "task", t.id, "ai_created", {"proposal_id": p.id})
    return "personal_task", t.id


def _professional_create_task(ctx, p: ActionProposal, params: _TaskParams, actor, project_id=None, **_):
    from apps.access_control.scope import scope_for
    from apps.professional_tasks.models import Task, TaskStatusHistory

    if not project_id:
        raise ToolError("project_required", "Choose a project for this task.")
    project = scope_for(ctx).visible_projects().filter(pk=project_id).first()
    if project is None:
        raise ToolError("project_not_found", "Unknown project.")
    t = Task.objects.create(
        organization_id=ctx.organization_id, project=project, title=params.title,
        description=f"{params.description}\n\n{_provenance(p)}".strip(), created_by_id=ctx.membership_id,
        priority=params.priority, estimate_minutes=params.estimate_minutes,
        original_due_at=params.due_at, due_at=params.due_at, status="backlog")  # unassigned: assignment stays manual
    TaskStatusHistory.objects.create(task=t, from_status="", to_status="backlog",
                                     actor_membership_id=ctx.membership_id, reason="created from AI proposal")
    return "professional_task", t.id


@dataclass(frozen=True)
class ToolSpec:
    name: str
    workspace_type: str
    params_model: type[BaseModel]
    permission: str | None
    handler: Callable


REGISTRY = {
    "personal.create_task": ToolSpec("personal.create_task", "personal", _TaskParams, None, _personal_create_task),
    "professional.create_task": ToolSpec("professional.create_task", "professional", _TaskParams,
                                         "professional.manage_tasks", _professional_create_task),
}


def execute_proposal(ctx, proposal: ActionProposal, actor, project_id=None, by_policy=False) -> ToolExecution:
    payload = proposal.payload if isinstance(proposal.payload, dict) else {}
    spec = REGISTRY.get(payload.get("tool"))
    if spec is None:
        raise ToolError("unknown_tool")
    if spec.name not in ctx.allowed_tools or spec.workspace_type != ctx.workspace_type.value:
        raise ToolError("tool_not_allowed")
    if spec.permission and spec.permission not in ctx.permission_keys:
        raise ToolError("tool_not_allowed")
    owner_ok = (proposal.owner_user_id == ctx.owner_user_id if spec.workspace_type == "personal"
                else proposal.membership_id == ctx.membership_id)
    if proposal.workspace_type != spec.workspace_type or proposal.workspace_id != ctx.workspace_id or not owner_ok:
        raise ToolError("workspace_mismatch")
    try:
        params = spec.params_model.model_validate(payload.get("params") or {})
    except ValidationError as e:
        raise ToolError("invalid_params") from e

    with transaction.atomic():
        locked = ActionProposal.objects.select_for_update().select_related("source_item").get(pk=proposal.pk)
        if locked.approval_state != "pending":
            raise ToolError("not_pending")
        obj_type, obj_id = spec.handler(ctx, locked, params, actor, project_id=project_id)
        locked.approval_state, locked.decided_by_policy = "executed", by_policy
        locked.decided_by, locked.decided_at = actor, timezone.now()
        locked.created_object_type, locked.created_object_id = obj_type, obj_id
        locked.save()
        ex = ToolExecution.objects.create(proposal=locked, tool_name=spec.name, actor_user=actor, result_status="ok")
        record(actor=actor, action="ai.tool.executed", ctx=ctx, object_ref=f"proposal:{locked.id}",
               metadata={"tool": spec.name, "by_policy": by_policy, "created": f"{obj_type}:{obj_id}"})
    proposal.refresh_from_db()
    return ex
