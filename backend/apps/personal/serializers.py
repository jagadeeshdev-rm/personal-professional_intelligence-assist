import re
from zoneinfo import available_timezones

from rest_framework import serializers

from .models import (
    ActivityHistory,
    DailyReflection,
    Goal,
    Habit,
    PersonalPreferences,
    PersonalTask,
    Reminder,
    Routine,
    ScheduleBlock,
)
from .recurrence import validate_rule

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def valid_timezone(v):
    if v not in available_timezones():
        raise serializers.ValidationError("Unknown timezone.")
    return v


class OnboardSerializer(serializers.Serializer):
    timezone = serializers.CharField(validators=[valid_timezone])


class PreferencesSerializer(serializers.ModelSerializer):
    class Meta:
        model = PersonalPreferences
        fields = ["schedule_rules", "protected_hours", "notification_settings"]


def _rule(value):
    try:
        validate_rule(value)
    except ValueError as e:
        raise serializers.ValidationError(str(e)) from e
    return value


class TaskSerializer(serializers.ModelSerializer):
    history = serializers.SerializerMethodField()

    class Meta:
        model = PersonalTask
        fields = [
            "id",
            "title",
            "notes",
            "due_at",
            "estimate_minutes",
            "priority",
            "status",
            "percent_complete",
            "planned_date",
            "current_date",
            "history",
        ]
        read_only_fields = ["status", "percent_complete", "planned_date", "current_date"]

    def get_history(self, obj):
        rows = ActivityHistory.objects.filter(
            workspace_id=obj.workspace_id, object_type="task", object_id=obj.id
        ).order_by("-id")
        return [{"event_type": r.event_type, "data": r.data, "at": r.created_at} for r in rows]


class TaskStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=["todo", "complete", "skipped", "postponed", "partial"]
    )
    percent = serializers.IntegerField(required=False, min_value=1, max_value=99)
    to_date = serializers.DateField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate(self, a):
        if a["status"] == "partial" and "percent" not in a:
            raise serializers.ValidationError({"percent": "Required for partial."})
        if a["status"] == "postponed" and "to_date" not in a:
            raise serializers.ValidationError({"to_date": "Required for postponed."})
        return a


class SlotRequestSerializer(serializers.Serializer):
    earliest = serializers.DateTimeField(required=False)


class RoutineSerializer(serializers.ModelSerializer):
    recurrence_rule = serializers.JSONField(validators=[_rule])

    class Meta:
        model = Routine
        exclude = ["workspace"]


class OccurrenceSerializer(serializers.Serializer):
    date = serializers.DateField()
    status = serializers.ChoiceField(choices=["complete", "skipped", "postponed", "partial", "todo"])
    note = serializers.CharField(required=False, allow_blank=True)


class GoalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Goal
        exclude = ["workspace"]


class HabitSerializer(serializers.ModelSerializer):
    recurrence_rule = serializers.JSONField(validators=[_rule], default=dict)
    current_streak = serializers.SerializerMethodField()
    completions_count = serializers.SerializerMethodField()

    class Meta:
        model = Habit
        exclude = ["workspace"]

    def get_completions_count(self, obj):
        return obj.completions.count()

    def get_current_streak(self, obj):
        from datetime import timedelta

        days = sorted(obj.completions.values_list("date", flat=True), reverse=True)
        if not days:
            return 0
        streak, expect = 0, days[0]
        for d in days:
            if d == expect:
                streak += 1
                expect = d - timedelta(days=1)
            else:
                break
        return streak


class HabitCompleteSerializer(serializers.Serializer):
    date = serializers.DateField()


class ReminderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reminder
        fields = ["id", "reminder_type", "title", "schedule", "enabled"]

    def validate_reminder_type(self, v):
        if v not in ("general", "medication", "followup"):
            raise serializers.ValidationError("Unknown reminder type.")
        return v

    def validate_schedule(self, v):
        times = v.get("times") if isinstance(v, dict) else None
        if (
            not isinstance(times, list)
            or not times
            or any(not isinstance(t, str) or not _TIME.match(t) for t in times)
        ):
            raise serializers.ValidationError("schedule.times must be a list of HH:MM values.")
        return v


class ReflectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = DailyReflection
        fields = ["id", "date", "text"]

    def validate_date(self, v):
        qs = DailyReflection.objects.filter(
            workspace_id=self.context["request"].workspace_ctx.workspace_id, date=v
        )
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A reflection for this day already exists.")
        return v


class BlockSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScheduleBlock
        fields = [
            "id",
            "title",
            "start_at",
            "end_at",
            "is_protected",
            "is_fixed",
            "object_type",
            "object_id",
            "status",
        ]
        read_only_fields = ["object_type", "object_id"]

    def validate(self, a):
        start = a.get("start_at", getattr(self.instance, "start_at", None))
        end = a.get("end_at", getattr(self.instance, "end_at", None))
        if start and end and end <= start:
            raise serializers.ValidationError("end_at must be after start_at.")
        return a
