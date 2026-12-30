from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.integrations.signals import sync_completed

from .models import PersonalPreferences, PersonalWorkspace


@receiver(post_save, sender=PersonalWorkspace)
def create_preferences(sender, instance, created, **kw):
    if created:
        PersonalPreferences.objects.create(workspace=instance)


@receiver(sync_completed)
def import_after_sync(sender, connection_id, **kw):
    """After a successful sync of a PERSONAL connection: mirror events to the calendar and add tasks/routines."""
    from apps.integrations.models import IntegrationConnection

    from .automation import import_calendar_events
    from .importer import import_events

    conn = IntegrationConnection.objects.filter(pk=connection_id, workspace_type="personal").first()
    if conn is None:
        return
    ws = PersonalWorkspace.objects.filter(id=conn.workspace_id, owner_user_id=conn.owner_user_id).first()
    if ws is None:
        return
    import_events(ws)
    import_calendar_events(ws)
