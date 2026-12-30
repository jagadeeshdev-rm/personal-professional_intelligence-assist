import pytest

from apps.identity.models import User
from apps.workspaces.context import WorkspaceDenied, authorize
from tests.factories import PASSWORD

pytestmark = pytest.mark.django_db
REG = {"email": "typed@example.com", "password": PASSWORD, "full_name": "T"}


def test_register_requires_account_type(api_client):
    r = api_client.post("/api/v1/auth/register/", REG, format="json")
    assert r.status_code == 400 and "account_type" in r.json()


@pytest.mark.parametrize("kind", ["personal", "professional"])
def test_register_stores_account_type(api_client, kind):
    r = api_client.post("/api/v1/auth/register/", {**REG, "account_type": kind}, format="json")
    assert r.status_code == 201
    assert User.objects.get(email=REG["email"]).account_type == kind


def test_same_email_cannot_be_both_types(api_client):
    api_client.post("/api/v1/auth/register/", {**REG, "account_type": "personal"}, format="json")
    r = api_client.post(
        "/api/v1/auth/register/", {**REG, "account_type": "professional"}, format="json"
    )
    assert r.status_code == 400


def test_login_with_wrong_account_type_rejected(api_client, settings):
    settings.REQUIRE_EMAIL_VERIFICATION = False
    api_client.post("/api/v1/auth/register/", {**REG, "account_type": "personal"}, format="json")
    r = api_client.post(
        "/api/v1/auth/login/",
        {"email": REG["email"], "password": PASSWORD, "account_type": "professional"},
        format="json",
    )
    assert r.status_code == 400 and r.json()["code"] == "wrong_account_type"
    ok = api_client.post(
        "/api/v1/auth/login/",
        {"email": REG["email"], "password": PASSWORD, "account_type": "personal"},
        format="json",
    )
    assert ok.status_code == 200 and ok.json()["account_type"] == "personal"


def test_authorize_denies_the_other_workspace_kind():
    u = User.objects.create_user("a@example.com", PASSWORD, account_type="professional")
    with pytest.raises(WorkspaceDenied) as e:
        authorize(u, "personal")
    assert e.value.code == "wrong_account_type"
    p = User.objects.create_user("b@example.com", PASSWORD, account_type="personal")
    with pytest.raises(WorkspaceDenied) as e:
        authorize(p, "professional")
    assert e.value.code == "wrong_account_type"
