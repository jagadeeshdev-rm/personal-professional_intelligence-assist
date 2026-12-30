from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.core import signing

from tests.factories import UserFactory, as_workspace, build_world, make_personal_workspace
from tests.integrations.conftest import (
    G_CAL_SCOPE,
    G_MAIL_SCOPE,
    G_TOKEN,
    G_USERINFO,
)

pytestmark = pytest.mark.django_db
START = "/api/v1/personal/connections/google/start/"
CB = "/api/v1/integrations/google/callback/"


@pytest.fixture
def owner(api_client):
    u = UserFactory()
    make_personal_workspace(u)
    as_workspace(api_client, u, "personal")
    return u


def start(c, url=START, body=None):
    r = c.post(url, body or {}, format="json")
    assert r.status_code == 200, r.content
    u = urlparse(r.json()["authorization_url"])
    return u, {k: v[0] for k, v in parse_qs(u.query).items()}


def mock_tokens(rsps, refresh=True):
    body = {"access_token": "AT-new", "expires_in": 3600, "scope": G_CAL_SCOPE, "token_type": "Bearer"}
    if refresh:
        body["refresh_token"] = "RT-new"
    rsps.add(responses.POST, G_TOKEN, json=body)
    rsps.add(responses.GET, G_USERINFO, json={"sub": "g-123", "email": "me@gmail.com"})


def test_start_requires_selected_workspace(api_client):
    api_client.force_login(UserFactory())
    assert api_client.post(START, {}, format="json").status_code == 403


def test_start_builds_server_side_url_readonly_calendar_first(api_client, owner, settings):
    u, q = start(api_client)
    assert u.netloc == "accounts.google.com"
    assert q["client_id"] == "g-client" and q["response_type"] == "code"
    assert q["redirect_uri"] == settings.GOOGLE_REDIRECT_URI
    assert q["access_type"] == "offline" and q["include_granted_scopes"] == "true"
    scopes = q["scope"].split()
    assert G_CAL_SCOPE in scopes and G_MAIL_SCOPE not in scopes
    assert not any(s.endswith((".send", ".modify", "calendar", "calendar.events", "mail.google.com")) for s in scopes)
    assert q["state"]


def test_mail_scope_only_when_requested_and_never_write(api_client, owner):
    _, q = start(api_client, body={"services": ["calendar", "mail"]})
    scopes = q["scope"].split()
    assert G_MAIL_SCOPE in scopes and G_CAL_SCOPE in scopes
    assert api_client.post(START, {"services": ["calendar", "send_mail"]}, format="json").status_code == 400


def test_client_cannot_override_redirect_uri_or_scopes(api_client, owner, settings):
    _, q = start(api_client, body={"redirect_uri": "https://evil.test/cb", "scope": "everything"})
    assert q["redirect_uri"] == settings.GOOGLE_REDIRECT_URI
    assert "everything" not in q["scope"]


def test_provider_not_configured(api_client, owner, settings):
    settings.GOOGLE_CLIENT_ID = ""
    r = api_client.post(START, {}, format="json")
    assert r.status_code == 503 and r.json()["code"] == "provider_not_configured"


def test_callback_creates_workspace_bound_encrypted_connection(api_client, owner, rsps, settings):
    from apps.integrations.models import IntegrationConnection
    from apps.personal.models import PersonalWorkspace

    mock_tokens(rsps)
    _, q = start(api_client)
    r = api_client.get(CB, {"code": "auth-code", "state": q["state"], "redirect_uri": "https://evil.test"})
    assert r.status_code == 302 and "/personal" in r["Location"] and "connected=google" in r["Location"]
    c = IntegrationConnection.objects.get()
    ws = PersonalWorkspace.objects.get(owner_user=owner)
    assert (c.workspace_type, c.workspace_id, c.owner_user_id) == ("personal", ws.id, owner.id)
    assert c.account_email == "me@gmail.com" and c.provider_account_id == "g-123"
    assert G_CAL_SCOPE in c.scopes and c.status == "active"
    assert "AT-new" not in c.encrypted_tokens and c.get_tokens()["refresh_token"] == "RT-new"
    token_call = [x for x in rsps.calls if x.request.url == G_TOKEN][0].request
    body = parse_qs(token_call.body)
    assert body["redirect_uri"] == [settings.GOOGLE_REDIRECT_URI] and body["code"] == ["auth-code"]
    assert body["grant_type"] == ["authorization_code"]


def test_reconnecting_same_account_updates_not_duplicates(api_client, owner, rsps):
    from apps.integrations.models import IntegrationConnection

    for _ in range(2):
        mock_tokens(rsps)
        _, q = start(api_client)
        api_client.get(CB, {"code": "c", "state": q["state"]})
    assert IntegrationConnection.objects.count() == 1


@pytest.mark.parametrize("mutate", ["tamper", "garbage", "missing"])
def test_callback_rejects_bad_state(api_client, owner, rsps, mutate):
    from apps.integrations.models import IntegrationConnection

    mock_tokens(rsps)
    _, q = start(api_client)
    state = {"tamper": q["state"][:-3] + "abc", "garbage": "not-a-state", "missing": ""}[mutate]
    r = api_client.get(CB, {"code": "c", "state": state} if state else {"code": "c"})
    assert r.status_code == 400
    assert IntegrationConnection.objects.count() == 0
    assert not [c for c in rsps.calls if c.request.url == G_TOKEN]  # code never exchanged


