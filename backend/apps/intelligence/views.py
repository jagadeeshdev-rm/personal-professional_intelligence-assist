from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import IsPersonalOwner
from apps.audit.services import record
from apps.workspaces.context import resolve_context

from .briefing import make_briefing
from .context import with_tools
from .models import ActionProposal, AutomationRule
from .tools import ToolError, execute_proposal

STATUS = {"not_pending": 409, "tool_not_allowed": 403, "workspace_mismatch": 404}


class HasWorkspace(BasePermission):
    """Any selected dashboard (personal or professional), re-authorized now."""

    def has_permission(self, request, view):
        ctx = resolve_context(request) if request.user and request.user.is_authenticated else None
        if ctx is None:
            return False
        request.workspace_ctx = with_tools(ctx)
        return True


class ProposalSerializer(serializers.ModelSerializer):
    source = serializers.SerializerMethodField()

    class Meta:
        model = ActionProposal
        fields = ["id", "proposal_type", "policy_class", "approval_state", "payload", "confidence", "explanation",
                  "evidence", "source", "created_at", "decided_at", "decided_by_policy", "decision_reason",
                  "created_object_type", "created_object_id"]

    def get_source(self, p):
        s = p.source_item
        return {"id": s.id, "title": s.title, "sender": s.sender} if s else None


def scoped(ctx):
    qs = ActionProposal.objects.filter(workspace_type=ctx.workspace_type.value, workspace_id=ctx.workspace_id)
    if ctx.workspace_type.value == "personal":
        return qs.filter(owner_user_id=ctx.owner_user_id)
    return qs.filter(membership_id=ctx.membership_id)  # not even managers see a member's proposals


class ProposalList(APIView):
    permission_classes = [HasWorkspace]

    def get(self, request):
        qs = scoped(request.workspace_ctx).select_related("source_item")
        if st := request.query_params.get("status"):
            qs = qs.filter(approval_state=st)
        return Response(ProposalSerializer(qs[:100], many=True).data)


class _Decide(APIView):
    permission_classes = [HasWorkspace]

    def proposal(self, request, pk):
        return get_object_or_404(scoped(request.workspace_ctx).select_related("source_item"), pk=pk)


class ProposalApprove(_Decide):
    def post(self, request, pk):
        ctx, p = request.workspace_ctx, self.proposal(request, pk)
        project_id = request.data.get("project_id") if isinstance(request.data, dict) else None  # the only input read
        if project_id is not None and not isinstance(project_id, int):
            return Response({"code": "invalid_project"}, status=400)
        try:
            execute_proposal(ctx, p, actor=request.user, project_id=project_id)
        except ToolError as e:
            return Response({"code": e.code}, status=STATUS.get(e.code, 400))
        record(actor=request.user, action="ai.proposal.approved", ctx=ctx, object_ref=f"proposal:{p.id}",
               metadata={"tool": p.payload.get("tool", "")})
        p.refresh_from_db()
        return Response(ProposalSerializer(p).data)


class ProposalReject(_Decide):
    def post(self, request, pk):
        ctx, p = request.workspace_ctx, self.proposal(request, pk)
        if p.approval_state != "pending":
            return Response({"code": "not_pending"}, status=409)
        reason = str(request.data.get("reason", ""))[:500] if isinstance(request.data, dict) else ""
        p.approval_state, p.decided_by, p.decided_at, p.decision_reason = "rejected", request.user, timezone.now(), reason
        p.save()
        record(actor=request.user, action="ai.proposal.rejected", ctx=ctx, object_ref=f"proposal:{p.id}")
        return Response(ProposalSerializer(p).data)


class AISettings(APIView):
    permission_classes = [IsPersonalOwner]

    def _rule(self, ctx):
        return AutomationRule.objects.filter(workspace_type="personal", workspace_id=ctx.workspace_id,
                                             owner_user_id=ctx.owner_user_id, key="auto_create_tasks").first()

    def get(self, request):
        r = self._rule(request.workspace_ctx)
        return Response({"auto_create_tasks": bool(r and r.enabled)})

    def put(self, request):
        ctx = request.workspace_ctx
        on = request.data.get("auto_create_tasks")
        if not isinstance(on, bool):
            return Response({"code": "invalid"}, status=400)
        AutomationRule.objects.update_or_create(
            workspace_type="personal", workspace_id=ctx.workspace_id, owner_user_id=ctx.owner_user_id,
            key="auto_create_tasks", defaults={"enabled": on})
        record(actor=request.user, action="ai.rule.changed", ctx=ctx, metadata={"rule": "auto_create_tasks", "enabled": on})
        return Response({"auto_create_tasks": on})


class Briefing(APIView):
    permission_classes = [IsAuthenticated, HasWorkspace]

    def get(self, request):
        return Response(make_briefing(request.workspace_ctx))
