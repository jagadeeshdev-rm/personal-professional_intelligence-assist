from django.db.models import Q
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasOrgPermission

from .models import Department, OrganizationMembership, Role
from .services import InviteError, accept_invite, create_invite


class InviteCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role_id = serializers.IntegerField()
    department_id = serializers.IntegerField(required=False, allow_null=True)


class AcceptSerializer(serializers.Serializer):
    token = serializers.CharField()


class MembershipSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    email = serializers.EmailField(source="user.email")
    full_name = serializers.CharField(source="user.full_name")
    role = serializers.CharField(source="role.key")
    department = serializers.CharField(source="department.name", default=None)
    status = serializers.CharField()


class InviteCreateView(APIView):
    permission_classes = [HasOrgPermission("org.invite")]
    serializer_class = InviteCreateSerializer

    def post(self, request):
        ctx = request.workspace_ctx
        s = InviteCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        # org-scoped lookups: system roles or this org's roles only
        role = Role.objects.filter(
            Q(organization__isnull=True) | Q(organization_id=ctx.organization_id), id=d["role_id"]
        ).first()
        if role is None:
            raise serializers.ValidationError({"role_id": "Unknown role."})
        dept = None
        if d.get("department_id"):
            dept = Department.objects.filter(
                id=d["department_id"], organization_id=ctx.organization_id
            ).first()
            if dept is None:
                raise serializers.ValidationError({"department_id": "Unknown department."})
        inv = create_invite(
            ctx=ctx, actor=request.user, email=d["email"], role=role, department=dept
        )
        return Response(
            {"id": inv.id, "email": inv.email, "expires_at": inv.expires_at}, status=201
        )


class InviteAcceptView(APIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AcceptSerializer

    def post(self, request):
        s = AcceptSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if request.user.account_type == "personal":
            return Response(
                {"detail": "Personal accounts cannot join an organization."}, status=400
            )
        try:
            accept_invite(user=request.user, raw_token=s.validated_data["token"])
        except InviteError:
            return Response({"detail": "Invalid or expired invitation."}, status=400)
        return Response({"accepted": True})


class MembershipListView(APIView):
    permission_classes = [HasOrgPermission("org.view_members")]
    serializer_class = MembershipSerializer

    def get(self, request):
        qs = OrganizationMembership.objects.select_related("user", "role", "department").filter(
            organization_id=request.workspace_ctx.organization_id  # scope filter in the query
        )
        return Response(MembershipSerializer(qs, many=True).data)
