"""Server-side AI contexts. Built only from an authenticated user + membership/workspace object
that the server already authorized: there is no way to pass ids in."""

import dataclasses

from apps.workspaces.context import WorkspaceContext, WorkspaceDenied, WorkspaceType

TOOL_PERMISSION = {"personal.create_task": None, "professional.create_task": "professional.manage_tasks"}


def allowed_tools_for(ctx: WorkspaceContext) -> tuple:
    if ctx.workspace_type is WorkspaceType.PERSONAL:
        return ("personal.create_task",)
    if "professional.manage_tasks" in ctx.permission_keys:
        return ("professional.create_task",)
    return ()


def with_tools(ctx: WorkspaceContext) -> WorkspaceContext:
    return dataclasses.replace(ctx, allowed_tools=allowed_tools_for(ctx))


def ai_context_for_personal(user, workspace) -> WorkspaceContext:
    return with_tools(WorkspaceContext.for_personal(user, workspace))


def ai_context_for_membership(membership) -> WorkspaceContext:
    return with_tools(WorkspaceContext.for_professional(membership.user, membership))


def ctx_for_item(item) -> WorkspaceContext | None:
    """Derive the job context from the item's own connection (never from a caller). None = not eligible."""
    from apps.personal.models import PersonalWorkspace

    conn = item.connection
    if conn.status != "active" or (item.workspace_type, item.workspace_id) != (conn.workspace_type, conn.workspace_id):
        return None
    try:
        if conn.workspace_type == "personal":
            ws = PersonalWorkspace.objects.filter(id=conn.workspace_id, owner_user_id=conn.owner_user_id).first()
            return ai_context_for_personal(conn.owner_user, ws) if ws else None
        m = conn.membership
        if m is None or m.organization_id != conn.workspace_id or m.user_id != conn.owner_user_id:
            return None
        if m.organization.status != "active":
            return None
        return ai_context_for_membership(m)
    except WorkspaceDenied:
        return None
