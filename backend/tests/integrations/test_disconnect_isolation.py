import pytest
import responses

from apps.integrations import tasks
from apps.integrations.models import IntegrationConnection, SourceItem
from tests.factories import (
    UserFactory,
    as_workspace,
    build_world,
    make_personal_workspace,
)
from tests.integrations.conftest import G_CAL_SCOPE, G_REVOKE, GCAL, make_conn

pytestmark = pytest.mark.django_db
SECRETS = ("AT-secret", "RT-secret", "encrypted", "refresh_token", "access_token", "client_secret")


def seed_items(conn, n=2):
    for i in range(n):
        SourceItem.objects.create(connection=conn, provider_item_id=f"e{i}", source_type="calendar_event",
                                  title=f"T{i}", workspace_type=conn.workspace_type, workspace_id=conn.workspace_id)


@pytest.fixture
def owner(api_client):
    u = UserFactory()
    make_personal_workspace(u)
    as_workspace(api_client, u, "personal")
    return u


# ---------- disconnect / revoke ----------
def test_disconnect_revokes_deletes_credentials_and_stops_sync(api_client, owner, rsps):
    c = make_conn(owner)
    rsps.add(responses.POST, G_REVOKE, status=200)
    r = api_client.delete(f"/api/v1/personal/connections/{c.id}/")
    assert r.status_code == 204
    revoke = [x for x in rsps.calls if x.request.url.startswith(G_REVOKE)]
    assert len(revoke) == 1 and "RT-secret" in (revoke[0].request.body or "")
    c.refresh_from_db()
    assert c.status == "revoked" and c.encrypted_tokens == "" and c.get_tokens() == {}
    n = len(rsps.calls)
    assert tasks.sync_changes(c.id)["status"] == "skipped"
    assert tasks.sync_initial(c.id)["status"] == "skipped"
    assert tasks.reconcile()["enqueued"] == 0
    assert tasks.refresh_tokens()["refreshed"] == 0
    assert len(rsps.calls) == n  # no provider traffic after revocation


def test_disconnect_still_clears_credentials_if_provider_revoke_fails(api_client, owner, rsps):
    c = make_conn(owner)
    rsps.add(responses.POST, G_REVOKE, status=500)
    assert api_client.delete(f"/api/v1/personal/connections/{c.id}/").status_code == 204
    c.refresh_from_db()
    assert c.status == "revoked" and c.encrypted_tokens == ""


def test_disconnect_keeps_imported_items_unless_delete_data(api_client, owner, rsps):
    rsps.add(responses.POST, G_REVOKE, status=200)
    c1, c2 = make_conn(owner, email="a@x.com"), make_conn(UserFactory(), email="b@x.com")
    c1.provider_account_id = "other"; c1.save()
    seed_items(c1)
    api_client.delete(f"/api/v1/personal/connections/{c1.id}/")
    assert SourceItem.objects.filter(connection=c1).count() == 2
    c3 = make_conn(owner, email="c@x.com"); c3.provider_account_id = "third"; c3.save()
    seed_items(c3)
    api_client.delete(f"/api/v1/personal/connections/{c3.id}/?delete_data=true")
    assert SourceItem.objects.filter(connection=c3).count() == 0
    assert c2.id and SourceItem.objects.filter(connection=c1).count() == 2


def test_microsoft_disconnect_removes_credentials_without_provider_call(api_client, owner, rsps):
    c = make_conn(owner, provider="microsoft", scopes=["Calendars.Read"])
    assert api_client.delete(f"/api/v1/personal/connections/{c.id}/").status_code == 204
    c.refresh_from_db()
    assert c.status == "revoked" and c.encrypted_tokens == "" and len(rsps.calls) == 0


def test_revoked_connection_cannot_be_synced_via_api(api_client, owner, rsps):
    c = make_conn(owner)
    rsps.add(responses.POST, G_REVOKE, status=200)
    api_client.delete(f"/api/v1/personal/connections/{c.id}/")
    r = api_client.post(f"/api/v1/personal/connections/{c.id}/sync/", {}, format="json")
    assert r.status_code in (404, 409)


def test_health_check_reports_without_content(rsps):
    from apps.integrations.adapters import get_adapter

    c = make_conn(UserFactory())
    seed_items(c)
    SourceItem.objects.update(title="SECRET-TITLE")
    h = get_adapter("google").health_check(c.id)
    assert h["status"] == "active" and "token_expires_at" in h and "last_sync_at" in h
    assert "SECRET-TITLE" not in str(h) and "AT-secret" not in str(h)


# ---------- API shape / isolation ----------
def test_api_never_returns_tokens(api_client, owner):
    c = make_conn(owner)
    for url in ("/api/v1/personal/connections/",):
        body = api_client.get(url).content.decode()
        assert c.account_email in body
        assert not any(s in body for s in SECRETS), body
    started = api_client.post("/api/v1/personal/connections/google/start/", {}, format="json").content.decode()
    assert "g-secret" not in started and "client_secret" not in started