def test_callback_rejects_expired_state(api_client, owner, rsps, settings):
    mock_tokens(rsps)
    _, q = start(api_client)
    settings.OAUTH_STATE_MAX_AGE = -1
    assert api_client.get(CB, {"code": "c", "state": q["state"]}).status_code == 400


def test_state_is_single_use(api_client, owner, rsps):
    mock_tokens(rsps)
    _, q = start(api_client)
    assert api_client.get(CB, {"code": "c", "state": q["state"]}).status_code == 302
    assert api_client.get(CB, {"code": "c", "state": q["state"]}).status_code == 400


def test_state_from_another_user_session_rejected(api_client, owner, rsps):
    from apps.integrations.models import IntegrationConnection

    mock_tokens(rsps)
    _, q = start(api_client)
    api_client.logout()
    other = UserFactory()
    make_personal_workspace(other)
    as_workspace(api_client, other, "personal")
    assert api_client.get(CB, {"code": "c", "state": q["state"]}).status_code == 400
    assert IntegrationConnection.objects.count() == 0


def test_callback_rejected_if_workspace_switched_after_start(api_client, rsps):
    from apps.integrations.models import IntegrationConnection

    w = build_world()
    make_personal_workspace(w.emp1)
    as_workspace(api_client, w.emp1, "personal")
    mock_tokens(rsps)
    _, q = start(api_client)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
    r = api_client.get(CB, {"code": "c", "state": q["state"]})
    assert r.status_code in (400, 403)
    assert IntegrationConnection.objects.count() == 0


def test_state_does_not_carry_workspace_ids(api_client, owner):
    _, q = start(api_client)
    payload = signing.loads(q["state"], salt="oauth-state", max_age=60)
    assert not {"workspace_id", "organization_id", "owner_id"} & set(payload)


def test_provider_denied_consent_creates_nothing(api_client, owner):
    from apps.integrations.models import IntegrationConnection

    _, q = start(api_client)
    r = api_client.get(CB, {"error": "access_denied", "state": q["state"]})
    assert r.status_code == 302 and "connection_error=access_denied" in r["Location"]
    assert IntegrationConnection.objects.count() == 0


def test_professional_connection_bound_to_org_and_member(api_client, rsps):
    from apps.integrations.models import IntegrationConnection

    w = build_world()
    as_workspace(api_client, w.emp1, "professional")
    mock_tokens(rsps)
    _, q = start(api_client, "/api/v1/professional/connections/google/start/")
    r = api_client.get(CB, {"code": "c", "state": q["state"]})
    assert r.status_code == 302 and "/professional" in r["Location"]
    c = IntegrationConnection.objects.get()
    assert (c.workspace_type, c.workspace_id, c.membership_id) == ("professional", w.org.id, w.m_emp1.id)


def test_candidate_cannot_connect_professional(api_client):
    w = build_world()
    as_workspace(api_client, w.cand, "professional")
    assert api_client.post("/api/v1/professional/connections/google/start/", {}, format="json").status_code == 403


class FakeMsal:
    calls = []

    def get_authorization_request_url(self, scopes, state, redirect_uri, **kw):
        FakeMsal.calls.append(("url", list(scopes), redirect_uri))
        return f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?state={state}&client_id=ms-client"

    def acquire_token_by_authorization_code(self, code, scopes, redirect_uri, **kw):
        FakeMsal.calls.append(("code", code, redirect_uri))
        return {"access_token": "MS-AT", "refresh_token": "MS-RT", "expires_in": 3600,
                "scope": "Calendars.Read User.Read"}


def test_microsoft_flow_uses_delegated_read_scopes(api_client, owner, rsps, monkeypatch, settings):
    from apps.integrations.adapters.microsoft import MicrosoftAdapter
    from apps.integrations.models import IntegrationConnection

    FakeMsal.calls = []
    monkeypatch.setattr(MicrosoftAdapter, "_app", lambda self: FakeMsal())
    rsps.add(responses.GET, "https://graph.microsoft.com/v1.0/me",
             json={"id": "ms-1", "mail": "me@corp.com"})
    r = api_client.post("/api/v1/personal/connections/microsoft/start/", {"services": ["calendar", "mail"]}, format="json")
    assert r.status_code == 200
    scopes = [c for c in FakeMsal.calls if c[0] == "url"][0][1]
    assert set(scopes) == {"Calendars.Read", "Mail.Read", "User.Read"}  # msal adds offline_access itself
    state = parse_qs(urlparse(r.json()["authorization_url"]).query)["state"][0]
    cb = api_client.get("/api/v1/integrations/microsoft/callback/", {"code": "x", "state": state})
    assert cb.status_code == 302
    c = IntegrationConnection.objects.get()
    assert c.provider == "microsoft" and c.account_email == "me@corp.com"
    assert c.get_tokens()["refresh_token"] == "MS-RT" and "MS-RT" not in c.encrypted_tokens
    assert [x for x in FakeMsal.calls if x[0] == "code"][0][2] == settings.MS_REDIRECT_URI
