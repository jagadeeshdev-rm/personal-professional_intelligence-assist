"""Chat history and uploaded documents. Everything here is owner-only: every query goes through
`conversations_for(ctx)` / `docs_for(ctx)`, which filter by the server-derived context."""

from django.conf import settings
from django.db import models

MAX_CONVERSATIONS = 20  # recent conversations kept per user and workspace type


class Conversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    title = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["user", "workspace_type", "-updated_at"])]


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10)  # user | assistant
    text = models.TextField()
    meta = models.JSONField(default=dict, blank=True)  # cards, citations, navigation
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class Document(models.Model):
    """Extracted text only; the uploaded file itself is not kept."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    workspace_type = models.CharField(max_length=12)
    workspace_id = models.BigIntegerField()
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=10)
    char_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class DocumentChunk(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    idx = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        ordering = ["document_id", "idx"]


def conversations_for(ctx):
    return Conversation.objects.filter(
        user_id=ctx.actor_user_id, workspace_type=ctx.workspace_type.value, workspace_id=ctx.workspace_id
    )


def docs_for(ctx):
    return Document.objects.filter(
        user_id=ctx.actor_user_id, workspace_type=ctx.workspace_type.value, workspace_id=ctx.workspace_id
    )
