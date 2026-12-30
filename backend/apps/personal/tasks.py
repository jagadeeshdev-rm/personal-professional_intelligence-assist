from celery import shared_task

from .automation import refresh
from .models import PersonalWorkspace


@shared_task(name="personal.refresh_schedules")
def refresh_schedules():
    """Beat sweep: each workspace is processed on its own; nothing crosses owners."""
    n = 0
    for ws in PersonalWorkspace.objects.select_related("owner_user", "preferences"):
        refresh(ws)
        n += 1
    return {"workspaces": n}
