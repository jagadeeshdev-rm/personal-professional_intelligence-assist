"""Server-side WorkspaceContext. Never built from client input: derived from the authenticated
session user + the *kind* of dashboard selected, then authorized fresh from the database."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

SESSION_KEY = "workspace_kind"  # only the kind is stored in session; never ids


class WorkspaceType(enum.Enum):
    PERSONAL = "personal"
    PROFESSIONAL = "professional"


class WorkspaceDenied(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class WorkspaceContext:
    workspace_type: WorkspaceType
    workspace_id: int
    actor_user_id: int
    owner_user_id: int | None = None  # PERSONAL only
    organization_id: int | None = None  # PROFESSIONAL only
    membership_id: int | None = None
    permission_keys: frozenset = field(default_factory=frozenset)
    permitted_source_ids: tuple = ()
    allowed_tools: tuple = ()
    data_sensitivity: str = "internal"

    @classmethod
    def for_personal(cls, user, workspace) -> WorkspaceContext:
        if workspace.owner_user_id != user.id:
            raise WorkspaceDenied("not_owner", "Not the workspace owner.")
        return cls(
            workspace_type=WorkspaceType.PERSONAL,
            workspace_id=workspace.id,
            actor_user_id=user.id,
            owner_user_id=user.id,
            data_sensitivity="private",
        )

    @classmethod
    def for_professional(cls, user, membership) -> WorkspaceContext:
        if membership.user_id != user.id or membership.status != "active":
            raise WorkspaceDenied("no_organization_access", "No active organization access.")
        keys = frozenset(membership.role.permissions.values_list("key", flat=True))
        return cls(
            workspace_type=WorkspaceType.PROFESSIONAL,
            workspace_id=membership.organization_id,
            actor_user_id=user.id,
            organization_id=membership.organization_id,
            membership_id=membership.id,
            permission_keys=keys,
        )


def authorize(user, kind: str) -> WorkspaceContext:
    """Fresh DB authorization. Called on every switch AND every request."""
    from apps.organizations.models import OrganizationMembership
    from apps.personal.models import PersonalWorkspace

    acct = getattr(user, "account_type", None)
    if acct and kind in ("personal", "professional") and acct != kind:
        raise WorkspaceDenied("wrong_account_type", f"This is a {acct} account.")
    if kind == WorkspaceType.PERSONAL.value:
        ws = PersonalWorkspace.objects.filter(owner_user_id=user.id).first()
        if ws is None:
            raise WorkspaceDenied("personal_not_onboarded", "Complete personal onboarding first.")
        return WorkspaceContext.for_personal(user, ws)
    if kind == WorkspaceType.PROFESSIONAL.value:
        m = (
            OrganizationMembership.objects.select_related("role", "organization")
            .filter(user_id=user.id, status="active", organization__status="active")
            .order_by("id")
            .first()
        )
        if m is None:
            raise WorkspaceDenied("no_organization_access", "No active organization access.")
        return WorkspaceContext.for_professional(user, m)
    raise WorkspaceDenied("invalid_workspace", "Unknown workspace.")


def resolve_context(request) -> WorkspaceContext | None:
    """Context for the currently selected dashboard, re-authorized now. None if none/denied."""
    if hasattr(request, "_workspace_ctx"):
        return request._workspace_ctx
    ctx = None
    user = getattr(request, "user", None)
    kind = request.session.get(SESSION_KEY) if user and user.is_authenticated else None
    if kind:
        try:
            ctx = authorize(user, kind)
        except WorkspaceDenied:
            ctx = None
    request._workspace_ctx = ctx
    return ctx
