from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.identity.models import User
from apps.organizations.models import Organization, OrganizationMembership, Role
from apps.organizations.seed import ensure_system_roles


class Command(BaseCommand):
    help = "Create the organization and make an existing verified user its admin."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--admin-email", required=True)
        parser.add_argument("--timezone", default="UTC")

    def handle(self, *a, **o):
        if Organization.objects.exists():
            raise CommandError("Single-organization mode: an organization already exists.")
        user = User.objects.filter(email__iexact=o["admin_email"]).first()
        if not user:
            raise CommandError("Admin user must register first.")
        if user.account_type == "personal":
            raise CommandError("That user is a personal account; register as Professional.")
        ensure_system_roles()
        org = Organization.objects.create(name=o["name"], timezone=o["timezone"])
        OrganizationMembership.objects.create(
            organization=org,
            user=user,
            role=Role.objects.get(organization__isnull=True, key="org_admin"),
            joined_at=timezone.now(),
        )
        self.stdout.write(f"Created organization {org.id}")
