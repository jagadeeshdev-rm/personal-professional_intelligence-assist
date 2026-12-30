import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from django.utils import timezone

GCAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
G_TOKEN = "https://oauth2.googleapis.com/token"
G_REVOKE = "https://oauth2.googleapis.com/revoke"
G_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
GRAPH = "https://graph.microsoft.com/v1.0"


def qs(request):
    return {k: v[0] for k, v in parse_qs(urlparse(request.url).query).items()}


def jcb(fn):
    """responses callback helper: fn(request, query) -> (status, body_dict)."""

    def _cb(request):
        status, body = fn(request, qs(request))
        return status, {}, json.dumps(body)

    return _cb


def make_conn(user, ws_type="personal", provider="google", scopes=None, workspace_id=None,
              membership=None, tokens=None, email="me@example.com", status="active"):
    from apps.integrations.models import IntegrationConnection
    from tests.factories import make_personal_workspace

    if workspace_id is None:
        if ws_type == "personal":
            from apps.personal.models import PersonalWorkspace

            ws = PersonalWorkspace.objects.filter(owner_user=user).first() or make_personal_workspace(user)
            workspace_id = ws.id
        else:
            workspace_id = membership.organization_id
    c = IntegrationConnection(
        workspace_type=ws_type, workspace_id=workspace_id, owner_user=user, membership=membership,
        provider=provider, provider_account_id=f"acct-{user.id}-{provider}-{ws_type}",
        account_email=email, scopes=scopes or (
            ["https://www.googleapis.com/auth/calendar.readonly"] if provider == "google"
            else ["Calendars.Read"]), status=status,
    )
    c.set_tokens(tokens if tokens is not None else {"access_token": "AT-secret", "refresh_token": "RT-secret",
                            "expires_at": (timezone.now() + timedelta(hours=1)).timestamp()})
    c.save()
    return c


G_CAL_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
G_MAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
