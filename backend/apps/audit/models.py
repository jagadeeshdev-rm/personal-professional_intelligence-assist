from django.conf import settings
from django.db import models


class AuditEvent(models.Model):
    """Append-only. Never store secrets or private content in `metadata`."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    workspace_type = models.CharField(max_length=16, blank=True)
    workspace_id = models.BigIntegerField(null=True, blank=True)
    organization_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    action = models.CharField(max_length=100, db_index=True)
    object_ref = models.CharField(max_length=200, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organization_id", "timestamp"])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("AuditEvent is immutable")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("AuditEvent is immutable")
