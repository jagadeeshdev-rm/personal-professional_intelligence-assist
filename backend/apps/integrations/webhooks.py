"""Push notifications. They carry no data we trust: a valid one only *enqueues* a poll-sync."""

import base64
import hmac
import json

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import tasks
from .models import IntegrationConnection

DEDUPE_SECONDS = 5


class _Webhook(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []

    def initial(self, request, *args, **kwargs):
        if not settings.WEBHOOKS_ENABLED:
            raise Http404
        super().initial(request, *args, **kwargs)

    @staticmethod
    def enqueue_once(conn_id):
        if cache.add(f"wh:{conn_id}", 1, DEDUPE_SECONDS):
            tasks.sync_changes.delay(conn_id)


def _eq(a, b) -> bool:
    return hmac.compare_digest(str(a or ""), str(b or ""))


class GoogleCalendarWebhook(_Webhook):
    def post(self, request):
        channel = request.headers.get("X-Goog-Channel-ID", "")
        token = request.headers.get("X-Goog-Channel-Token", "")
        conn = IntegrationConnection.objects.filter(
            provider="google", status="active", watch_state__calendar_channel_id=channel).first() if channel else None
        if conn is None or not _eq(conn.watch_state.get("calendar_token"), token):
            return Response(status=403)
        if request.headers.get("X-Goog-Resource-State") != "sync":  # "sync" is the registration handshake
            self.enqueue_once(conn.id)
        return Response(status=200)


class GmailWebhook(_Webhook):
    def post(self, request):
        if not settings.WEBHOOK_SHARED_SECRET or not _eq(request.query_params.get("token"), settings.WEBHOOK_SHARED_SECRET):
            return Response(status=403)
        try:
            data = json.loads(base64.b64decode(request.data["message"]["data"]))
            email = data["emailAddress"]
        except (KeyError, TypeError, ValueError):
            return Response(status=200)  # malformed: ack so Pub/Sub does not retry forever
        for conn in IntegrationConnection.objects.filter(provider="google", status="active", account_email=email):
            if "https://www.googleapis.com/auth/gmail.readonly" in conn.scopes:
                self.enqueue_once(conn.id)
        return Response(status=200)


class GraphWebhook(_Webhook):
    def post(self, request):
        validation = request.query_params.get("validationToken")
        if validation:
            return HttpResponse(validation, content_type="text/plain", status=200)
        notes = request.data.get("value", []) if isinstance(request.data, dict) else []
        for n in notes:
            sub, state = n.get("subscriptionId"), n.get("clientState")
            for conn in IntegrationConnection.objects.filter(provider="microsoft", status="active"):
                expected = (conn.watch_state.get("graph_subscriptions") or {}).get(sub)
                if expected and _eq(expected, state):
                    self.enqueue_once(conn.id)
        return Response(status=202)
