from django.conf import settings
from django.db import models


class PersonalWorkspace(models.Model):
    """Private workspace. Exactly one owner. Deliberately NO organization link."""

    owner_user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="personal_workspace"
    )  # OneToOne => owner_user_id UNIQUE
    timezone = models.CharField(max_length=64, default="UTC")
    created_at = models.DateTimeField(auto_now_add=True)


class PersonalPreferences(models.Model):
    workspace = models.OneToOneField(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="preferences"
    )
    schedule_rules = models.JSONField(default=dict, blank=True)
    protected_hours = models.JSONField(default=list, blank=True)
    notification_settings = models.JSONField(default=dict, blank=True)


class Status(models.TextChoices):
    TODO = "todo"
    COMPLETE = "complete"
    SKIPPED = "skipped"
    POSTPONED = "postponed"
    PARTIAL = "partial"


class PersonalTask(models.Model):
    workspace = models.ForeignKey(PersonalWorkspace, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=300)
    notes = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    estimate_minutes = models.PositiveIntegerField(null=True, blank=True)
    priority = models.PositiveSmallIntegerField(default=3)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.TODO)
    percent_complete = models.PositiveSmallIntegerField(default=0)
    planned_date = models.DateField()  # original plan, never overwritten
    current_date = models.DateField()  # where it sits now (carry-forward)
    created_at = models.DateTimeField(auto_now_add=True)


class Routine(models.Model):
    workspace = models.ForeignKey(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="routines"
    )
    title = models.CharField(max_length=300)
    recurrence_rule = models.JSONField(default=dict)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    start_time = models.TimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(default=30)
    preferred_window_start = models.TimeField(null=True, blank=True)
    preferred_window_end = models.TimeField(null=True, blank=True)
    priority = models.PositiveSmallIntegerField(default=3)
    flexibility = models.CharField(max_length=10, default="flexible")  # fixed | flexible
    reminder_minutes_before = models.PositiveIntegerField(null=True, blank=True)
    active = models.BooleanField(default=True)


class RoutineOccurrence(models.Model):
    routine = models.ForeignKey(Routine, on_delete=models.CASCADE, related_name="occurrences")
    date = models.DateField()
    status = models.CharField(max_length=12)
    note = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["routine", "date"], name="uniq_routine_date")
        ]


class Goal(models.Model):
    workspace = models.ForeignKey(PersonalWorkspace, on_delete=models.CASCADE, related_name="goals")
    title = models.CharField(max_length=300)
    target_date = models.DateField(null=True, blank=True)
    frequency = models.CharField(max_length=100, blank=True)
    progress_percent = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=12, default="active")


class Habit(models.Model):
    workspace = models.ForeignKey(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="habits"
    )
    title = models.CharField(max_length=300)
    recurrence_rule = models.JSONField(default=dict)
    active = models.BooleanField(default=True)


class HabitCompletion(models.Model):
    habit = models.ForeignKey(Habit, on_delete=models.CASCADE, related_name="completions")
    date = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["habit", "date"], name="uniq_habit_date")]


class Reminder(models.Model):
    """Medication reminders are name + schedule ONLY. No dosage, diagnosis or advice fields."""

    workspace = models.ForeignKey(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="reminders"
    )
    reminder_type = models.CharField(
        max_length=12, default="general"
    )  # general|medication|followup
    title = models.CharField(max_length=300)
    schedule = models.JSONField(default=dict)
    enabled = models.BooleanField(default=True)


class ScheduleBlock(models.Model):
    workspace = models.ForeignKey(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="blocks"
    )
    object_type = models.CharField(
        max_length=12, default="custom"
    )  # task|routine|event|protected|custom
    object_id = models.BigIntegerField(null=True, blank=True)
    title = models.CharField(max_length=300)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    is_protected = models.BooleanField(default=False)
    is_fixed = models.BooleanField(default=False)
    status = models.CharField(max_length=12, default="planned")
    # automation: imported meetings link to their source; moved blocks keep the first planned time
    source_item = models.ForeignKey(
        "integrations.SourceItem", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    original_start_at = models.DateTimeField(null=True, blank=True)
    original_end_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["workspace", "start_at"])]


class DailyReflection(models.Model):
    workspace = models.ForeignKey(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="reflections"
    )
    date = models.DateField()
    text = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "date"], name="uniq_reflection_day")
        ]


class ImportedItem(models.Model):
    """Remembers which synced calendar events already became a task/routine, so sync never duplicates them
    and never re-creates something the owner deleted."""

    workspace = models.ForeignKey(PersonalWorkspace, on_delete=models.CASCADE, related_name="imported")
    source_item_id = models.BigIntegerField()
    kind = models.CharField(max_length=10)  # task | routine
    object_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace", "source_item_id"], name="uniq_imported_item")]


class ActivityHistory(models.Model):
    """Owner's private activity history (personal_activity_history)."""

    workspace = models.ForeignKey(
        PersonalWorkspace, on_delete=models.CASCADE, related_name="history"
    )
    object_type = models.CharField(max_length=20)
    object_id = models.BigIntegerField()
    event_type = models.CharField(max_length=30)
    actor_user_id = models.BigIntegerField()
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "personal_activity_history"
        indexes = [models.Index(fields=["workspace", "object_type", "object_id"])]
