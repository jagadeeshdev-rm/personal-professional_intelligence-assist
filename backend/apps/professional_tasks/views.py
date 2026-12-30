from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasOrgPermission
from apps.access_control.scope import scope_for
from apps.audit.services import record
from apps.organizations.models import OrganizationMembership
from apps.projects.models import Milestone

from . import services
from .models import (
    DeadlineChangeRequest,
    OrgSchedulingPolicy,
    ProfessionalScheduleBlock,
    Task,
    TaskStatusHistory,
    WorkAvailability,
)
from .serializers import (
    AssignSerializer,
    AvailabilitySerializer,
    DependencySerializer,
    ReviewSerializer,
    SlotSerializer,
    SubmitSerializer,
    TaskCreateSerializer,
    TaskUpdateSerializer,
    TransitionSerializer,
    person,
    task_detail,
    task_summary,
)
from .services import TaskError

OWN = HasOrgPermission("professional.view_own")
MANAGE = HasOrgPermission("professional.manage_tasks")
REVIEW = HasOrgPermission("professional.review")
REPORTS = HasOrgPermission("professional.view_reports")


def _err(e: TaskError):
    return Response({"detail": e.detail, "code": e.code, "reason": e.detail}, status=e.status)


class TaskBase(APIView):
    """Resolve actor + scope from the server-side context; tasks only via scoped queryset."""

    def setup_actor(self, request):
        ctx = request.workspace_ctx
        self.ctx = ctx
        self.scope = scope_for(ctx)
        self.actor = OrganizationMembership.objects.select_related("user", "role").get(
            id=ctx.membership_id, organization_id=ctx.organization_id, user_id=request.user.id
        )

    def get_task(self, pk, for_update=False):
        qs = self.scope.visible_tasks().select_related("project", "assignee__user", "organization")
        task = qs.filter(pk=pk).first()
        if task is None:
            raise Http404
        return task

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.setup_actor(request)


class TaskListCreateView(TaskBase):
    def get_permissions(self):
        return [(MANAGE if self.request.method == "POST" else OWN)()]

    def get(self, request):
        qs = self.scope.visible_tasks().select_related("project", "assignee__user")
        if request.query_params.get("mine"):
            qs = qs.filter(assignee_id=self.actor.id)
        return Response([task_summary(t) for t in qs.order_by("due_at", "id")])

    @transaction.atomic
    def post(self, request):
        s = TaskCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        project = self.scope.visible_projects().filter(pk=d["project_id"]).first()
        if project is None:
            raise Http404
        assignee_id = d.get("assignee_membership_id")
        if assignee_id:
            ok = OrganizationMembership.objects.filter(
                id=assignee_id, organization_id=self.ctx.organization_id, status="active"
            ).exists()
            if not ok or not self._is_member(project, assignee_id):
                return Response(
                    {"detail": "Assignee must be an active member of the project."}, status=400
                )
            if not self.scope.can_assign(project, assignee_id):
                return Response({"detail": "You cannot assign work to this person."}, status=403)
        milestone = None
        if d.get("milestone_id"):
            milestone = Milestone.objects.filter(id=d["milestone_id"], project=project).first()
            if milestone is None:
                return Response({"detail": "Unknown milestone."}, status=400)
        status = (
            "assigned" if assignee_id and d.get("acceptance_criteria", "").strip() else "backlog"
        )
        task = Task.objects.create(
            organization_id=self.ctx.organization_id,
            project=project,
            milestone=milestone,
            title=d["title"],
            description=d.get("description", ""),
            acceptance_criteria=d.get("acceptance_criteria", ""),
            assignee_id=assignee_id,
            created_by=self.actor,
            priority=d["priority"],
            estimate_minutes=d.get("estimate_minutes"),
            original_due_at=d.get("due_at"),
            due_at=d.get("due_at"),
            status=status,
        )
        TaskStatusHistory.objects.create(
            task=task,
            from_status="",
            to_status=status,
            actor_membership=self.actor,
            reason="created",
        )
        task.assignee = OrganizationMembership.objects.filter(pk=assignee_id).select_related("user").first()
        services.on_assigned(task=task, actor=self.actor)
        task = self.get_task(task.pk)
        return Response(task_detail(task, self.scope), status=201)

    @staticmethod
    def _is_member(project, membership_id):
        from apps.projects.models import ProjectMember

        return ProjectMember.objects.filter(project=project, membership_id=membership_id).exists()


