"""Organizational Access Engine: who may see which professional records.

RBAC (permission keys) + relationship (reporting line) + department scope + project membership.
Every queryset starts with organization_id. Imports professional models only (never personal).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Q
from django.utils import timezone


@dataclass
class Scope:
    org_id: int
    membership_id: int
    perms: frozenset
    org_wide: bool = False
    report_ids: set = field(default_factory=set)  # reporting line + department members
    led_project_ids: set = field(default_factory=set)

    # ---- members ----
    def visible_member_ids(self) -> set:
        """Other members whose professional work the actor may see (self excluded)."""
        from apps.organizations.models import OrganizationMembership
        from apps.projects.models import ProjectMember

        if self.org_wide:
            ids = set(
                OrganizationMembership.objects.filter(
                    organization_id=self.org_id, status="active"
                ).values_list("id", flat=True)
            )
        else:
            ids = set(self.report_ids)
            ids |= set(
                ProjectMember.objects.filter(
                    project_id__in=self.led_project_ids, project__organization_id=self.org_id
                ).values_list("membership_id", flat=True)
            )
        ids.discard(self.membership_id)
        return ids

    def visible_members(self):
        from apps.organizations.models import OrganizationMembership

        return OrganizationMembership.objects.filter(
            organization_id=self.org_id, status="active", id__in=self.visible_member_ids()
        ).select_related("user", "role", "department")

    # ---- tasks / projects ----
    def visible_tasks(self):
        from apps.professional_tasks.models import Task

        qs = Task.objects.filter(organization_id=self.org_id)
        if self.org_wide:
            return qs
        return qs.filter(
            Q(assignee_id=self.membership_id)
            | Q(assignee_id__in=self.report_ids)
            | Q(project_id__in=self.led_project_ids)
        )

    def visible_projects(self):
        from apps.projects.models import Project

        qs = Project.objects.filter(organization_id=self.org_id)
        if self.org_wide:
            return qs
        return qs.filter(
            Q(owner_membership_id=self.membership_id)
            | Q(members__membership_id=self.membership_id)
            | Q(members__membership_id__in=self.report_ids)
        ).distinct()

    def can_assign(self, project, assignee_id: int) -> bool:
        """Assignee must be a member of the project and within the actor's authority."""
        from apps.projects.models import ProjectMember

        if not ProjectMember.objects.filter(project=project, membership_id=assignee_id).exists():
            return False
        return (
            self.org_wide
            or assignee_id == self.membership_id
            or assignee_id in self.report_ids
            or project.id in self.led_project_ids
            or project.owner_membership_id == self.membership_id
        )


def reporting_line_ids(manager_membership_id: int, org_id: int) -> set:
    """Active reports of a manager, transitively."""
    from apps.organizations.models import ReportingRelationship

    now = timezone.now()
    seen: set = set()
    frontier = {manager_membership_id}
    while frontier:
        rows = ReportingRelationship.objects.filter(
            manager_id__in=frontier, manager__organization_id=org_id, valid_from__lte=now
        ).filter(Q(valid_to__isnull=True) | Q(valid_to__gt=now))
        nxt = set(rows.values_list("subordinate_id", flat=True)) - seen - {manager_membership_id}
        seen |= nxt
        frontier = nxt
    return seen


def scope_for(ctx) -> Scope:
    from apps.organizations.models import Department, OrganizationMembership
    from apps.projects.models import ProjectMember

    perms = ctx.permission_keys
    sc = Scope(org_id=ctx.organization_id, membership_id=ctx.membership_id, perms=perms)
    sc.org_wide = "professional.view_org_wide" in perms
    if "professional.view_reports" in perms:
        sc.report_ids |= reporting_line_ids(ctx.membership_id, ctx.organization_id)
    me = OrganizationMembership.objects.get(id=ctx.membership_id)
    if "professional.view_department" in perms and me.department_id:
        ids, frontier = {me.department_id}, {me.department_id}
        while frontier:
            kids = (
                set(
                    Department.objects.filter(
                        organization_id=ctx.organization_id, parent_id__in=frontier
                    ).values_list("id", flat=True)
                )
                - ids
            )
            ids |= kids
            frontier = kids
        sc.report_ids |= set(
            OrganizationMembership.objects.filter(
                organization_id=ctx.organization_id, status="active", department_id__in=ids
            ).values_list("id", flat=True)
        )
    sc.report_ids.discard(ctx.membership_id)
    sc.led_project_ids = set(
        ProjectMember.objects.filter(
            membership_id=ctx.membership_id,
            project_role="lead",
            project__organization_id=ctx.organization_id,
        ).values_list("project_id", flat=True)
    )
    return sc
