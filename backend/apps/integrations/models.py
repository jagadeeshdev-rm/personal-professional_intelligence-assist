from django.conf import settings
from django.db import models

from .crypto import decrypt_json, encrypt_json


class IntegrationConnection(models.Model):
    """A provider account connected to exactly one workspace. Tokens are Fernet-encrypted."""

    workspace_type = models.CharField(max_length=12)  # personal | professional
    workspace_id = models.BigIntegerField()  # personal workspace id, or organization id
    owner_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    membership = models.ForeignKey(
        "organizations.OrganizationMembership", null=True, blank=True,
        on_delete=models.CASCADE, related_name="+",
    )
    provider = models.CharField(max_length=12)  # google | microsoft
    provider_account_id = models.CharField(max_length=200)
    account_email = models.CharField(max_length=254, blank=True)
    scopes = models.JSONField(default=list)
    encrypted_tokens = models.TextField(blank=True)
    status = models.CharField(max_length=14, default="active")  # active|needs_reauth|error|revoked
    cursors = models.JSONField(default=dict, blank=True)
    watch_state = models.JSONField(default=dict, blank=True)
    watch_expiry = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=100, blank=True)  # machine code only
    lock_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace_type", "workspace_id", "provider", "provider_account_id"],
                name="uniq_connection_account_per_workspace",
            )
        ]
        indexes = [models.Index(fields=["status", "watch_expiry"])]

    def __repr__(self):
        return f"<IntegrationConnection {self.pk} {self.provider} {self.workspace_type}>"

    def set_tokens(self, tokens: dict) -> None:
        self.encrypted_tokens = encrypt_json(tokens) if tokens else ""

    def get_tokens(self) -> dict:
        return decrypt_json(self.encrypted_tokens)

    @property
    def is_syncable(self) -> bool:
        return self.status == "active" and bool(self.encrypted_tokens)


class SourceItem(models.Model):
    """Minimal normalized metadata for an imported email/event. No bodies or attachments."""

    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    connection = models.ForeignKey(IntegrationConnection, on_delete=models.CASCADE, related_name="items")
    provider_item_id = models.CharField(max_length=300)
    source_type = models.CharField(max_length=20)  # calendar_event | email
    title = models.CharField(max_length=500, blank=True)
    sender = models.CharField(max_length=300, blank=True)
    snippet = models.CharField(max_length=300, blank=True)
    start_at = models.DateTimeField(null=True, blank=True)
    end_at = models.DateTimeField(null=True, blank=True)
    all_day = models.BooleanField(default=False)
    event_timezone = models.CharField(max_length=64, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    source_hash = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, default="active")  # active | deleted
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["connection", "provider_item_id"], name="uniq_item_per_connection")
        ]
        indexes = [models.Index(fields=["workspace_type", "workspace_id", "source_type"])]

    def save(self, *args, **kwargs):
        c = self.connection
        if (self.workspace_type, self.workspace_id) != (c.workspace_type, c.workspace_id):
            raise ValueError("source item must live in its connection's workspace")
        super().save(*args, **kwargs)


class SyncRun(models.Model):
    connection = models.ForeignKey(IntegrationConnection, on_delete=models.CASCADE, related_name="runs")
    kind = models.CharField(max_length=12)  # initial | incremental
    status = models.CharField(max_length=10, default="running")  # running | ok | failed
    transient = models.BooleanField(default=False)
    error_code = models.CharField(max_length=100, blank=True)
    items_created = models.PositiveIntegerField(default=0)
    items_updated = models.PositiveIntegerField(default=0)
    items_deleted = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
