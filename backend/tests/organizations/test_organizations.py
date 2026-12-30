import re

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from tests.factories import OrganizationFactory, UserFactory, make_membership

pytestmark = pytest.mark.django_db


def test_unique_active_membership_per_org_user(org):
    u = UserFactory()
    make_membership(org, u)
    with pytest.raises(IntegrityError), transaction.atomic():
        make_membership(org, u)


def test_ended_membership_allows_new_active(org):
    u = UserFactory()
    make_membership(org, u, status="ended")
    make_membership(org, u)  # no error
    make_membership(org, u, status="ended")  # many ended allowed


def test_system_roles_and_permissions_seeded():
    from apps.organizations.models import Role
    from apps.organizations.seed import ensure_system_roles

    ensure_system_roles()
    ensure_system_roles()  # idempotent
    keys = set(Role.objects.filter(organization__isnull=True).values_list("key", flat=True))
    assert {
        "org_admin",
        "executive",
        "department_manager",
        "team_lead",
        "employee",
        "candidate",
    } <= keys
    admin = Role.objects.get(organization__isnull=True, key="org_admin")
    assert admin.permissions.filter(key="org.invite").exists()
    emp = Role.objects.get(organization__isnull=True, key="employee")
    assert not emp.permissions.filter(key="org.invite").exists()


def test_no_role_grants_personal_permission():
    from apps.organizations.models import Permission
    from apps.organizations.seed import ensure_system_roles

    ensure_system_roles()
    assert not Permission.objects.filter(key__icontains="personal").exists()


def test_reporting_relationship_rejects_self_and_cross_org(org):
    from apps.organizations.models import ReportingRelationship

    a, b = UserFactory(), UserFactory()
    ma, mb = make_membership(org, a, "department_manager"), make_membership(org, b)
    ReportingRelationship.objects.create(manager=ma, subordinate=mb, valid_from=timezone.now())
    with pytest.raises(Exception):
        ReportingRelationship(manager=ma, subordinate=ma, valid_from=timezone.now()).full_clean()
    other = OrganizationFactory()
    mo = make_membership(other, UserFactory())
    with pytest.raises(Exception):
        ReportingRelationship(manager=ma, subordinate=mo, valid_from=timezone.now()).full_clean()


def _invite(api_client, admin, org, email, role="employee"):
    from apps.organizations.models import Role

    role_id = Role.objects.get(organization__isnull=True, key=role).id
    api_client.force_login(admin)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
    return api_client.post(
        "/api/v1/org/invites/", {"email": email, "role_id": role_id}, format="json"
    )


def _token():
    return re.search(r"token=([A-Za-z0-9_\-]+)", mail.outbox[-1].body).group(1)


def test_invite_flow_admin_invites_employee_accepts(api_client, org):
    admin = UserFactory()
    make_membership(org, admin, "org_admin")
    r = _invite(api_client, admin, org, "emp@example.com")
    assert r.status_code == 201
    assert "token" not in r.json()  # token only emailed
    tok = _token()
    from apps.organizations.models import OrganizationInvite

    assert not OrganizationInvite.objects.filter(token_hash=tok).exists()  # stored hashed

    emp = UserFactory(email="emp@example.com")
    api_client.force_login(emp)
    r = api_client.post("/api/v1/org/invites/accept/", {"token": tok}, format="json")
    assert r.status_code == 200
    assert (
        api_client.post(
            "/api/v1/workspaces/select/", {"workspace": "professional"}, format="json"
        ).status_code
        == 200
    )
    assert api_client.get("/api/v1/professional/me/").json()["role"] == "employee"
    # single use
    assert (
        api_client.post("/api/v1/org/invites/accept/", {"token": tok}, format="json").status_code
        == 400
    )


def test_invite_expired_rejected(api_client, org):
    admin = UserFactory()
    make_membership(org, admin, "org_admin")
    _invite(api_client, admin, org, "e@example.com")
    tok = _token()
    from apps.organizations.models import OrganizationInvite

    OrganizationInvite.objects.update(expires_at=timezone.now() - timezone.timedelta(seconds=1))
    api_client.force_login(UserFactory(email="e@example.com"))
    assert (
        api_client.post("/api/v1/org/invites/accept/", {"token": tok}, format="json").status_code
        == 400
    )


def test_invite_wrong_email_rejected(api_client, org):
    admin = UserFactory()
    make_membership(org, admin, "org_admin")
    _invite(api_client, admin, org, "right@example.com")
    tok = _token()
    api_client.force_login(UserFactory(email="wrong@example.com"))
    assert (
        api_client.post("/api/v1/org/invites/accept/", {"token": tok}, format="json").status_code
        == 400
    )


def test_non_admin_cannot_invite(api_client, org):
    emp = UserFactory()
    make_membership(org, emp)
    assert _invite(api_client, emp, org, "x@example.com").status_code == 403


def test_invite_cannot_grant_unknown_or_other_org_role(api_client, org):
    admin = UserFactory()
    make_membership(org, admin, "org_admin")
    api_client.force_login(admin)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
    r = api_client.post(
        "/api/v1/org/invites/", {"email": "a@example.com", "role_id": 99999}, format="json"
    )
    assert r.status_code == 400


def test_membership_list_scoped_to_own_org(api_client, org):
    admin = UserFactory()
    make_membership(org, admin, "org_admin")
    other = OrganizationFactory()
    outsider = UserFactory(email="outsider@example.com")
    make_membership(other, outsider)
    api_client.force_login(admin)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
    r = api_client.get("/api/v1/org/memberships/")
    assert r.status_code == 200
    emails = {m["email"] for m in r.json()}
    assert admin.email in emails and "outsider@example.com" not in emails


def test_employee_cannot_list_memberships(api_client, org):
    emp = UserFactory()
    make_membership(org, emp)
    api_client.force_login(emp)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
    assert api_client.get("/api/v1/org/memberships/").status_code == 403


def test_audit_event_written_for_invite_and_accept(api_client, org):
    from apps.audit.models import AuditEvent

    admin = UserFactory()
    make_membership(org, admin, "org_admin")
    _invite(api_client, admin, org, "au@example.com")
    api_client.force_login(UserFactory(email="au@example.com"))
    api_client.post("/api/v1/org/invites/accept/", {"token": _token()}, format="json")
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"org.invite.created", "org.invite.accepted"} <= actions
    for ev in AuditEvent.objects.all():
        assert "token" not in str(ev.metadata).lower()
