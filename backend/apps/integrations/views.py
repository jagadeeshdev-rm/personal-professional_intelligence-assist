import logging
import secrets
import threading
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access_control.permissions import HasOrgPermission, IsPersonalOwner
from apps.workspaces.context import resolve_context

from . import tasks
from .adapters import get_adapter
from .errors import ProviderError
from .models import IntegrationConnection

log = logging.getLogger(__name__)
PROVIDERS = {"google", "microsoft"}
SERVICES = {"calendar", "mail"}
STATE_SALT, NONCE_KEY = "oauth-state", "oauth_nonces"


def _sync_in_background(ids, close_db=False):
    from django.db import connection as db

    try:
        for i in ids:
            try:
                tasks.sync_changes(i)
            except Exception:  # noqa: BLE001 - one bad connection must not stop the others
                log.exception("auto-sync failed for connection %s", i)
    finally:
        if close_db:  # only the worker thread owns (and must release) its own connection
            db.close()


def enqueue(task, *args):
    """Queue after commit; a broker outage must never break the request (reconcile catches up)."""

    def _go():
        try:
            task.delay(*args)
        except Exception:  # noqa: BLE001
            log.warning("could not enqueue %s", task.name)

    transaction.on_commit(_go)


def _configured(provider) -> bool:
    return bool(settings.GOOGLE_CLIENT_ID if provider == "google" else settings.MS_CLIENT_ID)


class ConnectionSerializer(serializers.ModelSerializer):
    services = serializers.SerializerMethodField()

    class Meta:
        model = IntegrationConnection
        # explicit allowlist: tokens, cursors, watch state never leave the server
        fields = ["id", "provider", "account_email", "status", "last_sync_at", "last_error", "services",
                  "created_at"]

    def get_services(self, obj):
        s = set(obj.scopes)
        out = []
        if "https://www.googleapis.com/auth/calendar.readonly" in s or "Calendars.Read" in s:
            out.append("calendar")
        if "https://www.googleapis.com/auth/gmail.readonly" in s or "Mail.Read" in s:
            out.append("mail")
        return out


class _ConnBase(APIView):
    kind = ""

    def scoped(self, request):
        ctx = request.workspace_ctx
        qs = IntegrationConnection.objects.filter(workspace_type=ctx.workspace_type.value,
                                                  workspace_id=ctx.workspace_id)
        if self.kind == "professional":
            return qs.filter(membership_id=ctx.membership_id)
        return qs.filter(owner_user_id=ctx.owner_user_id)


def _make_views(kind, perm):
    class List(_ConnBase):
        permission_classes = [perm]

        def get(self, request):
            qs = self.scoped(request).exclude(status="revoked").order_by("id")
            return Response(ConnectionSerializer(qs, many=True).data)

    class Detail(_ConnBase):
        permission_classes = [perm]

        def delete(self, request, pk):
            conn = get_object_or_404(self.scoped(request), pk=pk)
            delete_data = request.query_params.get("delete_data", "").lower() == "true"
            get_adapter(conn.provider).disconnect(conn.id, delete_data=delete_data)
            return Response(status=204)

    class SyncAll(_ConnBase):
        """Called by the open app every few minutes: syncs this caller's stale connections in the background,
        so data stays fresh without clicking Sync. Each run still takes the per-connection DB lock."""

        permission_classes = [perm]

        def post(self, request):
            cutoff = timezone.now() - timedelta(seconds=settings.AUTOSYNC_MIN_SECONDS)
            ids = list(self.scoped(request).filter(status="active").filter(
                Q(last_sync_at__isnull=True) | Q(last_sync_at__lt=cutoff)).values_list("id", flat=True))
            if settings.AUTOSYNC_THREADED:
                threading.Thread(target=_sync_in_background, args=(ids, True), daemon=True).start()
            else:
                _sync_in_background(ids)
            return Response({"started": len(ids)}, status=202)

    class Sync(_ConnBase):
        permission_classes = [perm]

        def post(self, request, pk):
            conn = get_object_or_404(self.scoped(request).filter(status="active"), pk=pk)
            enqueue(tasks.sync_changes, conn.id)
            return Response({"queued": True}, status=202)

    class Start(_ConnBase):
        permission_classes = [perm]

        def post(self, request, provider):
            if provider not in PROVIDERS:
                return Response({"code": "unknown_provider"}, status=404)
            # Only `services` is read from the body. Redirect URI and scopes are server-owned.
            services = request.data.get("services") or ["calendar"]
            if not isinstance(services, list) or not services or not set(services) <= SERVICES:
                return Response({"code": "invalid_services", "detail": "services must be calendar and/or mail."},
                                status=400)
            if not _configured(provider):
                return Response({"code": "provider_not_configured"}, status=503)
            nonce = secrets.token_urlsafe(24)
            nonces = request.session.get(NONCE_KEY, [])[-9:] + [nonce]
            request.session[NONCE_KEY] = nonces
            state = signing.dumps(
                {"n": nonce, "p": provider, "k": kind, "u": request.user.id, "s": sorted(set(services))},
                salt=STATE_SALT)
            return Response({"authorization_url": get_adapter(provider).begin_authorization(
                state, sorted(set(services)))})

    return List, Detail, Sync, Start, SyncAll


