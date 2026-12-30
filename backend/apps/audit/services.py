from .models import AuditEvent

_FORBIDDEN = ("token", "password", "secret", "body", "content")


def record(*, actor, action, ctx=None, object_ref="", metadata=None) -> AuditEvent:
    """Write an audit event. `ctx` is a WorkspaceContext (optional). Rejects secret-looking keys."""
    metadata = metadata or {}
    for k in metadata:
        if any(f in k.lower() for f in _FORBIDDEN):
            raise ValueError(f"audit metadata key not allowed: {k}")
    return AuditEvent.objects.create(
        actor=actor,
        workspace_type=ctx.workspace_type.value if ctx else "",
        workspace_id=ctx.workspace_id if ctx else None,
        organization_id=ctx.organization_id if ctx else None,
        action=action,
        object_ref=object_ref,
        metadata=metadata,
    )
