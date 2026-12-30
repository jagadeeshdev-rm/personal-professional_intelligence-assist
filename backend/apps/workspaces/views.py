from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasActiveMembership
from apps.organizations.models import OrganizationMembership
from apps.personal.models import PersonalWorkspace

from .context import SESSION_KEY, WorkspaceDenied, authorize


@api_view(["GET"])
@authentication_classes([])
@permission_classes([])
def health(request):
    """Liveness probe. No data, no auth."""
    return Response({"status": "ok"})


class SelectSerializer(serializers.Serializer):
    workspace = serializers.ChoiceField(choices=["personal", "professional"])
    # Any other keys (ids etc.) are ignored by design.


class SelectWorkspaceView(APIView):
    serializer_class = SelectSerializer

    def post(self, request):
        s = SelectSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        kind = s.validated_data["workspace"]
        try:
            authorize(request.user, kind)  # fresh authorization on every switch
        except WorkspaceDenied as e:
            request.session.pop(SESSION_KEY, None)
            status = 409 if e.code == "personal_not_onboarded" else 403
            return Response({"detail": e.message, "code": e.code}, status=status)
        request.session[SESSION_KEY] = kind  # kind only; no ids in session
        return Response({"workspace": kind})


class MyWorkspacesView(APIView):
    def get(self, request):
        onboarded = PersonalWorkspace.objects.filter(owner_user_id=request.user.id).exists()
        has_org = OrganizationMembership.objects.filter(
            user_id=request.user.id, status="active"
        ).exists()
        return Response(
            {
                "personal": {"available": True, "onboarded": onboarded},
                "professional": {
                    "available": has_org,
                    "reason": None if has_org else "no_organization_access",
                },
                "selected": request.session.get(SESSION_KEY),
            }
        )


class ProfessionalMeView(APIView):
    permission_classes = [HasActiveMembership]

    def get(self, request):
        ctx = request.workspace_ctx
        m = OrganizationMembership.objects.select_related("organization", "role", "department").get(
            id=ctx.membership_id, user_id=request.user.id, organization_id=ctx.organization_id
        )
        return Response(
            {
                "organization": {"id": m.organization_id, "name": m.organization.name},
                "role": m.role.key,
                "department": m.department.name if m.department else None,
                "permissions": sorted(ctx.permission_keys),
            }
        )
