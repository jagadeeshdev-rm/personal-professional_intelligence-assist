from celery import shared_task
from django.utils import timezone

from apps.access_control.scope import scope_for
from apps.notifications.services import notify
from apps.organizations.models import OrganizationMembership
from apps.workspaces.context import WorkspaceContext

from . import reports


@shared_task(name="reporting.weekly_summaries")
def weekly_summaries():
    """Once per ISO week per member: a short, scope-bound summary of professional work (in-app only)."""
    now = timezone.now()
    iso = now.isocalendar()
    sent = 0
    ms = (OrganizationMembership.objects.select_related("user", "role", "organization")
          .filter(status="active", organization__status="active", role__permissions__key="professional.view_own")
          .distinct())
    for m in ms:
        ctx = WorkspaceContext.for_professional(m.user, m)
        s = reports.weekly(ctx, scope_for(ctx), now)
        n = notify(workspace_type="professional", workspace_id=m.organization_id, recipient=m.user,
                   type="weekly_summary", title="Your weekly work summary", body=reports.weekly_text(s),
                   dedupe_key=f"weekly:{iso.year}-W{iso.week}")
        sent += 1 if n else 0
    return {"sent": sent}
