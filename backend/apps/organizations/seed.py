"""System roles + permission catalogue. Idempotent. No role ever grants personal-data access."""

from .models import Permission, Role, RolePermission

PERMISSIONS = {
    "org.configure": "Configure organization, departments, roles",
    "org.invite": "Invite members",
    "org.view_members": "List organization memberships",
    "professional.view_own": "View own professional dashboard",
    "professional.view_reports": "View direct/indirect reports within granted scope",
    "professional.view_department": "View members of own department",
    "professional.view_org_wide": "View organization-wide professional data",
    "professional.manage_projects": "Create projects and manage membership",
    "professional.manage_tasks": "Create, assign and update tasks in scope",
    "professional.review": "Review submitted work in scope",
    "professional.approve": "Approve high-impact professional changes within scope",
}

_OWN = "professional.view_own"
ROLES = {
    "org_admin": (
        "Organization Admin",
        [
            "org.configure",
            "org.invite",
            "org.view_members",
            _OWN,
            "professional.view_reports",
            "professional.view_org_wide",
            "professional.manage_projects",
            "professional.manage_tasks",
        ],
    ),
    "executive": (
        "Executive / Director",
        [
            "org.view_members",
            _OWN,
            "professional.view_reports",
            "professional.view_org_wide",
            "professional.manage_projects",
            "professional.manage_tasks",
            "professional.review",
            "professional.approve",
        ],
    ),
    "department_manager": (
        "Department Manager",
        [
            _OWN,
            "professional.view_reports",
            "professional.view_department",
            "professional.manage_projects",
            "professional.manage_tasks",
            "professional.review",
            "professional.approve",
        ],
    ),
    "team_lead": (
        "Team Lead",
        [
            _OWN,
            "professional.view_reports",
            "professional.manage_projects",
            "professional.manage_tasks",
            "professional.review",
            "professional.approve",  # deadline changes of their own team, within reporting scope
        ],
    ),
    "employee": ("Employee", [_OWN]),
    "candidate": ("Candidate / External", []),
}


def ensure_system_roles() -> None:
    perms = {
        k: Permission.objects.get_or_create(key=k, defaults={"description": d})[0]
        for k, d in PERMISSIONS.items()
    }
    for key, (name, keys) in ROLES.items():
        role, _ = Role.objects.get_or_create(organization=None, key=key, defaults={"name": name})
        for k in keys:
            RolePermission.objects.get_or_create(role=role, permission=perms[k])