class TaskDetailView(TaskBase):
    def get_permissions(self):
        return [(MANAGE if self.request.method == "PATCH" else OWN)()]

    def get(self, request, pk):
        task = self.get_task(pk)
        if task.assignee_id != self.actor.id:
            record(
                actor=request.user,
                action="task.view.other",
                ctx=self.ctx,
                object_ref=f"task:{task.id}",
            )
        return Response(task_detail(task, self.scope))

    def patch(self, request, pk):
        task = self.get_task(pk)
        s = TaskUpdateSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        for k, v in s.validated_data.items():
            setattr(task, k, v)
        task.save()
        return Response(task_detail(task, self.scope))


class AssignView(TaskBase):
    def get_permissions(self):
        return [MANAGE()]

    def post(self, request, pk):
        task = self.get_task(pk)
        s = AssignSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if task.assignee_id and task.status != "backlog":
            return Response(
                {
                    "detail": "Reassignment requires approval.",
                    "code": "reassignment_requires_approval",
                },
                status=409,
            )
        mid = s.validated_data["assignee_membership_id"]
        if not self.scope.can_assign(task.project, mid):
            return Response({"detail": "You cannot assign work to this person."}, status=403)
        task.assignee_id = mid
        if task.acceptance_criteria.strip() and task.status == "backlog":
            task.status = "assigned"
            TaskStatusHistory.objects.create(
                task=task,
                from_status="backlog",
                to_status="assigned",
                actor_membership=self.actor,
                reason="assigned",
            )
        task.save()
        services.on_assigned(task=task, actor=self.actor)
        return Response(task_detail(self.get_task(pk), self.scope))


class TransitionView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def post(self, request, pk):
        task = self.get_task(pk)
        s = TransitionSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        try:
            if d["to"] == "postponed":
                req = services.deadline_gate(
                    task=task, actor=self.actor, scope=self.scope, ctx=self.ctx, reason=d["reason"],
                    new_due_at=d["new_due_at"], revised=d["revised_estimate_minutes"])
                if req is not None:
                    return Response({"approval_required": True, "request_id": req.id, "state": req.state},
                                    status=202)
            services.transition(
                task=task,
                actor=self.actor,
                scope=self.scope,
                to=d["to"],
                reason=d["reason"],
                new_due_at=d["new_due_at"],
                revised=d["revised_estimate_minutes"],
            )
        except TaskError as e:
            return _err(e)
        return Response(task_detail(self.get_task(pk), self.scope))


class SubmitView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def post(self, request, pk):
        task = self.get_task(pk)
        s = SubmitSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            sub = services.submit(task=task, actor=self.actor, **s.validated_data)
        except TaskError as e:
            return _err(e)
        return Response({"id": sub.id, "status": "submitted_for_review"}, status=201)


class DependencyView(TaskBase):
    def get_permissions(self):
        return [MANAGE()]

    def post(self, request, pk):
        task = self.get_task(pk)
        s = DependencySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        other = self.get_task(s.validated_data["depends_on_id"])
        try:
            dep = services.add_dependency(task=task, depends_on=other)
        except TaskError as e:
            return _err(e)
        return Response({"id": dep.id}, status=201)


class SuggestSlotView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def post(self, request, pk):
        task = self.get_task(pk)
        s = SlotSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if task.assignee_id is None:
            return Response({"slot": None, "code": "unassigned", "reason": "Task has no assignee."})
        try:
            r = services.plan(task, s.validated_data.get("earliest"))
        except TaskError as e:
            return Response({"slot": None, "code": e.code, "reason": e.detail})
        slot = {"start": r.slot.start, "end": r.slot.end} if r.slot else None
        return Response({"slot": slot, "code": r.code, "reason": r.reason})


class ScheduleTaskView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def post(self, request, pk):
        task = self.get_task(pk)
        if (
            task.assignee_id != self.actor.id
            and "professional.manage_tasks" not in self.scope.perms
        ):
            return Response({"detail": "Not allowed."}, status=403)
        s = SlotSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            block, r = services.schedule(
                task=task, actor=self.actor, earliest=s.validated_data.get("earliest")
            )
        except TaskError as e:
            return _err(e)
        return Response(
            {
                "block": {"id": block.id, "start_at": block.start_at, "end_at": block.end_at},
                "code": "ok",
                "reason": "",
            },
            status=201,
        )


