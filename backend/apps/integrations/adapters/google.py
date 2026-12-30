import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone

from ..errors import PermanentProviderError, TransientProviderError
from ..http import http_json
from ..models import IntegrationConnection, SourceItem
from .base import Gone, ProviderAdapter, mark_deleted, new_counts, tally, upsert_item

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GCAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
MAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SERVICE_SCOPES = {"calendar": CAL_SCOPE, "mail": MAIL_SCOPE}  # read-only only, by construction
MAX_PAGES = 50


def _form_post(url, data):
    try:
        return requests.post(url, data=data, timeout=30)
    except requests.RequestException as e:
        raise TransientProviderError("network_error") from e


class GoogleAdapter(ProviderAdapter):
    provider = "google"

    # ---------------- OAuth ----------------
    def begin_authorization(self, state, services):
        scopes = ["openid", "email"] + [SERVICE_SCOPES[s] for s in services]
        return AUTH_URL + "?" + urlencode({
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,  # never from the client
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
        })

    def complete_authorization(self, code, services):
        r = _form_post(TOKEN_URL, {
            "code": code, "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI, "grant_type": "authorization_code",
        })
        if r.status_code != 200:
            # Google's OAuth "error" is a short standard token (invalid_client, invalid_grant, ...).
            # Safe to surface: it holds no message content or secrets.
            try:
                err = str(r.json().get("error", ""))
            except ValueError:
                err = ""
            err = err if err.replace("_", "").isalnum() and len(err) <= 40 else ""
            raise PermanentProviderError(f"code_exchange_failed:{err}" if err else "code_exchange_failed")
        body = r.json()
        _, info = http_json("GET", USERINFO_URL, token=body["access_token"])
        granted = (body.get("scope") or "").split() or [SERVICE_SCOPES[s] for s in services]
        return {
            "tokens": {
                "access_token": body["access_token"], "refresh_token": body.get("refresh_token"),
                "expires_at": timezone.now().timestamp() + int(body.get("expires_in", 3600)),
            },
            "account_id": info["sub"], "email": info.get("email", ""), "scopes": granted,
        }

    def refresh(self, tokens, conn):
        rt = tokens.get("refresh_token")
        if not rt:
            raise PermanentProviderError("invalid_grant")
        r = _form_post(TOKEN_URL, {
            "grant_type": "refresh_token", "refresh_token": rt,
            "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET,
        })
        if r.status_code == 200:
            b = r.json()
            return {"access_token": b["access_token"], "refresh_token": b.get("refresh_token"),
                    "expires_at": timezone.now().timestamp() + int(b.get("expires_in", 3600))}
        try:
            err = r.json().get("error")
        except ValueError:
            err = None
        if r.status_code >= 500 or r.status_code == 429:
            raise TransientProviderError("provider_unavailable")
        raise PermanentProviderError("invalid_grant" if err == "invalid_grant" else "refresh_failed")

    def revoke(self, tokens):
        tok = tokens.get("refresh_token") or tokens.get("access_token")
        if tok:
            requests.post(REVOKE_URL, data={"token": tok}, timeout=15)

    # ---------------- Sync ----------------
    def _run(self, connection_id, full_only):
        conn = self.load(connection_id)
        token = self.access_token(conn)
        counts = new_counts()
        if CAL_SCOPE in conn.scopes:
            self._calendar(conn, token, counts, full_only)
        if MAIL_SCOPE in conn.scopes:
            self._mail(conn, token, counts, full_only)
        return counts

    def sync_initial(self, connection_id):
        return self._run(connection_id, full_only=True)

    def sync_changes(self, connection_id, cursor=None):
        return self._run(connection_id, full_only=False)

    # ---- calendar ----
    def _calendar(self, conn, token, counts, full_only):
        cursor = None if full_only else conn.cursors.get("calendar_sync_token")
        if cursor:
            try:
                self._cal_pages(conn, token, counts, {"syncToken": cursor, "singleEvents": "true",
                                                      "maxResults": 250}, resync=False)
                return
            except Gone:
                conn.cursors.pop("calendar_sync_token", None)
        since = (timezone.now() - timedelta(days=settings.SYNC_INITIAL_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._cal_pages(conn, token, counts, {"timeMin": since, "singleEvents": "true", "maxResults": 250},
                        resync=True)

    def _cal_pages(self, conn, token, counts, params, resync):
        seen, page = set(), None
        for _ in range(MAX_PAGES):
            p = dict(params, **({"pageToken": page} if page else {}))
            status, body = http_json("GET", GCAL, token=token, params=p, allow=(410,))
            if status == 410:
                raise Gone
            for e in body.get("items", []):
                pid = e["id"]
                if e.get("status") == "cancelled":
                    counts["deleted"] += mark_deleted(conn, pid)
                    continue
                seen.add(pid)
                tally(counts, upsert_item(conn, pid, "calendar_event", **self._event_fields(e)))
            page = body.get("nextPageToken")
            if not page:
                break
        if body.get("nextSyncToken"):
            conn.cursors["calendar_sync_token"] = body["nextSyncToken"]
        if resync:  # full listing is authoritative: anything not seen is gone
            gone = SourceItem.objects.filter(connection=conn, source_type="calendar_event", status="active"
                                             ).exclude(provider_item_id__in=seen)
            counts["deleted"] += gone.update(status="deleted", updated_at=timezone.now())
        self.save_cursors(conn)

    @staticmethod
    def _event_fields(e):
        def when(node):
            if "dateTime" in node:
                return datetime.fromisoformat(node["dateTime"]).astimezone(UTC), False
            return datetime.fromisoformat(node["date"]).replace(tzinfo=UTC), True

        start, all_day = when(e.get("start", {}))
        end, _ = when(e.get("end", e.get("start", {})))
        return {
            "title": (e.get("summary") or "")[:500],
            "sender": (e.get("organizer", {}).get("email") or "")[:300],
            "snippet": "",
            "start_at": start, "end_at": end, "all_day": all_day,
            "event_timezone": e.get("start", {}).get("timeZone", ""),
        }

    # ---- mail ----
    def _mail(self, conn, token, counts, full_only):
        cursor = None if full_only else conn.cursors.get("mail_history_id")
        if cursor:
            try:
                self._mail_history(conn, token, counts, cursor)
                return
            except Gone:
                pass
        self._mail_full(conn, token, counts)

    def _mail_full(self, conn, token, counts):
        _, prof = http_json("GET", f"{GMAIL}/profile", token=token)
        history_id = prof["historyId"]  # captured BEFORE listing so nothing is missed
        page = None
        for _ in range(5):
            params = {"maxResults": 100, "q": f"newer_than:{settings.SYNC_INITIAL_DAYS}d"}
            if page:
                params["pageToken"] = page
            _, body = http_json("GET", f"{GMAIL}/messages", token=token, params=params)
            for m in body.get("messages", []):
                self._fetch_message(conn, token, m["id"], counts)
            page = body.get("nextPageToken")
            if not page:
                break
        conn.cursors["mail_history_id"] = history_id
        self.save_cursors(conn)

    def _mail_history(self, conn, token, counts, start_id):
        page, latest = None, start_id
        for _ in range(MAX_PAGES):
            params = {"startHistoryId": start_id, "maxResults": 100}
            if page:
                params["pageToken"] = page
            status, body = http_json("GET", f"{GMAIL}/history", token=token, params=params, allow=(404,))
            if status == 404:
                raise Gone
            for h in body.get("history", []):
                for a in h.get("messagesAdded", []):
                    self._fetch_message(conn, token, a["message"]["id"], counts)
                for d in h.get("messagesDeleted", []):
                    counts["deleted"] += mark_deleted(conn, d["message"]["id"])
            latest = body.get("historyId", latest)
            page = body.get("nextPageToken")
            if not page:
                break
        conn.cursors["mail_history_id"] = latest
        self.save_cursors(conn)

    def _fetch_message(self, conn, token, mid, counts):
        # metadata format only: bodies and attachments are never downloaded
        status, m = http_json(
            "GET", f"{GMAIL}/messages/{mid}", token=token, allow=(404,),
            params={"format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]},
        )
        if status == 404:
            return
        hdr = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        ms = m.get("internalDate")
        tally(counts, upsert_item(
            conn, mid, "email",
            title=hdr.get("subject", "")[:500], sender=hdr.get("from", "")[:300],
            snippet=(m.get("snippet") or "")[:200],
            received_at=datetime.fromtimestamp(int(ms) / 1000, UTC) if ms else None,
        ))

    # ---------------- Webhook watches ----------------
    def start_watch(self, connection_id):
        if not settings.WEBHOOKS_ENABLED:
            return
        conn = self.load(connection_id)
        token = self.access_token(conn)
        expiries = []
        if CAL_SCOPE in conn.scopes and settings.WEBHOOK_BASE_URL:
            channel, secret = str(uuid.uuid4()), secrets.token_urlsafe(32)
            _, b = http_json("POST", f"{GCAL}/watch", token=token, json={
                "id": channel, "type": "web_hook", "token": secret,
                "address": f"{settings.WEBHOOK_BASE_URL.rstrip('/')}/api/v1/webhooks/google/calendar/",
            })
            conn.watch_state.update(calendar_channel_id=channel, calendar_token=secret)
            expiries.append(int(b["expiration"]))
        if MAIL_SCOPE in conn.scopes and settings.GMAIL_PUBSUB_TOPIC:
            _, b = http_json("POST", f"{GMAIL}/watch", token=token, json={
                "topicName": settings.GMAIL_PUBSUB_TOPIC, "labelIds": ["INBOX"]})
            expiries.append(int(b["expiration"]))
        if expiries:
            conn.watch_expiry = datetime.fromtimestamp(min(expiries) / 1000, UTC)
            IntegrationConnection.objects.filter(pk=conn.pk).update(
                watch_state=conn.watch_state, watch_expiry=conn.watch_expiry)
