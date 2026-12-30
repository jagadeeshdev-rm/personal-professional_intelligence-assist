import logging
import time
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .adapters import get_adapter
from .errors import ProviderError
from .models import IntegrationConnection
from .sync import classify_failure, run_sync

log = logging.getLogger(__name__)


def _result(run) -> dict:
    if run is None:
        return {"status": "skipped", "created": 0, "updated": 0, "deleted": 0}
    return {"status": run.status, "created": run.items_created, "updated": run.items_updated,
            "deleted": run.items_deleted, "error": run.error_code or None}


def _maybe_watch(connection_id):
    if not settings.WEBHOOKS_ENABLED:
        return
    conn = IntegrationConnection.objects.filter(pk=connection_id, status="active").first()
    if conn and not conn.watch_expiry:  # polling works first; push is an optimization on top
        try:
            get_adapter(conn.provider).start_watch(conn.id)
        except ProviderError as e:
            log.warning("watch registration failed for %s: %s", conn.id, e.code)


@shared_task(name="integrations.hello_world")
def hello_world():
    return "hello from celery"


@shared_task(name="integrations.sync_initial")
def sync_initial(connection_id):
    res = _result(run_sync(connection_id, "initial"))
    if res["status"] == "ok":
        _maybe_watch(connection_id)
    return res


@shared_task(name="integrations.sync_changes")
def sync_changes(connection_id):
    conn = IntegrationConnection.objects.filter(pk=connection_id).first()
    if conn is None:
        return _result(None)
    kind = "incremental" if conn.cursors else "initial"
    return _result(run_sync(connection_id, kind))


@shared_task(name="integrations.refresh_tokens")
def refresh_tokens():
    """Proactively refresh tokens expiring within 10 minutes so syncs never start with a stale token."""
    n = 0
    for conn in IntegrationConnection.objects.filter(status="active").exclude(encrypted_tokens=""):
        exp = conn.get_tokens().get("expires_at", 0)
        if exp - time.time() > 600:
            continue
        try:
            get_adapter(conn.provider).access_token(conn, margin=600)
            n += 1
        except ProviderError as e:
            classify_failure(conn.id, e)
    return {"refreshed": n}


@shared_task(name="integrations.reconcile")
def reconcile():
    """Safety net for missed webhooks: poll every active connection."""
    ids = list(IntegrationConnection.objects.filter(status="active").exclude(encrypted_tokens="")
               .values_list("id", flat=True))
    for cid in ids:
        sync_changes.delay(cid)
    return {"enqueued": len(ids)}


@shared_task(name="integrations.renew_watches")
def renew_watches():
    if not settings.WEBHOOKS_ENABLED:
        return {"renewed": 0}
    soon = timezone.now() + timedelta(hours=24)
    n = 0
    qs = IntegrationConnection.objects.filter(status="active", watch_expiry__isnull=False, watch_expiry__lt=soon)
    for conn in qs:
        try:
            get_adapter(conn.provider).start_watch(conn.id)
            n += 1
        except ProviderError as e:
            log.warning("watch renewal failed for %s: %s", conn.id, e.code)
    return {"renewed": n}
