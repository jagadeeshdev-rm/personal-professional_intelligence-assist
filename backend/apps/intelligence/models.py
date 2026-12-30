from django.conf import settings
from django.db import models


class AIRun(models.Model):
    """One model invocation. Pointers and metadata only: never raw source content."""

    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    source_item = models.ForeignKey("integrations.SourceItem", null=True, on_delete=models.SET_NULL, related_name="+")
    source_hash = models.CharField(max_length=64, blank=True)
    provider = models.CharField(max_length=30)
    model = models.CharField(max_length=60)
    prompt_version = models.CharField(max_length=30)
    status = models.CharField(max_length=10, default="running")  # running | ok | failed
    error_code = models.CharField(max_length=60, blank=True)
    usage = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["source_item", "source_hash"])]


class AIExtraction(models.Model):
    run = models.ForeignKey(AIRun, on_delete=models.CASCADE, related_name="extractions")
    source_item = models.ForeignKey("integrations.SourceItem", null=True, on_delete=models.SET_NULL, related_name="+")
    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    classification = models.CharField(max_length=20)
    requires_action = models.BooleanField(default=False)
    confidence = models.FloatField()
    risk_flags = models.JSONField(default=list)
    structured_payload = models.JSONField(default=dict)  # evidence pointers + candidate fields


class ActionProposal(models.Model):
    """No execution until policy checks pass. Visible only to the owning user/membership."""

    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    owner_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    membership = models.ForeignKey("organizations.OrganizationMembership", null=True, blank=True,
                                   on_delete=models.CASCADE, related_name="+")
    source_item = models.ForeignKey("integrations.SourceItem", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    run = models.ForeignKey(AIRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="proposals")
    proposal_type = models.CharField(max_length=30)
    policy_class = models.CharField(max_length=40)
    approval_state = models.CharField(max_length=10, default="pending")  # pending|executed|rejected
    payload = models.JSONField(default=dict)  # {"tool": ..., "params": {...}}
    confidence = models.FloatField(default=0)
    explanation = models.TextField(blank=True)
    evidence = models.JSONField(default=list)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by_policy = models.BooleanField(default=False)
    decision_reason = models.CharField(max_length=500, blank=True)
    created_object_type = models.CharField(max_length=30, blank=True)
    created_object_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["workspace_type", "workspace_id", "approval_state"])]
        ordering = ["-id"]


class ToolExecution(models.Model):
    proposal = models.ForeignKey(ActionProposal, on_delete=models.CASCADE, related_name="executions")
    tool_name = models.CharField(max_length=60)
    actor_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    result_status = models.CharField(max_length=10)
    executed_at = models.DateTimeField(auto_now_add=True)


class AutomationRule(models.Model):
    """Owner-enabled automation. Default off; personal workspace only in this phase."""

    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    owner_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=40)
    enabled = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace_type", "workspace_id", "owner_user", "key"],
                                               name="uniq_rule")]