class AvailabilityView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def get(self, request):
        av = WorkAvailability.objects.filter(membership=self.actor).first()
        if av is None:
            return Response(
                {
                    "timezone": self.actor.organization.timezone,
                    "weekly_windows": [],
                    "daily_limit_minutes": None,
                    "default": True,
                }
            )
        return Response(
            {
                "timezone": av.timezone,
                "weekly_windows": av.weekly_windows,
                "daily_limit_minutes": av.daily_limit_minutes,
                "default": False,
            }
        )

    def put(self, request):
        from zoneinfo import available_timezones

        s = AvailabilitySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if d["timezone"] not in available_timezones():
            return Response({"detail": "Unknown timezone."}, status=400)
        try:
            services._windows(type("A", (), {"weekly_windows": d["weekly_windows"]})())
        except (KeyError, ValueError, TypeError):
            return Response({"detail": "Invalid weekly_windows."}, status=400)
        av, _ = WorkAvailability.objects.update_or_create(
            membership=self.actor,  # own availability only
            defaults={
                "timezone": d["timezone"],
                "weekly_windows": d["weekly_windows"],
                "daily_limit_minutes": d.get("daily_limit_minutes"),
            },
        )
        return Response(
            {
                "timezone": av.timezone,
                "weekly_windows": av.weekly_windows,
                "daily_limit_minutes": av.daily_limit_minutes,
                "default": False,
            }
        )


class MyScheduleView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def get(self, request):
        blocks = ProfessionalScheduleBlock.objects.filter(
            organization_id=self.ctx.organization_id, membership=self.actor
        ).order_by("start_at")
        return Response(
            {
                "blocks": [
                    {
                        "id": b.id,
                        "title": b.title,
                        "task_id": b.task_id,
                        "start_at": b.start_at,
                        "end_at": b.end_at,
                    }
                    for b in blocks
                ]
            }
        )


# ---------------- manager views ----------------
class ReviewCreateView(TaskBase):
    def get_permissions(self):
        return [REVIEW()]

    def post(self, request):
        s = ReviewSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        task = self.get_task(d["task_id"])  # scope-filtered: out of scope => 404
        try:
            rv = services.review(
                task=task,
                reviewer=self.actor,
                ctx=self.ctx,
                decision=d["decision"],
                comments=d["comments"],
            )
        except TaskError as e:
            return _err(e)
        return Response(
            {"id": rv.id, "decision": rv.decision, "task_status": task.status}, status=201
        )


class ManagerMembersView(TaskBase):
    def get_permissions(self):
        return [REPORTS()]

    def get(self, request):
        return Response(
            [
                {
                    **person(m),
                    "email": m.user.email,
                    "role": m.role.key,
                    "department": m.department.name if m.department else None,
                }
                for m in self.scope.visible_members().order_by("id")
            ]
        )


class ManagerDashboardView(TaskBase):
    """Read-only. The viewer is always the authenticated manager; the employee is only a target."""

    def get_permissions(self):
        return [REPORTS()]

    def get(self, request, membership_id):
        if membership_id not in self.scope.visible_member_ids():
            raise Http404
        m = OrganizationMembership.objects.select_related("user", "role", "department").get(
            id=membership_id, organization_id=self.ctx.organization_id
        )
        record(
            actor=request.user,
            action="manager.dashboard.view",
            ctx=self.ctx,
            object_ref=f"membership:{m.id}",
        )
        tasks = list(
            self.scope.visible_tasks()
            .filter(assignee=m)
            .select_related("project", "assignee__user")
            .order_by("due_at", "id")
        )
        blocks = ProfessionalScheduleBlock.objects.filter(
            organization_id=self.ctx.organization_id, membership=m
        ).order_by("start_at")
        ids = [t.id for t in tasks]
        subs = TaskSubmissionQ(ids)
        return Response(
            {
                "banner": f"Viewing professional workspace for {m.user.full_name or m.user.email}",
                "viewer": {"email": request.user.email, "membership_id": self.actor.id},
                "employee": {
                    **person(m),
                    "role": m.role.key,
                    "department": m.department.name if m.department else None,
                },
                "tasks": [task_summary(t) for t in tasks],
                "blockers": [task_summary(t) for t in tasks if t.status == "blocked"],
                "pending_reviews": [
                    task_summary(t) for t in tasks if t.status == "submitted_for_review"
                ],
                "submissions": subs,
                "upcoming_deadlines": [
                    {
                        "task_id": t.id,
                        "title": t.title,
                        "due_at": t.due_at,
                        "original_due_at": t.original_due_at,
                    }
                    for t in tasks
                    if t.due_at and t.status != "completed"
                ],
                "schedule": [
                    {
                        "task_id": b.task_id,
                        "title": b.title,
                        "start_at": b.start_at,
                        "end_at": b.end_at,
                    }
                    for b in blocks
                ],
            }
        )


