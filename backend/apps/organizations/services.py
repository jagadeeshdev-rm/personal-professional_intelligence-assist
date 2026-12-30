from datetime import timedelta
from types import SimpleNamespace

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.identity.tokens import hash_token, new_token

from .models import OrganizationInvite, OrganizationMembership


class InviteError(Exception):
    pass


def create_invite(*, ctx, actor, email, role, department=None) -> OrganizationInvite:
    raw, hashed = new_token()
    inv = OrganizationInvite.objects.create(
        organization_id=ctx.organization_id,
        email=email.strip().lower(),
        role=role,
        department=department,
        invited_by=actor,
        token_hash=hashed,
        expires_at=timezone.now() + timedelta(hours=settings.INVITE_TTL_HOURS),
    )
    link = f"{settings.FRONTEND_URL}/accept-invite?token={raw}"
    send_mail(
        "You are invited to join an organization",
        f"Accept your invitation:\n{link}\n",
        settings.DEFAULT_FROM_EMAIL,
        [inv.email],
    )
    record(
        actor=actor,
        action="org.invite.created",
        ctx=ctx,
        object_ref=f"invite:{inv.id}",
        metadata={"role": role.key},
    )
    return inv


@transaction.atomic
def accept_invite(*, user, raw_token) -> OrganizationMembership:
    try:
        inv = (
            OrganizationInvite.objects.select_for_update()
            .select_related("role")
            .get(token_hash=hash_token(raw_token))
        )
    except OrganizationInvite.DoesNotExist as e:
        raise InviteError("invalid invite") from e
    if (
        inv.accepted_at
        or inv.expires_at <= timezone.now()
        or inv.email.lower() != user.email.lower()
        or not user.is_email_verified
    ):
        raise InviteError("invalid invite")
    if OrganizationMembership.objects.filter(
        organization_id=inv.organization_id, user=user, status="active"
    ).exists():
        raise InviteError("already a member")
    m = OrganizationMembership.objects.create(
        organization_id=inv.organization_id,
        user=user,
        role=inv.role,
        department=inv.department,
        status="active",
        joined_at=timezone.now(),
    )
    inv.accepted_at = timezone.now()
    inv.save(update_fields=["accepted_at"])
    ctx = SimpleNamespace(
        workspace_type=SimpleNamespace(value="professional"),
        workspace_id=inv.organization_id,
        organization_id=inv.organization_id,
    )
    record(
        actor=user,
        action="org.invite.accepted",
        ctx=ctx,
        object_ref=f"membership:{m.id}",
        metadata={"role": inv.role.key},
    )
    return m
