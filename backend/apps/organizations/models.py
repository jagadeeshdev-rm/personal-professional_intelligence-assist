from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Organization(models.Model):
    """Single org enabled in release 1; every professional table is org-scoped so more can follow."""

    name = models.CharField(max_length=200)
    status = models.CharField(max_length=16, default="active")
    timezone = models.CharField(max_length=64, default="UTC")
    created_at = models.DateTimeField(auto_now_add=True)


class Department(models.Model):
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="departments"
    )
    name = models.CharField(max_length=200)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="uniq_dept_name_org")
        ]


class Permission(models.Model):
    key = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True)


class Role(models.Model):
    """organization NULL => system role."""

    organization = models.ForeignKey(
        Organization, null=True, blank=True, on_delete=models.CASCADE, related_name="roles"
    )
    key = models.CharField(max_length=50)
    name = models.CharField(max_length=100)
    permissions = models.ManyToManyField(Permission, through="RolePermission", related_name="roles")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "key"], name="uniq_role_key_org")
        ]


class RolePermission(models.Model):
    role = models.ForeignKey(Role, on_delete=models.CASCADE)
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uniq_role_perm")
        ]


class MembershipStatus(models.TextChoices):
    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ENDED = "ended"


class OrganizationMembership(models.Model):
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="memberships")
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="memberships"
    )
    status = models.CharField(
        max_length=16, choices=MembershipStatus.choices, default=MembershipStatus.ACTIVE
    )
    # MySQL has no partial unique index: 1 while active, NULL otherwise (NULLs never collide).
    active_marker = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    joined_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user", "active_marker"], name="uniq_active_membership"
            )
        ]

    def save(self, *args, **kwargs):
        self.active_marker = 1 if self.status == MembershipStatus.ACTIVE else None
        super().save(*args, **kwargs)


class ReportingRelationship(models.Model):
    manager = models.ForeignKey(
        OrganizationMembership, on_delete=models.CASCADE, related_name="subordinate_links"
    )
    subordinate = models.ForeignKey(
        OrganizationMembership, on_delete=models.CASCADE, related_name="manager_links"
    )
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField(null=True, blank=True)

    def clean(self):
        if self.manager_id == self.subordinate_id:
            raise ValidationError("manager and subordinate must differ")
        if self.manager.organization_id != self.subordinate.organization_id:
            raise ValidationError("relationship must stay within one organization")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class OrganizationInvite(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="invites")
    email = models.EmailField()
    role = models.ForeignKey(Role, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
