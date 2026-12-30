from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasAnyWorkspace

from .models import Notification


def _scoped(request):
    ctx = request.workspace_ctx
    return Notification.objects.filter(workspace_type=ctx.workspace_type.value, workspace_id=ctx.workspace_id,
                                       recipient=request.user)


def _row(n):
    return {"id": n.id, "type": n.type, "title": n.title, "body": n.body, "object_ref": n.object_ref,
            "read": n.read_at is not None, "created_at": n.created_at}


class NotificationList(APIView):
    permission_classes = [HasAnyWorkspace]

    def get(self, request):
        qs = _scoped(request)
        return Response({"unread": qs.filter(read_at__isnull=True).count(), "results": [_row(n) for n in qs[:100]]})


class MarkRead(APIView):
    permission_classes = [HasAnyWorkspace]

    def post(self, request, pk):
        n = get_object_or_404(_scoped(request), pk=pk)
        if n.read_at is None:
            n.read_at = timezone.now()
            n.save(update_fields=["read_at"])
        return Response(_row(n))


class MarkAllRead(APIView):
    permission_classes = [HasAnyWorkspace]

    def post(self, request):
        _scoped(request).filter(read_at__isnull=True).update(read_at=timezone.now())
        return Response({"ok": True})


class Tick(APIView):
    """The open app calls this every minute so reminders arrive on time even without a background worker.
    Only the caller's own personal workspace is evaluated; dedupe keys make repeats harmless."""

    permission_classes = [HasAnyWorkspace]

    def post(self, request):
        ctx = request.workspace_ctx
        fired = 0
        if ctx.workspace_type.value == "personal":
            from .services import fire_due_reminders, fire_task_and_routine_alerts

            now = timezone.now()
            fired = fire_due_reminders(now, ctx.workspace_id) + fire_task_and_routine_alerts(now, ctx.workspace_id)
        return Response({"fired": fired})
