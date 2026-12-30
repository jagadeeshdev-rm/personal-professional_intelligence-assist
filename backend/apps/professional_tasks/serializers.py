from rest_framework import serializers

from .models import Task
from .services import TRANSITIONS, unfinished_prerequisites


def person(m):
    if m is None:
        return None
    return {"membership_id": m.id, "name": m.user.full_name or m.user.email}


def task_summary(t: Task) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "status": t.status,
        "priority": t.priority,
        "project": {"id": t.project_id, "name": t.project.name},
        "assignee": person(t.assignee),
        "estimate_minutes": t.estimate_minutes,
        "original_due_at": t.original_due_at,
        "due_at": t.due_at,
        "blocked_reason": t.blocked_reason,
    }


def task_detail(t: Task, scope) -> dict:
    d = task_summary(t)
    prereqs = list(unfinished_prerequisites(t).select_related("assignee__user"))
    from apps.projects.models import ProjectMember

    visible = set(
        scope.visible_tasks().filter(id__in=[p.id for p in prereqs]).values_list("id", flat=True)
    )
    # blocker details are also shown to members of the blocker's own project
    my_projects = set(
        ProjectMember.objects.filter(membership_id=scope.membership_id).values_list(
            "project_id", flat=True
        )
    )
    visible |= {p.id for p in prereqs if p.project_id in my_projects}
    d.update(
        description=t.description,
        acceptance_criteria=t.acceptance_criteria,
        is_blocked_by_dependency=bool(prereqs),
        blocked_by=[
            {"id": p.id, "title": p.title, "status": p.status, "owner": person(p.assignee)}
            for p in prereqs
            if p.id in visible
        ],
        hidden_blockers=sum(1 for p in prereqs if p.id not in visible),
        allowed_transitions=sorted(TRANSITIONS.get(t.status, [])),
        submissions=[
            {
                "id": s.id,
                "evidence_type": s.evidence_type,
                "evidence_reference": s.evidence_reference,
                "notes": s.notes,
                "submitted_at": s.submitted_at,
            }
            for s in t.submissions.order_by("-id")
        ],
        reviews=[
            {
                "id": r.id,
                "decision": r.decision,
                "comments": r.comments,
                "reviewed_at": r.reviewed_at,
                "reviewer": person(r.reviewer),
            }
            for r in t.reviews.select_related("reviewer__user").order_by("-id")
        ],
        status_history=[
            {
                "from": h.from_status,
                "to": h.to_status,
                "reason": h.reason,
                "at": h.changed_at,
                "actor": h.actor_membership_id,
            }
            for h in t.status_history.order_by("id")
        ],
        due_date_history=[
            {
                "from_due_at": h.from_due_at,
                "to_due_at": h.to_due_at,
                "reason": h.reason,
                "revised_estimate_minutes": h.revised_estimate_minutes,
                "requested_by": h.requested_by_id,
                "approved_by": h.approved_by_id,
                "at": h.changed_at,
            }
            for h in t.due_history.order_by("id")
        ],
    )
    return d


class TaskCreateSerializer(serializers.Serializer):
    project_id = serializers.IntegerField()
    title = serializers.CharField(max_length=300)
    description = serializers.CharField(required=False, allow_blank=True)
    acceptance_criteria = serializers.CharField(required=False, allow_blank=True)
    assignee_membership_id = serializers.IntegerField(required=False, allow_null=True)
    due_at = serializers.DateTimeField(required=False, allow_null=True)
    estimate_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    priority = serializers.IntegerField(required=False, min_value=1, max_value=5, default=3)
    milestone_id = serializers.IntegerField(required=False, allow_null=True)


class TaskUpdateSerializer(serializers.Serializer):
    # due dates are deliberately absent: only the postponement flow may change them
    title = serializers.CharField(max_length=300, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    acceptance_criteria = serializers.CharField(required=False, allow_blank=True)
    priority = serializers.IntegerField(required=False, min_value=1, max_value=5)
    estimate_minutes = serializers.IntegerField(required=False, min_value=1)


class TransitionSerializer(serializers.Serializer):
    to = serializers.CharField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    new_due_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    revised_estimate_minutes = serializers.IntegerField(
        required=False, allow_null=True, default=None
    )


class SubmitSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    evidence_type = serializers.ChoiceField(
        choices=["", "link", "build", "document", "test_result"], required=False, default=""
    )
    evidence_reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=500
    )


class ReviewSerializer(serializers.Serializer):
    task_id = serializers.IntegerField()
    decision = serializers.ChoiceField(choices=["approved", "changes_requested"])
    comments = serializers.CharField(required=False, allow_blank=True, default="")


class DependencySerializer(serializers.Serializer):
    depends_on_id = serializers.IntegerField()


class AssignSerializer(serializers.Serializer):
    assignee_membership_id = serializers.IntegerField()


class SlotSerializer(serializers.Serializer):
    earliest = serializers.DateTimeField(required=False)


class AvailabilitySerializer(serializers.Serializer):
    timezone = serializers.CharField()
    weekly_windows = serializers.ListField(child=serializers.DictField())
    daily_limit_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=1)
