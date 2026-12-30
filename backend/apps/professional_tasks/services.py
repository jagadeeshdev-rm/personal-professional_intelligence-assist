from datetime import time as dtime

from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.scheduling.engine import Constraints, Interval, SlotRequest, WorkWindow, find_slot

from .models import (
    DueDateHistory,
    ManagerReview,
    ProfessionalScheduleBlock,
    Status,
    Task,
    TaskDependency,
    TaskStatusHistory,
    TaskSubmission,
    WorkAvailability,
)


class TaskError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


S = Status
TRANSITIONS = {
    S.ASSIGNED: {S.SCHEDULED, S.IN_PROGRESS, S.BLOCKED, S.POSTPONED},
    S.SCHEDULED: {S.IN_PROGRESS, S.ASSIGNED, S.BLOCKED, S.POSTPONED},
    S.IN_PROGRESS: {S.BLOCKED, S.POSTPONED},  # submit/review/self-completion handled explicitly
    S.CHANGES_REQUESTED: {S.IN_PROGRESS, S.BLOCKED},
    S.BLOCKED: {S.IN_PROGRESS, S.SCHEDULED, S.ASSIGNED, S.POSTPONED},
    S.POSTPONED: {S.ASSIGNED, S.SCHEDULED, S.IN_PROGRESS},
}
TRANSITIONS = {k.value: {v.value for v in vs} for k, vs in TRANSITIONS.items()}


def unfinished_prerequisites(task: Task):
    return Task.objects.filter(dependents__task=task).exclude(status=S.COMPLETED)


def _hist(task, frm, to, actor, reason=""):
    TaskStatusHistory.objects.create(
        task=task, from_status=frm, to_status=to, actor_membership=actor, reason=reason
    )


@transaction.atomic
def transition(*, task: Task, actor, scope, to: str, reason="", new_due_at=None, revised=None):
    is_assignee = task.assignee_id == actor.id
    can_manage = "professional.manage_tasks" in scope.perms
    if not (is_assignee or can_manage):
        raise TaskError(403, "forbidden", "Not allowed to change this task.")
    frm = task.status
    if to == S.COMPLETED:
        if frm == S.IN_PROGRESS:
            if not (task.project.allow_self_completion and is_assignee):
                raise TaskError(403, "review_required", "Work must be submitted for review.")
        else:
            raise TaskError(409, "illegal_transition", f"Cannot go from {frm} to {to}.")
    elif to not in TRANSITIONS.get(frm, set()):
        raise TaskError(409, "illegal_transition", f"Cannot go from {frm} to {to}.")
    if to == S.IN_PROGRESS and unfinished_prerequisites(task).exists():
        raise TaskError(409, "blocked_by_dependency", "Prerequisite tasks are not completed.")
    if to == S.BLOCKED and not reason.strip():
        raise TaskError(400, "reason_required", "A reason is required to block a task.")
    if to == S.POSTPONED:
        if not reason.strip() or new_due_at is None or not revised or revised <= 0:
            raise TaskError(
                400,
                "postponement_incomplete",
                "Reason, new due date and revised estimate are required.",
            )
        DueDateHistory.objects.create(
            task=task,
            from_due_at=task.due_at,
            to_due_at=new_due_at,
            reason=reason,
            revised_estimate_minutes=revised,
            requested_by=actor,
            approved_by=actor if not is_assignee else None,
        )
        task.due_at = new_due_at
        task.estimate_minutes = revised
    task.status = to
    task.blocked_reason = reason if to == S.BLOCKED else ""
    task.save()
    _hist(task, frm, to, actor, reason)
    return task


