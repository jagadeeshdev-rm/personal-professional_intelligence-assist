from django.db import models


class Immutable(models.Model):
    """Append-only history rows."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(f"{type(self).__name__} is immutable")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(f"{type(self).__name__} is immutable")


class Status(models.TextChoices):
    BACKLOG = "backlog"
    ASSIGNED = "assigned"
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted_for_review"
    CHANGES_REQUESTED = "changes_requested"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    POSTPONED = "postponed"


class Task(models.Model):
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.CASCADE, related_name="tasks"
    )
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="tasks")
    milestone = models.ForeignKey(
        "projects.Milestone", null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks"
    )
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    acceptance_criteria = models.TextField(blank=True)
    assignee = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_tasks",
    )
    created_by = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    priority = models.PositiveSmallIntegerField(default=3)
    estimate_minutes = models.PositiveIntegerField(null=True, blank=True)
    original_due_at = models.DateTimeField(null=True, blank=True)  # set once, never changed
    due_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.BACKLOG)
    blocked_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "assignee", "status"])]

    def save(self, *args, **kwargs):
        if self.pk:
            old = Task.objects.filter(pk=self.pk).values_list("original_due_at", flat=True).first()
            if old != self.original_due_at:
                raise PermissionError("original_due_at is immutable")
        super().save(*args, **kwargs)


class TaskStatusHistory(Immutable):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="status_history")
    from_status = models.CharField(max_length=24)
    to_status = models.CharField(max_length=24)
    actor_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    reason = models.TextField(blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)


class DueDateHistory(Immutable):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="due_history")
    from_due_at = models.DateTimeField(null=True)
    to_due_at = models.DateTimeField()
    reason = models.TextField()
    revised_estimate_minutes = models.PositiveIntegerField()
    requested_by = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    approved_by = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    changed_at = models.DateTimeField(auto_now_add=True)


class TaskDependency(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="dependencies")
    depends_on = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="dependents")
    dependency_type = models.CharField(max_length=20, default="finish_to_start")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "depends_on"], name="uniq_task_dependency")
        ]


class TaskSubmission(Immutable):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="submissions")
    submitted_by = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    evidence_type = models.CharField(max_length=20, blank=True)  # link|build|document|test_result
    evidence_reference = models.CharField(max_length=500, blank=True)
    notes = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)


class ManagerReview(Immutable):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="reviews")
    reviewer = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    decision = models.CharField(max_length=20)  # approved | changes_requested
    comments = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(auto_now_add=True)


class WorkAvailability(models.Model):
    membership = models.OneToOneField(
        "organizations.OrganizationMembership",
        on_delete=models.CASCADE,
        related_name="availability",
    )
    timezone = models.CharField(max_length=64, default="UTC")
    weekly_windows = models.JSONField(default=list)  # [{"weekday":0,"start":"09:00","end":"17:00"}]
    daily_limit_minutes = models.PositiveIntegerField(null=True, blank=True)


class ProfessionalScheduleBlock(models.Model):
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.CASCADE, related_name="+"
    )
    membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.CASCADE,
        related_name="schedule_blocks",
    )
    task = models.ForeignKey(
        Task, null=True, blank=True, on_delete=models.CASCADE, related_name="blocks"
    )
    title = models.CharField(max_length=300)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["membership", "start_at"])]


class OrgSchedulingPolicy(models.Model):
    """Per-organization automation/approval configuration (admin-set)."""

    organization = models.OneToOneField(
        "organizations.Organization", on_delete=models.CASCADE, related_name="scheduling_policy"
    )
    # null = disabled: postponements apply immediately (Phase 2 behaviour)
    deadline_approval_threshold_hours = models.PositiveIntegerField(null=True, blank=True)
    auto_schedule_on_assign = models.BooleanField(default=False)


class DeadlineChangeRequest(models.Model):
    """A requested deadline move awaiting an authorized manager. The task is untouched until approved."""

    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="deadline_requests")
    requested_by = models.ForeignKey(
        "organizations.OrganizationMembership", on_delete=models.CASCADE, related_name="+"
    )
    from_due_at = models.DateTimeField(null=True)
    to_due_at = models.DateTimeField()
    reason = models.TextField()
    revised_estimate_minutes = models.PositiveIntegerField()
    state = models.CharField(max_length=20, default="pending")  # pending|approved|rejected|revision_requested
    decided_by = models.ForeignKey(
        "organizations.OrganizationMembership", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
