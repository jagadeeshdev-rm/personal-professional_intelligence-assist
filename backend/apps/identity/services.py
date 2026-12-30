from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import EmailVerificationToken, User
from .tokens import hash_token, new_token


class VerificationError(Exception):
    pass


def send_verification_email(user: User) -> None:
    raw, hashed = new_token()
    EmailVerificationToken.objects.create(
        user=user,
        token_hash=hashed,
        expires_at=timezone.now() + timedelta(hours=settings.EMAIL_VERIFICATION_TTL_HOURS),
    )
    link = f"{settings.FRONTEND_URL}/verify-email?token={raw}"
    send_mail(
        "Verify your email",
        f"Confirm your email address:\n{link}\n",
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
    )


@transaction.atomic
def verify_email(raw_token: str) -> User:
    try:
        t = (
            EmailVerificationToken.objects.select_for_update()
            .select_related("user")
            .get(token_hash=hash_token(raw_token))
        )
    except EmailVerificationToken.DoesNotExist as e:
        raise VerificationError("invalid token") from e
    if t.used_at or t.expires_at <= timezone.now():
        raise VerificationError("invalid token")
    t.used_at = timezone.now()
    t.save(update_fields=["used_at"])
    t.user.is_email_verified = True
    t.user.save(update_fields=["is_email_verified"])
    return t.user
