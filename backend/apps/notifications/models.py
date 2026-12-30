from django.conf import settings
from django.db import models


class Notification(models.Model):
    """In-app notification. A personal one can only ever target the workspace owner."""

    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    type = models.CharField(max_length=40)
    title = models.CharField(max_length=300)
    body = models.TextField(blank=True)
    object_ref = models.CharField(max_length=100, blank=True)
    dedupe_key = models.CharField(max_length=150, null=True, blank=True)  # noqa: DJ001 - NULLs keep the unique constraint optional
    read_at = models.DateTimeField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint(fields=["recipient", "dedupe_key"], name="uniq_notification_dedupe")]
        indexes = [models.Index(fields=["recipient", "workspace_type", "workspace_id", "read_at"])]
