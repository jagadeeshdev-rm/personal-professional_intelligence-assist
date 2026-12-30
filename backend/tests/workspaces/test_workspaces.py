import pytest

from tests.factories import UserFactory, make_membership, make_personal_workspace

pytestmark = pytest.mark.django_db


def test_independent_user_onboards_personal_without_org(login, api_client):
    u = UserFactory()
    login(u)
    ws = api_client.get("/api/v1/me/workspaces/").json()
    assert ws["personal"]["onboarded"] is False
    assert ws["professional"]["available"] is False
    r = api_client.post("/api/v1/personal/onboard/", {"timezone": "Asia/Kolkata"}, format="json")
    assert r.status_code in (200, 201)
    from apps.personal.models import PersonalPreferences, PersonalWorkspace

    w = PersonalWorkspace.objects.get(owner_user=u)
    assert w.timezone == "Asia/Kolkata"
    assert PersonalPreferences.objects.filter(workspace=w).exists()
    # idempotent
    assert api_client.post(
        "/api/v1/personal/onboard/", {"timezone": "UTC"}, format="json"
    ).status_code in (200, 201)
    assert PersonalWorkspace.objects.filter(owner_user=u).count() == 1


def test_onboard_rejects_bad_timezone(login, api_client):
    login(UserFactory())
    r = api_client.post("/api/v1/personal/onboard/", {"timezone": "Mars/Base"}, format="json")
    assert r.status_code == 400


def test_personal_overview_requires_selecting_personal(login, api_client, select_workspace):
    u = UserFactory()
    make_personal_workspace(u)
    login(u)
    assert api_client.get("/api/v1/personal/overview/").status_code == 403  # nothing selected
    assert select_workspace("personal").status_code == 200
    assert api_client.get("/api/v1/personal/overview/").status_code == 200


def test_personal_select_before_onboarding_denied(login, select_workspace):
    login(UserFactory())
    assert select_workspace("personal").status_code in (403, 409)


def test_professional_select_denied_without_membership(login, select_workspace):
    login(UserFactory())
    r = select_workspace("professional")
    assert r.status_code == 403
    assert r.json()["code"] == "no_organization_access"


def test_professional_select_ok_with_active_membership(login, api_client, select_workspace, org):
    u = UserFactory()
    make_membership(org, u)
    login(u)
    assert select_workspace("professional").status_code == 200
    me = api_client.get("/api/v1/professional/me/").json()
    assert me["organization"]["id"] == org.id
    assert me["role"] == "employee"


@pytest.mark.parametrize("status", ["invited", "suspended", "ended"])
def test_inactive_membership_gets_no_access(login, select_workspace, org, status):
    u = UserFactory()
    make_membership(org, u, status=status)
    login(u)
    assert select_workspace("professional").status_code == 403


def test_membership_revoked_mid_session_blocks_professional_api(
    login, api_client, select_workspace, org
):
    u = UserFactory()
    m = make_membership(org, u)
    login(u)
    select_workspace("professional")
    assert api_client.get("/api/v1/professional/me/").status_code == 200
    m.status = "suspended"
    m.save()
    assert api_client.get("/api/v1/professional/me/").status_code == 403


def test_professional_routes_need_professional_selected(login, api_client, select_workspace, org):
    u = UserFactory()
    make_membership(org, u)
    make_personal_workspace(u)
    login(u)
    select_workspace("personal")
    assert api_client.get("/api/v1/professional/me/").status_code == 403


def test_select_rejects_client_supplied_ids(login, api_client, org):
    u = UserFactory()
    make_membership(org, u)
    login(u)
    r = api_client.post(
        "/api/v1/workspaces/select/",
        {"workspace": "professional", "organization_id": 999, "workspace_id": 5, "owner_id": 1},
        format="json",
    )
    assert r.status_code == 200
    # server-derived: context is bound to the real org
    assert api_client.get("/api/v1/professional/me/").json()["organization"]["id"] == org.id


def test_workspace_context_resolver_shapes(org, rf=None):
    from apps.workspaces.context import WorkspaceContext, WorkspaceType

    u = UserFactory()
    w = make_personal_workspace(u)
    ctx = WorkspaceContext.for_personal(u, w)
    assert ctx.workspace_type is WorkspaceType.PERSONAL
    assert ctx.owner_user_id == u.id and ctx.organization_id is None
    m = make_membership(org, u)
    pctx = WorkspaceContext.for_professional(u, m)
    assert pctx.workspace_type is WorkspaceType.PROFESSIONAL
    assert pctx.organization_id == org.id and pctx.owner_user_id is None
