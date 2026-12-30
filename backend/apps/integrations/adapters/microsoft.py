import secrets
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from ..errors import PermanentProviderError, TransientProviderError
from ..http import http_json
from ..models import IntegrationConnection, SourceItem
from .base import Gone, ProviderAdapter, new_counts, tally, upsert_item

GRAPH = "https://graph.microsoft.com/v1.0"
CAL_SCOPE, MAIL_SCOPE, USER_SCOPE = "Calendars.Read", "Mail.Read", "User.Read"
SERVICE_SCOPES = {"calendar": CAL_SCOPE, "mail": MAIL_SCOPE}  # delegated, read-only
MAX_PAGES = 50

# Graph returns Windows zone names; map the common ones to IANA. Unknown -> UTC.
WIN_TZ = {
    "UTC": "UTC", "India Standard Time": "Asia/Kolkata", "Pacific Standard Time": "America/Los_Angeles",
    "Mountain Standard Time": "America/Denver", "Central Standard Time": "America/Chicago",
    "Eastern Standard Time": "America/New_York", "Atlantic Standard Time": "America/Halifax",
    "GMT Standard Time": "Europe/London", "W. Europe Standard Time": "Europe/Berlin",
    "Central Europe Standard Time": "Europe/Budapest", "Romance Standard Time": "Europe/Paris",
    "Central European Standard Time": "Europe/Warsaw", "E. Europe Standard Time": "Europe/Chisinau",
    "FLE Standard Time": "Europe/Kiev", "Russian Standard Time": "Europe/Moscow",
    "Arab Standard Time": "Asia/Riyadh", "Arabian Standard Time": "Asia/Dubai",
    "Pakistan Standard Time": "Asia/Karachi", "Bangladesh Standard Time": "Asia/Dhaka",
    "SE Asia Standard Time": "Asia/Bangkok", "China Standard Time": "Asia/Shanghai",
    "Singapore Standard Time": "Asia/Singapore", "Tokyo Standard Time": "Asia/Tokyo",
    "Korea Standard Time": "Asia/Seoul", "AUS Eastern Standard Time": "Australia/Sydney",
    "E. Australia Standard Time": "Australia/Brisbane", "New Zealand Standard Time": "Pacific/Auckland",
    "South Africa Standard Time": "Africa/Johannesburg", "Egypt Standard Time": "Africa/Cairo",
    "W. Central Africa Standard Time": "Africa/Lagos", "E. South America Standard Time": "America/Sao_Paulo",
    "Argentina Standard Time": "America/Buenos_Aires", "Hawaiian Standard Time": "Pacific/Honolulu",
    "Alaskan Standard Time": "America/Anchorage", "Turkey Standard Time": "Europe/Istanbul",
    "Israel Standard Time": "Asia/Jerusalem", "Sri Lanka Standard Time": "Asia/Colombo",
    "Nepal Standard Time": "Asia/Kathmandu", "Iran Standard Time": "Asia/Tehran",
}


def iana(name: str) -> str:
    if not name:
        return "UTC"
    if name in WIN_TZ:
        return WIN_TZ[name]
    try:
        ZoneInfo(name)
        return name
    except Exception:  # noqa: BLE001
        return "UTC"


def parse_graph_dt(node: dict) -> datetime:
    raw = (node.get("dateTime") or "").split(".")[0].rstrip("Z")
    naive = datetime.fromisoformat(raw)
    return naive.replace(tzinfo=ZoneInfo(iana(node.get("timeZone", "UTC")))).astimezone(UTC)