@transaction.atomic
def submit(*, task: Task, actor, notes="", evidence_type="", evidence_reference=""):
    if task.assignee_id != actor.id:
        raise TaskError(403, "forbidden", "Only the assignee can submit work.")
    if task.status != S.IN_PROGRESS:
        raise TaskError(409, "illegal_transition", "Task must be in progress to submit.")
    if not (notes.strip() or evidence_reference.strip()):
        raise TaskError(400, "evidence_required", "Provide completion notes or evidence.")
    if task.project.require_evidence and not evidence_reference.strip():
        raise TaskError(400, "evidence_required", "This project requires evidence.")
    sub = TaskSubmission.objects.create(
        task=task,
        submitted_by=actor,
        notes=notes,
        evidence_type=evidence_type,
        evidence_reference=evidence_reference,
    )
    task.status = S.SUBMITTED
    task.save()
    _hist(task, S.IN_PROGRESS, S.SUBMITTED, actor, "submitted")
    return sub


@transaction.atomic
def review(*, task: Task, reviewer, ctx, decision: str, comments: str):
    if task.assignee_id == reviewer.id:
        raise TaskError(403, "forbidden", "You cannot review your own work.")
    if task.status != S.SUBMITTED:
        raise TaskError(409, "illegal_transition", "Task is not awaiting review.")
    if decision == "changes_requested" and not comments.strip():
        raise TaskError(400, "comments_required", "Describe the changes requested.")
    rv = ManagerReview.objects.create(
        task=task, reviewer=reviewer, decision=decision, comments=comments
    )
    new = S.COMPLETED if decision == "approved" else S.CHANGES_REQUESTED
    task.status = new
    task.save()
    _hist(task, S.SUBMITTED, new, reviewer, comments)
    record(
        actor=reviewer.user,
        action="task.review.created",
        ctx=ctx,
        object_ref=f"task:{task.id}",
        metadata={"decision": decision},
    )
    return rv


def add_dependency(*, task: Task, depends_on: Task):
    from .models import TaskDependency

    if task.id == depends_on.id:
        raise TaskError(400, "invalid_dependency", "A task cannot depend on itself.")
    # cycle: does depends_on (transitively) depend on task?
    seen, stack = set(), [depends_on.id]
    while stack:
        cur = stack.pop()
        if cur == task.id:
            raise TaskError(400, "dependency_cycle", "That would create a dependency cycle.")
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(
            TaskDependency.objects.filter(task_id=cur).values_list("depends_on_id", flat=True)
        )
    dep, _ = TaskDependency.objects.get_or_create(task=task, depends_on=depends_on)
    return dep


# ---------- scheduling (professional) ----------
def _windows(av: WorkAvailability | None):
    raw = av.weekly_windows if av and av.weekly_windows else None
    if not raw:
        return [WorkWindow(d, dtime(9), dtime(17)) for d in range(5)]
    out = []
    for w in raw:
        h1, m1 = map(int, w["start"].split(":"))
        h2, m2 = map(int, w["end"].split(":"))
        out.append(WorkWindow(int(w["weekday"]), dtime(h1, m1), dtime(h2, m2)))
    return out


def plan(task: Task, earliest=None):
    """Deterministic slot for the task's assignee. Returns (SlotResult, error|None)."""
    now = timezone.now()
    m = task.assignee
    av = WorkAvailability.objects.filter(membership=m).first()
    tz = av.timezone if av else m.organization.timezone
    ready = None
    for pre in unfinished_prerequisites(task):
        end = (
            ProfessionalScheduleBlock.objects.filter(task=pre)
            .order_by("-end_at")
            .values_list("end_at", flat=True)
            .first()
        )
        if end is None:
            raise TaskError(
                409, "dependency_unscheduled", f"Prerequisite '{pre.title}' is not scheduled."
            )
        ready = max(ready, end) if ready else end
    blocks = ProfessionalScheduleBlock.objects.filter(membership=m, end_at__gt=now).exclude(
        task=task
    )
    cons = Constraints(
        tz=tz,
        windows=_windows(av),
        planned=[Interval(b.start_at, b.end_at) for b in blocks],
        daily_limit_minutes=av.daily_limit_minutes if av else None,
    )
    req = SlotRequest(
        duration_minutes=task.estimate_minutes or 60,
        earliest=earliest or now,
        deadline=task.due_at,
        priority=task.priority,
        depends_ready_at=ready,
    )
    return find_slot(req, cons)


