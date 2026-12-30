from django.db import transaction
from django.http import Http404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasOrgPermission
from apps.access_control.scope import reporting_line_ids, scope_for
from apps.audit.services import record
from apps.organizations.models import (
    Department,
    OrganizationMembership,
    ReportingRelationship,
)

from .models import Milestone, Project, ProjectMember, Team

OWN = HasOrgPermission("professional.view_own")
MANAGE_P = HasOrgPermission("professional.manage_projects")
CONFIG = HasOrgPermission("org.configure")
VIEW_MEMBERS = HasOrgPermission("org.view_members")


class ProjectCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    team_id = serializers.IntegerField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    allow_self_completion = serializers.BooleanField(required=False, default=False)
    require_evidence = serializers.BooleanField(required=False, default=False)


class MemberAddSerializer(serializers.Serializer):
    membership_id = serializers.IntegerField()
    project_role = serializers.ChoiceField(choices=["lead", "member"], default="member")


class MilestoneSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    target_date = serializers.DateField(required=False, allow_null=True)


class MilestoneStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["open", "at_risk", "done"])


class NameSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    parent_id = serializers.IntegerField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)


class RelationshipSerializer(serializers.Serializer):
    manager_membership_id = serializers.IntegerField()
    subordinate_membership_id = serializers.IntegerField()


def project_dict(p: Project, detail=False):
    d = {
        "id": p.id,
        "name": p.name,
        "status": p.status,
        "owner": {"membership_id": p.owner_membership_id},
        "allow_self_completion": p.allow_self_completion,
        "require_evidence": p.require_evidence,
    }
    if detail:
        d["members"] = [
            {
                "membership_id": m.membership_id,
                "name": m.membership.user.full_name or m.membership.user.email,
                "project_role": m.project_role,
            }
            for m in p.members.select_related("membership__user")
        ]
        d["milestones"] = [milestone_dict(m) for m in p.milestones.all()]
    return d


def milestone_dict(m: Milestone):
    return {"id": m.id, "title": m.title, "target_date": m.target_date, "status": m.status}