class MicrosoftAdapter(ProviderAdapter):
    provider = "microsoft"

    def _app(self):
        import msal

        return msal.ConfidentialClientApplication(
            settings.MS_CLIENT_ID, client_credential=settings.MS_CLIENT_SECRET,
            authority=f"https://login.microsoftonline.com/{settings.MS_TENANT}",
        )

    @staticmethod
    def _scopes(services):
        return [SERVICE_SCOPES[s] for s in services] + [USER_SCOPE]  # msal adds offline_access itself

    # ---------------- OAuth ----------------
    def begin_authorization(self, state, services):
        return self._app().get_authorization_request_url(
            self._scopes(services), state=state, redirect_uri=settings.MS_REDIRECT_URI)

    def complete_authorization(self, code, services):
        res = self._app().acquire_token_by_authorization_code(
            code, scopes=self._scopes(services), redirect_uri=settings.MS_REDIRECT_URI)
        if "access_token" not in res:
            raise PermanentProviderError("code_exchange_failed")
        _, me = http_json("GET", f"{GRAPH}/me", token=res["access_token"])
        granted = [s.rsplit("/", 1)[-1] for s in (res.get("scope") or "").split()] or self._scopes(services)
        return {
            "tokens": {"access_token": res["access_token"], "refresh_token": res.get("refresh_token"),
                       "expires_at": timezone.now().timestamp() + int(res.get("expires_in", 3600))},
            "account_id": me["id"], "email": me.get("mail") or me.get("userPrincipalName", ""),
            "scopes": granted,
        }

    def refresh(self, tokens, conn):
        rt = tokens.get("refresh_token")
        if not rt:
            raise PermanentProviderError("invalid_grant")
        scopes = [s for s in conn.scopes if s in (CAL_SCOPE, MAIL_SCOPE)] or [CAL_SCOPE]
        res = self._app().acquire_token_by_refresh_token(rt, scopes=scopes)
        if "access_token" in res:
            return {"access_token": res["access_token"], "refresh_token": res.get("refresh_token"),
                    "expires_at": timezone.now().timestamp() + int(res.get("expires_in", 3600))}
        if res.get("error") == "invalid_grant":
            raise PermanentProviderError("invalid_grant")
        raise TransientProviderError("refresh_failed")

    # Microsoft has no per-token revocation endpoint: disconnect = delete credentials (base class).

    # ---------------- Sync ----------------
    def _run(self, connection_id, full_only):
        conn = self.load(connection_id)
        token = self.access_token(conn)
        counts = new_counts()
        if CAL_SCOPE in conn.scopes:
            self._delta(conn, token, counts, "graph_calendar_delta", "calendar_event", full_only)
        if MAIL_SCOPE in conn.scopes:
            self._delta(conn, token, counts, "graph_mail_delta", "email", full_only)
        return counts

    def sync_initial(self, connection_id):
        return self._run(connection_id, full_only=True)

    def sync_changes(self, connection_id, cursor=None):
        return self._run(connection_id, full_only=False)

    def _first_request(self, kind):
        if kind == "calendar_event":
            now = timezone.now()
            return f"{GRAPH}/me/calendarView/delta", {
                "startDateTime": (now - timedelta(days=settings.SYNC_INITIAL_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "endDateTime": (now + timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        since = (timezone.now() - timedelta(days=settings.SYNC_INITIAL_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return f"{GRAPH}/me/mailFolders/inbox/messages/delta", {
            "$select": "subject,bodyPreview,receivedDateTime,from",  # no body, no attachments
            "$filter": f"receivedDateTime ge {since}",
        }

    def _delta(self, conn, token, counts, cursor_key, kind, full_only):
        cursor = None if full_only else conn.cursors.get(cursor_key)
        if cursor:
            try:
                self._delta_pages(conn, token, counts, cursor_key, kind, cursor, None, resync=False)
                return
            except Gone:
                conn.cursors.pop(cursor_key, None)
        url, params = self._first_request(kind)
        self._delta_pages(conn, token, counts, cursor_key, kind, url, params, resync=True)

    def _delta_pages(self, conn, token, counts, cursor_key, kind, url, params, resync):
        seen, delta_link = set(), None
        headers = {"Prefer": 'outlook.timezone="UTC", odata.maxpagesize=50'}
        for _ in range(MAX_PAGES):
            status, body = http_json("GET", url, token=token, params=params, headers=headers, allow=(410,))
            if status == 410:
                raise Gone
            for e in body.get("value", []):
                pid = e["id"]
                if "@removed" in e:
                    from .base import mark_deleted

                    counts["deleted"] += mark_deleted(conn, pid)
                    continue
                seen.add(pid)
                fields = self._event_fields(e) if kind == "calendar_event" else self._mail_fields(e)
                tally(counts, upsert_item(conn, pid, kind, **fields))
            if body.get("@odata.nextLink"):
                url, params = body["@odata.nextLink"], None
                continue
            delta_link = body.get("@odata.deltaLink")
            break
        if delta_link:
            conn.cursors[cursor_key] = delta_link
        if resync and kind == "calendar_event":  # full listing is authoritative for the window
            gone = SourceItem.objects.filter(connection=conn, source_type=kind, status="active"
                                             ).exclude(provider_item_id__in=seen)
            counts["deleted"] += gone.update(status="deleted", updated_at=timezone.now())
        self.save_cursors(conn)

    @staticmethod
    def _event_fields(e):
        start, end = parse_graph_dt(e.get("start", {})), parse_graph_dt(e.get("end", e.get("start", {})))
        tzname = e.get("originalStartTimeZone") or e.get("start", {}).get("timeZone")
        return {
            "title": (e.get("subject") or "")[:500],
            "sender": (e.get("organizer", {}).get("emailAddress", {}).get("address") or "")[:300],
            "snippet": "", "start_at": start, "end_at": end,
            "all_day": bool(e.get("isAllDay")), "event_timezone": iana(tzname),
        }

    @staticmethod
    def _mail_fields(m):
        rd = m.get("receivedDateTime")
        return {
            "title": (m.get("subject") or "")[:500],
            "sender": (m.get("from", {}).get("emailAddress", {}).get("address") or "")[:300],
            "snippet": (m.get("bodyPreview") or "")[:200],
            "received_at": datetime.fromisoformat(rd.replace("Z", "+00:00")) if rd else None,
        }

    # ---------------- Webhook subscriptions ----------------
    def start_watch(self, connection_id):
        if not settings.WEBHOOKS_ENABLED or not settings.WEBHOOK_BASE_URL:
            return
        conn = self.load(connection_id)
        token = self.access_token(conn)
        expiry = timezone.now() + timedelta(days=2)
        resources = []
        if CAL_SCOPE in conn.scopes:
            resources.append("me/events")
        if MAIL_SCOPE in conn.scopes:
            resources.append("me/mailFolders('inbox')/messages")
        subs, expiries = {}, []
        for res in resources:
            state = secrets.token_urlsafe(32)
            _, b = http_json("POST", f"{GRAPH}/subscriptions", token=token, json={
                "changeType": "created,updated,deleted", "resource": res, "clientState": state,
                "notificationUrl": f"{settings.WEBHOOK_BASE_URL.rstrip('/')}/api/v1/webhooks/microsoft/graph/",
                "expirationDateTime": expiry.strftime("%Y-%m-%dT%H:%M:%S.0000000Z"),
            })
            subs[b["id"]] = state
            exp = b.get("expirationDateTime", "").split(".")[0].rstrip("Z")
            expiries.append(datetime.fromisoformat(exp).replace(tzinfo=UTC) if exp else expiry)
        if subs:
            conn.watch_state["graph_subscriptions"] = subs
            conn.watch_expiry = min(expiries)
            IntegrationConnection.objects.filter(pk=conn.pk).update(
                watch_state=conn.watch_state, watch_expiry=conn.watch_expiry)