PersonalList, PersonalDetail, PersonalSync, PersonalStart, PersonalSyncAll = _make_views("personal", IsPersonalOwner)
PersonalList.kind = PersonalDetail.kind = PersonalSync.kind = PersonalStart.kind = PersonalSyncAll.kind = "personal"
ProList, ProDetail, ProSync, ProStart, ProSyncAll = _make_views("professional", HasOrgPermission("professional.view_own"))
ProList.kind = ProDetail.kind = ProSync.kind = ProStart.kind = ProSyncAll.kind = "professional"


class CallbackView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, provider):
        if provider not in PROVIDERS:
            return Response({"code": "unknown_provider"}, status=404)
        raw = request.query_params.get("state", "")
        try:
            payload = signing.loads(raw, salt=STATE_SALT, max_age=settings.OAUTH_STATE_MAX_AGE)
        except signing.BadSignature:
            return Response({"code": "invalid_state"}, status=400)
        nonces = request.session.get(NONCE_KEY, [])
        if payload.get("n") not in nonces or payload.get("u") != request.user.id or payload.get("p") != provider:
            return Response({"code": "invalid_state"}, status=400)
        nonces.remove(payload["n"])  # single use
        request.session[NONCE_KEY] = nonces

        kind = payload["k"]
        ctx = resolve_context(request)  # re-derived now; the state carries no workspace ids
        if ctx is None or ctx.workspace_type.value != kind:
            return Response({"code": "workspace_changed"}, status=403)
        if kind == "professional" and "professional.view_own" not in ctx.permission_keys:
            return Response({"code": "forbidden"}, status=403)

        def back(**qs):
            from urllib.parse import urlencode

            return HttpResponseRedirect(f"{settings.FRONTEND_URL}/{kind}/connections?{urlencode(qs)}")

        if request.query_params.get("error"):
            return back(connection_error="access_denied")
        code = request.query_params.get("code")
        if not code:
            return Response({"code": "missing_code"}, status=400)
        try:
            res = get_adapter(provider).complete_authorization(code, payload.get("s") or ["calendar"])
        except ProviderError as e:
            detail = e.code.split(":", 1)[1] if ":" in e.code else ""
            return back(connection_error="exchange_failed" + (f" ({detail})" if detail else ""))

        conn = IntegrationConnection.objects.filter(
            workspace_type=kind, workspace_id=ctx.workspace_id, provider=provider,
            provider_account_id=res["account_id"]).first()
        if conn and conn.owner_user_id != ctx.actor_user_id:
            return back(connection_error="already_connected")
        tokens = res["tokens"]
        if conn is None:
            conn = IntegrationConnection(
                workspace_type=kind, workspace_id=ctx.workspace_id, owner_user_id=ctx.actor_user_id,
                membership_id=ctx.membership_id, provider=provider, provider_account_id=res["account_id"])
        elif not tokens.get("refresh_token"):
            tokens["refresh_token"] = conn.get_tokens().get("refresh_token")
        conn.account_email, conn.scopes = res["email"], res["scopes"]
        conn.status, conn.last_error = "active", ""
        conn.set_tokens(tokens)
        conn.save()
        enqueue(tasks.sync_initial, conn.id)
        return back(connected=provider)