def test_other_user_cannot_see_delete_or_sync_connection(api_client, rsps):
    a, b = UserFactory(), UserFactory()
    make_personal_workspace(a); make_personal_workspace(b)
    c = make_conn(a)
    as_workspace(api_client, b, "personal")
    assert c.account_email not in api_client.get("/api/v1/personal/connections/").content.decode()
    assert api_client.delete(f"/api/v1/personal/connections/{c.id}/").status_code == 404
    assert api_client.post(f"/api/v1/personal/connections/{c.id}/sync/", {}, format="json").status_code == 404
    c.refresh_from_db()
    assert c.status == "active" and c.encrypted_tokens


def test_personal_and_professional_connections_are_separate_per_workspace(api_client):
    w = build_world()
    make_personal_workspace(w.emp1)
    mine_p = make_conn(w.emp1, "personal", email="home@gmail.com")
    mine_w = make_conn(w.emp1, "professional", provider="microsoft", scopes=["Calendars.Read"],
                       membership=w.m_emp1, email="me@corp.com")
    as_workspace(api_client, w.emp1, "personal")
    body = api_client.get("/api/v1/personal/connections/").content.decode()
    assert "home@gmail.com" in body and "me@corp.com" not in body
    assert api_client.get("/api/v1/professional/connections/").status_code == 403  # personal selected
    as_workspace(api_client, w.emp1, "professional")
    body = api_client.get("/api/v1/professional/connections/").content.decode()
    assert "me@corp.com" in body and "home@gmail.com" not in body
    assert api_client.get("/api/v1/personal/connections/").status_code == 403
    # cannot delete the personal one through the professional route
    assert api_client.delete(f"/api/v1/professional/connections/{mine_p.id}/").status_code == 404
    assert IntegrationConnection.objects.filter(id=mine_p.id, status="active").exists()
    assert mine_w.id


def test_manager_and_admin_cannot_see_employee_connections(api_client):
    w = build_world()
    emp_conn = make_conn(w.emp1, "professional", membership=w.m_emp1, email="emp@corp.com",
                         scopes=[G_CAL_SCOPE])
    for u in (w.lead, w.dm_a, w.exec_, w.admin):
        as_workspace(api_client, u, "professional")
        assert "emp@corp.com" not in api_client.get("/api/v1/professional/connections/").content.decode()
        assert api_client.delete(f"/api/v1/professional/connections/{emp_conn.id}/").status_code == 404
        api_client.logout()


def test_items_repository_is_workspace_scoped(api_client):
    from apps.integrations.repositories import items_for
    from apps.workspaces.context import WorkspaceContext

    w = build_world()
    ws = make_personal_workspace(w.emp1)
    pc = make_conn(w.emp1, "personal", email="home@gmail.com")
    wc = make_conn(w.emp1, "professional", membership=w.m_emp1, email="work@corp.com")
    other = UserFactory(); make_personal_workspace(other)
    oc = make_conn(other)
    for c in (pc, wc, oc):
        seed_items(c)
    pctx = WorkspaceContext.for_personal(w.emp1, ws)
    xctx = WorkspaceContext.for_professional(w.emp1, w.m_emp1)
    assert {i.connection_id for i in items_for(pctx)} == {pc.id}
    assert {i.connection_id for i in items_for(xctx)} == {wc.id}
    # a manager's professional context never yields personal items
    mctx = WorkspaceContext.for_professional(w.lead, w.m_lead)
    assert list(items_for(mctx)) == []


def test_sync_writes_items_only_into_connections_own_workspace(rsps):
    a, b = UserFactory(), UserFactory()
    ca, cb = make_conn(a), make_conn(b)
    ev = {"id": "same", "status": "confirmed", "summary": "S", "start": {"dateTime": "2027-03-02T09:00:00Z"},
          "end": {"dateTime": "2027-03-02T10:00:00Z"}}
    rsps.add(responses.GET, GCAL, json={"items": [ev], "nextSyncToken": "x"})
    tasks.sync_initial(ca.id)
    tasks.sync_initial(cb.id)
    items = list(SourceItem.objects.all())
    assert len(items) == 2 and {i.workspace_id for i in items} == {ca.workspace_id, cb.workspace_id}
    assert all(i.workspace_id == i.connection.workspace_id for i in items)


def test_sync_endpoint_enqueues_for_owner(api_client, owner, rsps):
    c = make_conn(owner)
    rsps.add(responses.GET, GCAL, json={"items": [], "nextSyncToken": "x"})
    r = api_client.post(f"/api/v1/personal/connections/{c.id}/sync/", {}, format="json")
    assert r.status_code == 202
