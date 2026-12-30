from celery import shared_task
from django.core.mail import send_mail
from django.utils import timezone

from .models import Notification
from .services import (
    EMAIL_TYPES,
    fire_due_reminders,
    fire_task_and_routine_alerts,
    send_daily_summaries,
)


@shared_task(name="notifications.fire_reminders")
def fire_reminders():
    now = timezone.now()
    return {"fired": fire_due_reminders(now) + fire_task_and_routine_alerts(now)}


@shared_task(name="notifications.daily_summaries")
def daily_summaries():
    return {"sent": send_daily_summaries(timezone.now())}


@shared_task(name="notifications.deliver_email")
def deliver_email(notification_id):
    """Email only professional approval notifications, once. Personal content is never emailed."""
    n = Notification.objects.select_related("recipient").filter(pk=notification_id).first()
    if n is None or n.workspace_type != "professional" or n.type not in EMAIL_TYPES or n.emailed_at:
        return {"status": "skipped"}
    send_mail(n.title, n.body or "Open the app to review.", None, [n.recipient.email])
    n.emailed_at = timezone.now()
    n.save(update_fields=["emailed_at"])
    return {"status": "sent"}