def TaskSubmissionQ(task_ids):
    from .models import TaskSubmission

    return [
        {
            "task_id": s.task_id,
            "evidence_type": s.evidence_type,
            "evidence_reference": s.evidence_reference,
            "notes": s.notes,
            "submitted_at": s.submitted_at,
        }
        for s in TaskSubmission.objects.filter(task_id__in=task_ids).order_by("-id")[:50]
    ]


# ---------------- deadline approvals + org policy (Phase 5) ----------------
def _req_row(r: DeadlineChangeRequest) -> dict:
    return {
        "id": r.id, "state": r.state, "task": {"id": r.task_id, "title": r.task.title},
        "requested_by": person(r.requested_by), "from_due_at": r.from_due_at, "to_due_at": r.to_due_at,
        "reason": r.reason, "revised_estimate_minutes": r.revised_estimate_minutes,
        "decision_comment": r.decision_comment, "decided_at": r.decided_at, "created_at": r.created_at,
    }


class ApprovalListView(TaskBase):
    def get_permissions(self):
        return [HasOrgPermission("professional.approve")()]

    def _qs(self):
        return (DeadlineChangeRequest.objects.filter(
            task__in=self.scope.visible_tasks(), state="pending").exclude(requested_by_id=self.actor.id)
            .select_related("task", "requested_by__user"))

    def get(self, request):
        return Response([_req_row(r) for r in self._qs()])


class ApprovalDecideView(ApprovalListView):
    http_method_names = ["post", "options"]

    def post(self, request, pk):
        req = get_object_or_404(self._qs_any(), pk=pk)
        d = request.data if isinstance(request.data, dict) else {}
        try:
            services.decide_deadline_request(
                req=req, approver=self.actor, ctx=self.ctx, decision=str(d.get("decision", "")),
                comment=str(d.get("comment", ""))[:2000])
        except TaskError as e:
            return _err(e)
        req.refresh_from_db()
        return Response(_req_row(req))

    def _qs_any(self):  # includes decided ones so a double decision is 409, not 404; still scope-bound
        return (DeadlineChangeRequest.objects.filter(task__in=self.scope.visible_tasks())
                .exclude(requested_by_id=self.actor.id).select_related("task", "requested_by__user"))


class MyRequestsView(TaskBase):
    def get_permissions(self):
        return [OWN()]

    def get(self, request):
        qs = DeadlineChangeRequest.objects.filter(requested_by_id=self.actor.id).select_related(
            "task", "requested_by__user")
        return Response([_req_row(r) for r in qs])


class PolicyView(APIView):
    def get_permissions(self):
        return [HasOrgPermission("org.configure")()]

    @staticmethod
    def _out(p):
        return {"deadline_approval_threshold_hours": p.deadline_approval_threshold_hours if p else None,
                "auto_schedule_on_assign": p.auto_schedule_on_assign if p else False}

    def get(self, request):
        return Response(self._out(OrgSchedulingPolicy.objects.filter(
            organization_id=request.workspace_ctx.organization_id).first()))

    def put(self, request):
        d = request.data if isinstance(request.data, dict) else {}
        defaults = {}
        if "deadline_approval_threshold_hours" in d:
            v = d["deadline_approval_threshold_hours"]
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
                return Response({"code": "invalid_threshold"}, status=400)
            defaults["deadline_approval_threshold_hours"] = v
        if "auto_schedule_on_assign" in d:
            if not isinstance(d["auto_schedule_on_assign"], bool):
                return Response({"code": "invalid_auto_schedule"}, status=400)
            defaults["auto_schedule_on_assign"] = d["auto_schedule_on_assign"]
        p, _ = OrgSchedulingPolicy.objects.update_or_create(
            organization_id=request.workspace_ctx.organization_id, defaults=defaults)
        record(actor=request.user, action="org.scheduling_policy.changed", ctx=request.workspace_ctx,
               metadata=defaults)
        return Response(self._out(p))
