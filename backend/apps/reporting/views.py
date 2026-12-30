import csv
import io

from django.http import Http404, HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasOrgPermission
from apps.access_control.scope import scope_for
from apps.audit.services import record
from apps.organizations.models import OrganizationMembership

from . import reports

OWN = HasOrgPermission("professional.view_own")
REPORTS = HasOrgPermission("professional.view_reports")


class ReportBase(APIView):
    perm = REPORTS

    def get_permissions(self):
        return [self.perm()]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.ctx = request.workspace_ctx
        self.scope = scope_for(self.ctx)


class TeamView(ReportBase):
    def get(self, request):
        return Response(reports.team_report(self.ctx, self.scope))


class ProjectView(ReportBase):
    def get(self, request, pk):
        project = self.scope.visible_projects().filter(pk=pk).first()
        if project is None:
            raise Http404
        record(actor=request.user, action="report.project.viewed", ctx=self.ctx, object_ref=f"project:{project.id}")
        return Response(reports.project_report(self.ctx, self.scope, project))


class MemberView(ReportBase):
    perm = OWN

    def get(self, request, membership_id):
        own = membership_id == self.ctx.membership_id
        if not own and "professional.view_reports" not in self.ctx.permission_keys:
            return Response({"detail": "Missing permission: professional.view_reports"}, status=403)
        if not own and membership_id not in self.scope.visible_member_ids():
            raise Http404
        m = (OrganizationMembership.objects.select_related("user", "role", "department")
             .filter(id=membership_id, organization_id=self.ctx.organization_id).first())
        if m is None:
            raise Http404
        if not own:
            record(actor=request.user, action="report.member.viewed", ctx=self.ctx, object_ref=f"membership:{m.id}")
        return Response(reports.member_report(self.ctx, self.scope, m))


class InsightsView(ReportBase):
    def get(self, request):
        return Response(reports.insights(self.ctx, self.scope))


class WeeklyView(ReportBase):
    perm = OWN

    def get(self, request):
        return Response(reports.weekly(self.ctx, self.scope))


def _safe(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # neutralize spreadsheet formulas


class TeamExportView(ReportBase):
    def get(self, request):
        tasks = self.scope.visible_tasks().select_related("project", "assignee__user").order_by("id")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["task_id", "project", "title", "assignee", "status", "due_at", "original_due_at", "estimate_minutes"])
        for t in tasks:
            w.writerow([t.id, _safe(t.project.name), _safe(t.title), _safe(reports._name(t.assignee) if t.assignee else ""),
                        t.status, t.due_at or "", t.original_due_at or "", t.estimate_minutes or ""])
        record(actor=request.user, action="report.export", ctx=self.ctx, metadata={"rows": tasks.count()})
        r = HttpResponse(buf.getvalue(), content_type="text/csv")
        r["Content-Disposition"] = 'attachment; filename="team-tasks.csv"'
        return r
