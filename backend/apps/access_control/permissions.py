from rest_framework.permissions import BasePermission, IsAuthenticated

from apps.workspaces.context import WorkspaceType, resolve_context


class _WithContext(BasePermission):
    ctx_type: WorkspaceType

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        ctx = resolve_context(request)
        if ctx is None or ctx.workspace_type is not self.ctx_type:
            return False
        request.workspace_ctx = ctx
        return True


class IsPersonalOwner(_WithContext):
    """Selected dashboard is PERSONAL and the workspace is owned by request.user (fresh check)."""

    ctx_type = WorkspaceType.PERSONAL

    def has_permission(self, request, view):
        ok = super().has_permission(request, view)
        return ok and request.workspace_ctx.owner_user_id == request.user.id


class HasActiveMembership(_WithContext):
    ctx_type = WorkspaceType.PROFESSIONAL


def HasOrgPermission(key: str):
    class _Perm(HasActiveMembership):
        message = f"Missing permission: {key}"

        def has_permission(self, request, view):
            return (
                super().has_permission(request, view)
                and key in request.workspace_ctx.permission_keys
            )

    _Perm.__name__ = f"HasOrgPermission_{key.replace('.', '_')}"
    return _Perm


__all__ = ["IsAuthenticated", "IsPersonalOwner", "HasActiveMembership", "HasOrgPermission"]


class HasAnyWorkspace(BasePermission):
    """Any selected dashboard (personal or professional), re-authorized now."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        ctx = resolve_context(request)
        if ctx is None:
            return False
        request.workspace_ctx = ctx
        return True
