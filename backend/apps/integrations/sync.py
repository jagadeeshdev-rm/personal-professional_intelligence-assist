"""Sync orchestration: locking, SyncRun bookkeeping, error classification. No content in logs."""

import logging
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .adapters import get_adapter
from .errors import PermanentProviderError, ProviderError
from .models import IntegrationConnection, SyncRun

LOCK_MINUTES = 10


def classify_failure(connection_id: int, err: ProviderError) -> None:
    """Permanent auth failures need re-consent; other permanent failures park the connection;
    transient ones (rate limits, outages) leave it active so the next reconcile retries."""
    updates = {"last_error": err.code}
    if isinstance(err, PermanentProviderError):
        updates["status"] = "needs_reauth" if err.needs_reauth else "error"
    IntegrationConnection.objects.filter(pk=connection_id).exclude(status="revoked").update(**updates)

log = logging.getLogger(__name__)


def run_sync(connection_id: int, kind: str):
    """kind: 'initial' | 'incremental'. Returns the SyncRun, or None if skipped (revoked, inactive, locked)."""
    now = timezone.now()
    claimed = (
        IntegrationConnection.objects.filter(pk=connection_id, status="active")
        .exclude(encrypted_tokens="")
        .filter(Q(lock_until__isnull=True) | Q(lock_until__lt=now))
        .update(lock_until=now + timedelta(minutes=LOCK_MINUTES))
    )
    if not claimed:
        return None
    conn = IntegrationConnection.objects.get(pk=connection_id)
    run = SyncRun.objects.create(connection=conn, kind=kind)
    try:
        adapter = get_adapter(conn.provider)
        counts = adapter.sync_initial(conn.id) if kind == "initial" else adapter.sync_changes(conn.id)
    except ProviderError as err:
        classify_failure(conn.id, err)
        run.status, run.error_code, run.transient = "failed", err.code, err.transient
    else:
        run.status = "ok"
        run.items_created, run.items_updated, run.items_deleted = (
            counts["created"], counts["updated"], counts["deleted"])
        IntegrationConnection.objects.filter(pk=conn.id).exclude(status="revoked").update(
            last_sync_at=timezone.now(), last_error="")
        try:
            from .signals import sync_completed

            sync_completed.send(sender=run_sync, connection_id=conn.id)
        except Exception:  # noqa: BLE001 - a failing receiver must never fail or lose the sync itself
            log.exception("post-sync hook failed for connection %s", conn.id)
    finally:
        IntegrationConnection.objects.filter(pk=conn.id).update(lock_until=None)
    run.completed_at = timezone.now()
    run.save()
    return run