@transaction.atomic
def schedule(*, task: Task, actor, earliest=None):
    if task.assignee_id is None:
        raise TaskError(409, "unassigned", "Assign the task before scheduling.")
    r = plan(task, earliest)
    if not r.slot:
        raise TaskError(409, r.code, r.reason)
    ProfessionalScheduleBlock.objects.filter(task=task).delete()
    block = ProfessionalScheduleBlock.objects.create(
        organization_id=task.organization_id,
        membership=task.assignee,
        task=task,
        title=task.title,
        start_at=r.slot.start,
        end_at=r.slot.end,
    )
    if task.status == S.ASSIGNED:
        task.status = S.SCHEDULED
        task.save()
        _hist(task, S.ASSIGNED, S.SCHEDULED, actor, "scheduled")
    return block, r


# ---------------- deadline-change approvals (Phase 5) ----------------
def _policy(org_id):
    from .models import OrgSchedulingPolicy

    return OrgSchedulingPolicy.objects.filter(organization_id=org_id).first()


def _notify(org_id, user, **kw):
    from apps.notifications.services import notify

    return notify(workspace_type="professional", workspace_id=org_id, recipient=user, **kw)


def approvers_for(task: Task, exclude_membership_id=None):
    """Active members holding professional.approve whose own scope covers the task."""
    from apps.access_control.scope import scope_for
    from apps.organizations.models import OrganizationMembership
    from apps.workspaces.context import WorkspaceContext

    ms = OrganizationMembership.objects.select_related("user", "role").filter(
        organization_id=task.organization_id, status="active", role__permissions__key="professional.approve"
    ).distinct()
    for m in ms:
        if m.id == exclude_membership_id:
            continue
        if scope_for(WorkspaceContext.for_professional(m.user, m)).visible_tasks().filter(pk=task.pk).exists():
            yield m


def deadline_gate(*, task: Task, actor, scope, ctx, reason, new_due_at, revised):
    """Returns a DeadlineChangeRequest if this postponement needs approval, else None (apply directly)."""
    from datetime import timedelta

    from .models import DeadlineChangeRequest

    pol = _policy(task.organization_id)
    if pol is None or pol.deadline_approval_threshold_hours is None:
        return None
    if "professional.manage_tasks" in scope.perms or task.assignee_id != actor.id:
        return None  # managers act as the approver themselves
    if new_due_at is None or task.due_at is None:
        return None
    if new_due_at - task.due_at <= timedelta(hours=pol.deadline_approval_threshold_hours):
        return None
    if task.status not in TRANSITIONS or S.POSTPONED not in TRANSITIONS[task.status]:
        raise TaskError(409, "illegal_transition", f"Cannot go from {task.status} to postponed.")
    if not reason.strip() or not revised or revised <= 0:
        raise TaskError(400, "postponement_incomplete", "Reason, new due date and revised estimate are required.")
    if task.deadline_requests.filter(state="pending").exists():
        raise TaskError(409, "request_pending", "A deadline change request is already awaiting approval.")
    with transaction.atomic():
        req = DeadlineChangeRequest.objects.create(
            task=task, requested_by=actor, from_due_at=task.due_at, to_due_at=new_due_at, reason=reason,
            revised_estimate_minutes=revised)
        record(actor=actor.user, action="task.deadline.requested", ctx=ctx, object_ref=f"task:{task.id}",
               metadata={"request_id": req.id})
        for m in approvers_for(task, exclude_membership_id=actor.id):
            _notify(task.organization_id, m.user, type="deadline_approval_requested",
                    title=f"Deadline change needs approval: {task.title}",
                    body=f"{actor.user.full_name or 'A team member'} asks to move the due date. Reason: {reason}",
                    object_ref=f"deadline_request:{req.id}")
    return req