class Base(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.ctx = request.workspace_ctx
        self.scope = scope_for(self.ctx)

    def project(self, pk):
        p = self.scope.visible_projects().filter(pk=pk).first()
        if p is None:
            raise Http404
        return p

    def can_coordinate(self, p: Project) -> bool:
        return (
            self.scope.org_wide
            or p.owner_membership_id == self.ctx.membership_id
            or p.id in self.scope.led_project_ids
        )


class ProjectListCreateView(Base):
    def get_permissions(self):
        return [(MANAGE_P if self.request.method == "POST" else OWN)()]

    def get(self, request):
        return Response([project_dict(p) for p in self.scope.visible_projects().order_by("id")])

    @transaction.atomic
    def post(self, request):
        s = ProjectCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        team = dept = None
        if d.get("team_id"):
            team = Team.objects.filter(
                id=d["team_id"], organization_id=self.ctx.organization_id
            ).first()
            if team is None:
                return Response({"detail": "Unknown team."}, status=400)
        if d.get("department_id"):
            dept = Department.objects.filter(
                id=d["department_id"], organization_id=self.ctx.organization_id
            ).first()
            if dept is None:
                return Response({"detail": "Unknown department."}, status=400)
        p = Project.objects.create(
            organization_id=self.ctx.organization_id,
            name=d["name"],
            owner_membership_id=self.ctx.membership_id,
            team=team,
            department=dept,
            allow_self_completion=d["allow_self_completion"],
            require_evidence=d["require_evidence"],
        )
        ProjectMember.objects.create(
            project=p, membership_id=self.ctx.membership_id, project_role="lead"
        )
        return Response(project_dict(p, True), status=201)


class ProjectDetailView(Base):
    def get_permissions(self):
        return [OWN()]

    def get(self, request, pk):
        return Response(project_dict(self.project(pk), True))


class ProjectMembersView(Base):
    def get_permissions(self):
        return [(MANAGE_P if self.request.method == "POST" else OWN)()]

    def get(self, request, pk):
        return Response(project_dict(self.project(pk), True)["members"])

    def post(self, request, pk):
        p = self.project(pk)
        if not self.can_coordinate(p):
            return Response(
                {"detail": "Only the project owner or a lead can manage members."}, status=403
            )
        s = MemberAddSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        m = OrganizationMembership.objects.filter(
            id=s.validated_data["membership_id"],
            organization_id=self.ctx.organization_id,
            status="active",
        ).first()
        if m is None:
            return Response({"detail": "Unknown member."}, status=400)
        pm, _ = ProjectMember.objects.update_or_create(
            project=p, membership=m, defaults={"project_role": s.validated_data["project_role"]}
        )
        record(
            actor=request.user,
            action="project.member.set",
            ctx=self.ctx,
            object_ref=f"project:{p.id}",
            metadata={"membership_id": m.id, "project_role": pm.project_role},
        )
        return Response({"membership_id": m.id, "project_role": pm.project_role}, status=201)


class MilestonesView(Base):
    def get_permissions(self):
        return [(MANAGE_P if self.request.method == "POST" else OWN)()]

    def get(self, request, pk):
        return Response([milestone_dict(m) for m in self.project(pk).milestones.all()])

    def post(self, request, pk):
        p = self.project(pk)
        if not self.can_coordinate(p):
            return Response(
                {"detail": "Only the project owner or a lead can add milestones."}, status=403
            )
        s = MilestoneSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(
            milestone_dict(Milestone.objects.create(project=p, **s.validated_data)), status=201
        )


class MilestoneDetailView(Base):
    def get_permissions(self):
        return [MANAGE_P()]

    def patch(self, request, pk):
        m = Milestone.objects.filter(pk=pk, project__in=self.scope.visible_projects()).first()
        if m is None or not self.can_coordinate(m.project):
            raise Http404
        s = MilestoneStatusSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        m.status = s.validated_data["status"]
        m.save()
        return Response(milestone_dict(m))


# ---------------- organization structure ----------------
class DepartmentsView(Base):
    def get_permissions(self):
        return [(CONFIG if self.request.method == "POST" else OWN)()]

    def get(self, request):
        qs = Department.objects.filter(organization_id=self.ctx.organization_id).order_by("name")
        return Response([{"id": d.id, "name": d.name, "parent_id": d.parent_id} for d in qs])

    def post(self, request):
        s = NameSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        parent = None
        if s.validated_data.get("parent_id"):
            parent = Department.objects.filter(
                id=s.validated_data["parent_id"], organization_id=self.ctx.organization_id
            ).first()
            if parent is None:
                return Response({"detail": "Unknown parent department."}, status=400)
        if Department.objects.filter(
            organization_id=self.ctx.organization_id, name=s.validated_data["name"]
        ).exists():
            return Response({"detail": "Department already exists."}, status=400)
        d = Department.objects.create(
            organization_id=self.ctx.organization_id, name=s.validated_data["name"], parent=parent
        )
        record(
            actor=request.user,
            action="org.department.created",
            ctx=self.ctx,
            object_ref=f"department:{d.id}",
        )
        return Response({"id": d.id, "name": d.name, "parent_id": d.parent_id}, status=201)


class TeamsView(Base):
    def get_permissions(self):
        return [(CONFIG if self.request.method == "POST" else OWN)()]

    def get(self, request):
        qs = Team.objects.filter(organization_id=self.ctx.organization_id).order_by("name")
        return Response(
            [{"id": t.id, "name": t.name, "department_id": t.department_id} for t in qs]
        )

    def post(self, request):
        s = NameSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        dept = None
        if s.validated_data.get("department_id"):
            dept = Department.objects.filter(
                id=s.validated_data["department_id"], organization_id=self.ctx.organization_id
            ).first()
            if dept is None:
                return Response({"detail": "Unknown department."}, status=400)
        if Team.objects.filter(
            organization_id=self.ctx.organization_id, name=s.validated_data["name"]
        ).exists():
            return Response({"detail": "Team already exists."}, status=400)
        t = Team.objects.create(
            organization_id=self.ctx.organization_id, name=s.validated_data["name"], department=dept
        )
        record(
            actor=request.user, action="org.team.created", ctx=self.ctx, object_ref=f"team:{t.id}"
        )
        return Response({"id": t.id, "name": t.name, "department_id": t.department_id}, status=201)


class ReportingRelationshipsView(Base):
    def get_permissions(self):
        return [(CONFIG if self.request.method == "POST" else VIEW_MEMBERS)()]

    def get(self, request):
        qs = ReportingRelationship.objects.filter(manager__organization_id=self.ctx.organization_id)
        return Response(
            [
                {
                    "id": r.id,
                    "manager_membership_id": r.manager_id,
                    "subordinate_membership_id": r.subordinate_id,
                    "valid_from": r.valid_from,
                    "valid_to": r.valid_to,
                }
                for r in qs
            ]
        )

    def post(self, request):
        from django.core.exceptions import ValidationError
        from django.utils import timezone

        s = RelationshipSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        base = OrganizationMembership.objects.filter(
            organization_id=self.ctx.organization_id, status="active"
        )
        mgr = base.filter(id=s.validated_data["manager_membership_id"]).first()
        sub = base.filter(id=s.validated_data["subordinate_membership_id"]).first()
        if mgr is None or sub is None:
            return Response(
                {"detail": "Both members must be active in your organization."}, status=400
            )
        if mgr.id in reporting_line_ids(sub.id, self.ctx.organization_id):
            return Response({"detail": "That would create a reporting cycle."}, status=400)
        try:
            rel = ReportingRelationship.objects.create(
                manager=mgr, subordinate=sub, valid_from=timezone.now()
            )
        except ValidationError as e:
            return Response({"detail": e.messages}, status=400)
        record(
            actor=request.user,
            action="org.reporting.created",
            ctx=self.ctx,
            object_ref=f"relationship:{rel.id}",
            metadata={"manager": mgr.id, "subordinate": sub.id},
        )
        return Response({"id": rel.id}, status=201)
