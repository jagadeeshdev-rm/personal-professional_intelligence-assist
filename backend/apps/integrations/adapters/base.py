import hashlib
import json
import logging
import time
from datetime import UTC, datetime

from django.utils import timezone

from ..errors import PermanentProviderError
from ..models import IntegrationConnection, SourceItem

log = logging.getLogger(__name__)


class Gone(Exception):
    """Provider says the sync cursor expired (HTTP 410/404): restart with a full sync."""


def new_counts() -> dict:
    return {"created": 0, "updated": 0, "deleted": 0}


def upsert_item(conn: IntegrationConnection, provider_item_id: str, source_type: str, **fields) -> str:
    """Idempotent write keyed on (connection, provider_item_id). Returns created|updated|unchanged."""
    digest = hashlib.sha256(
        json.dumps({k: str(v) for k, v in sorted(fields.items())}, sort_keys=True).encode()
    ).hexdigest()
    item = SourceItem.objects.filter(connection=conn, provider_item_id=provider_item_id).first()
    if item is None:
        SourceItem.objects.create(
            connection=conn, provider_item_id=provider_item_id, source_type=source_type,
            workspace_type=conn.workspace_type, workspace_id=conn.workspace_id,
            source_hash=digest, status="active", **fields,
        )
        return "created"
    if item.source_hash == digest and item.status == "active":
        return "unchanged"
    for k, v in fields.items():
        setattr(item, k, v)
    item.source_hash, item.status = digest, "active"
    item.save()
    return "updated"


def mark_deleted(conn, provider_item_id) -> int:
    return SourceItem.objects.filter(
        connection=conn, provider_item_id=provider_item_id, status="active"
    ).update(status="deleted", updated_at=timezone.now())


def tally(counts: dict, result: str) -> None:
    if result in counts:
        counts[result] += 1


class ProviderAdapter:
    provider = ""

    # ---- OAuth ----
    def begin_authorization(self, state: str, services: list[str]) -> str:
        raise NotImplementedError

    def complete_authorization(self, code: str, services: list[str]) -> dict:
        """-> {tokens, account_id, email, scopes}"""
        raise NotImplementedError

    def refresh(self, tokens: dict, conn: IntegrationConnection) -> dict:
        raise NotImplementedError

    def revoke(self, tokens: dict) -> None:
        """Provider-side revocation where supported. Default: none."""

    # ---- Sync ----
    def sync_initial(self, connection_id: int) -> dict:
        raise NotImplementedError

    def sync_changes(self, connection_id: int, cursor=None) -> dict:
        raise NotImplementedError

    def start_watch(self, connection_id: int) -> None:
        raise NotImplementedError

    # ---- Writes (read-only scopes in Phase 3; scheduling automation comes later) ----
    def create_calendar_event(self, connection_id: int, event: dict):
        raise NotImplementedError("calendar writes are not enabled: read-only scopes")

    def update_calendar_event(self, connection_id: int, event_id: str, event: dict):
        raise NotImplementedError("calendar writes are not enabled: read-only scopes")

    # ---- Shared ----
    def load(self, connection_id: int) -> IntegrationConnection:
        return IntegrationConnection.objects.get(pk=connection_id, provider=self.provider)

    def access_token(self, conn: IntegrationConnection, margin: int = 60, force: bool = False) -> str:
        tokens = conn.get_tokens()
        if not tokens:
            raise PermanentProviderError("unauthorized")
        if force or tokens.get("expires_at", 0) - margin < time.time():
            fresh = self.refresh(tokens, conn)
            if not fresh.get("refresh_token"):
                fresh["refresh_token"] = tokens.get("refresh_token")  # provider did not rotate
            tokens = fresh
            conn.set_tokens(tokens)
            conn.save(update_fields=["encrypted_tokens"])
        return tokens["access_token"]

    def disconnect(self, connection_id: int, delete_data: bool = False) -> None:
        conn = self.load(connection_id)
        try:
            self.revoke(conn.get_tokens())
        except Exception:  # noqa: BLE001 - provider failure must never keep credentials alive
            log.warning("provider revoke failed for connection %s", conn.pk)
        conn.status = "revoked"
        conn.encrypted_tokens = ""
        conn.watch_state, conn.cursors, conn.watch_expiry, conn.lock_until = {}, {}, None, None
        conn.save()
        if delete_data:
            conn.items.all().delete()

    def health_check(self, connection_id: int) -> dict:
        conn = self.load(connection_id)
        exp = conn.get_tokens().get("expires_at")
        return {
            "status": conn.status,
            "token_expires_at": datetime.fromtimestamp(exp, UTC).isoformat() if exp else None,
            "last_sync_at": conn.last_sync_at.isoformat() if conn.last_sync_at else None,
            "last_error": conn.last_error,
        }

    def save_cursors(self, conn: IntegrationConnection) -> None:
        IntegrationConnection.objects.filter(pk=conn.pk).update(cursors=conn.cursors)
