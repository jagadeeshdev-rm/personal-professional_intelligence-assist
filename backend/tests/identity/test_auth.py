import re

import pytest
from django.core import mail
from django.utils import timezone

from tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db
REG = {
    "email": "new@example.com",
    "password": PASSWORD,
    "full_name": "New User",
    "account_type": "personal",
}


def _token_from_mail():
    m = re.search(r"token=([A-Za-z0-9_\-]+)", mail.outbox[-1].body)
    assert m, mail.outbox[-1].body
    return m.group(1)


def test_register_creates_unverified_user_and_sends_email(api_client):
    r = api_client.post("/api/v1/auth/register/", REG, format="json")
    assert r.status_code == 201
    assert "password" not in r.json()
    from apps.identity.models import User

    u = User.objects.get(email="new@example.com")
    assert u.is_email_verified is False
    assert u.check_password(PASSWORD)
    assert len(mail.outbox) == 1


def test_register_does_not_create_personal_workspace_or_membership(api_client):
    api_client.post("/api/v1/auth/register/", REG, format="json")
    from apps.organizations.models import OrganizationMembership
    from apps.personal.models import PersonalWorkspace

    assert PersonalWorkspace.objects.count() == 0
    assert OrganizationMembership.objects.count() == 0


def test_register_duplicate_email_case_insensitive(api_client):
    UserFactory(email="dup@example.com")
    r = api_client.post(
        "/api/v1/auth/register/", {**REG, "email": "DUP@example.com"}, format="json"
    )
    assert r.status_code == 400


def test_register_weak_password_rejected(api_client):
    r = api_client.post("/api/v1/auth/register/", {**REG, "password": "123"}, format="json")
    assert r.status_code == 400


def test_login_blocked_until_email_verified(api_client):
    api_client.post("/api/v1/auth/register/", REG, format="json")
    r = api_client.post(
        "/api/v1/auth/login/", {"email": REG["email"], "password": PASSWORD}, format="json"
    )
    assert r.status_code == 403


def test_verify_then_login_then_me_then_logout(api_client):
    api_client.post("/api/v1/auth/register/", REG, format="json")
    r = api_client.post("/api/v1/auth/verify-email/", {"token": _token_from_mail()}, format="json")
    assert r.status_code == 200
    r = api_client.post(
        "/api/v1/auth/login/", {"email": REG["email"], "password": PASSWORD}, format="json"
    )
    assert r.status_code == 200
    me = api_client.get("/api/v1/me/")
    assert me.status_code == 200
    assert me.json()["email"] == REG["email"]
    assert api_client.post("/api/v1/auth/logout/").status_code == 204
    assert api_client.get("/api/v1/me/").status_code in (401, 403)


def test_verification_token_single_use_and_hashed(api_client):
    api_client.post("/api/v1/auth/register/", REG, format="json")
    tok = _token_from_mail()
    from apps.identity.models import EmailVerificationToken

    assert not EmailVerificationToken.objects.filter(token_hash=tok).exists()
    assert (
        api_client.post("/api/v1/auth/verify-email/", {"token": tok}, format="json").status_code
        == 200
    )
    assert (
        api_client.post("/api/v1/auth/verify-email/", {"token": tok}, format="json").status_code
        == 400
    )


def test_verification_token_expires(api_client):
    api_client.post("/api/v1/auth/register/", REG, format="json")
    tok = _token_from_mail()
    from apps.identity.models import EmailVerificationToken

    EmailVerificationToken.objects.update(expires_at=timezone.now() - timezone.timedelta(seconds=1))
    assert (
        api_client.post("/api/v1/auth/verify-email/", {"token": tok}, format="json").status_code
        == 400
    )


def test_login_wrong_password(api_client):
    u = UserFactory()
    r = api_client.post(
        "/api/v1/auth/login/", {"email": u.email, "password": "nope"}, format="json"
    )
    assert r.status_code == 400


def test_me_requires_auth(api_client):
    assert api_client.get("/api/v1/me/").status_code in (401, 403)