@transaction.atomic
def decide_deadline_request(*, req, approver, ctx, decision: str, comment: str):
    from django.utils import timezone

    task = req.task
    if decision not in ("approve", "reject", "request_revision"):
        raise TaskError(400, "invalid_decision", "Unknown decision.")
    if req.requested_by_id == approver.id:
        raise TaskError(403, "forbidden", "You cannot decide your own request.")
    if req.state != "pending":
        raise TaskError(409, "already_decided", "This request was already decided.")
    if decision != "approve" and not comment.strip():
        raise TaskError(400, "comment_required", "Explain the decision.")
    if decision == "approve":
        if S.POSTPONED not in TRANSITIONS.get(task.status, set()):
            raise TaskError(409, "illegal_transition", f"Task is now {task.status}; it can no longer be postponed.")
        DueDateHistory.objects.create(
            task=task, from_due_at=task.due_at, to_due_at=req.to_due_at, reason=req.reason,
            revised_estimate_minutes=req.revised_estimate_minutes, requested_by=req.requested_by,
            approved_by=approver)
        frm, task.due_at, task.estimate_minutes, task.status = task.status, req.to_due_at, req.revised_estimate_minutes, S.POSTPONED
        task.save()
        _hist(task, frm, S.POSTPONED, approver, req.reason)
    req.state = {"approve": "approved", "reject": "rejected", "request_revision": "revision_requested"}[decision]
    req.decided_by, req.decided_at, req.decision_comment = approver, timezone.now(), comment
    req.save()
    record(actor=approver.user, action="task.deadline.decided", ctx=ctx, object_ref=f"task:{task.id}",
           metadata={"request_id": req.id, "decision": decision})
    _notify(task.organization_id, req.requested_by.user, type="deadline_decision",
            title=f"Deadline request {req.state.replace('_', ' ')}: {task.title}", body=comment,
            object_ref=f"deadline_request:{req.id}")
    if decision == "approve":  # tell owners of work that depends on this task
        seen = {req.requested_by_id, approver.id}
        for dep in TaskDependency.objects.filter(depends_on=task).select_related("task__assignee__user"):
            a = dep.task.assignee
            if a and a.id not in seen and a.status == "active":
                seen.add(a.id)
                _notify(task.organization_id, a.user, type="dependency_deadline_changed",
                        title=f"A task you depend on moved: {task.title}",
                        body=f"New due date: {req.to_due_at:%Y-%m-%d %H:%M} UTC",
                        object_ref=f"task:{task.id}", dedupe_key=f"dep:{req.id}:{a.id}")
    return req


def on_assigned(*, task: Task, actor, auto_schedule_ok=True):
    """Notify the assignee; optionally auto-plan (opt-in per org). Never raises into the caller."""
    if task.assignee_id is None:
        return
    org = task.organization_id
    pol = _policy(org)
    if task.assignee_id != actor.id:
        _notify(org, task.assignee.user, type="task_assigned", title=f"New task: {task.title}",
                object_ref=f"task:{task.id}", dedupe_key=f"assigned:{task.id}:{task.assignee_id}")
    if not (auto_schedule_ok and pol and pol.auto_schedule_on_assign and task.status == S.ASSIGNED):
        return
    try:
        block, _ = schedule(task=task, actor=actor)
    except TaskError as e:
        _notify(org, actor.user, type="task_unscheduled", title=f"Could not auto-schedule: {task.title}",
                body=e.code, object_ref=f"task:{task.id}", dedupe_key=f"unsched:{task.id}")
        return
    if task.assignee_id != actor.id:
        _notify(org, task.assignee.user, type="task_scheduled", title=f"Scheduled: {task.title}",
                body=f"{block.start_at:%Y-%m-%d %H:%M} UTC", object_ref=f"task:{task.id}",
                dedupe_key=f"sched:{task.id}:{block.id}")
