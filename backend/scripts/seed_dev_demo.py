import django
from django.utils import timezone
from apps.identity.models import User
from apps.organizations.models import *
from apps.organizations.seed import ensure_system_roles
from apps.projects.models import Project, ProjectMember
from apps.professional_tasks.models import Task
from apps.personal.models import PersonalWorkspace, PersonalTask
ensure_system_roles()
org = Organization.objects.first() or Organization.objects.create(name="Acme")
def mk(email, name, role):
    u, _ = User.objects.get_or_create(email=email, defaults={"full_name": name, "is_email_verified": True})
    u.set_password("Demo-pass-12345!"); u.is_email_verified = True; u.save()
    m, _ = OrganizationMembership.objects.get_or_create(organization=org, user=u, status="active",
        defaults={"role": Role.objects.get(organization=None, key=role), "joined_at": timezone.now()})
    return u, m
_, mm = mk("manager@demo.test", "Maya Manager", "team_lead")
_, me = mk("emp@demo.test", "Eli Employee", "employee")
ReportingRelationship.objects.get_or_create(manager=mm, subordinate=me, defaults={"valid_from": timezone.now() - timezone.timedelta(days=1)})
p, _ = Project.objects.get_or_create(organization=org, name="Website revamp", defaults={"owner_membership": mm})
ProjectMember.objects.get_or_create(project=p, membership=me)
due = timezone.now() + timezone.timedelta(days=5)
Task.objects.get_or_create(organization=org, project=p, title="Build landing page", defaults=dict(assignee=me, created_by=mm, status="in_progress", original_due_at=due, due_at=due, estimate_minutes=120, acceptance_criteria="Lighthouse > 90"))
u = User.objects.get(email="emp@demo.test")
ws, _ = PersonalWorkspace.objects.get_or_create(owner_user=u, defaults={"timezone": "Asia/Kolkata"})
PersonalTask.objects.get_or_create(workspace=ws, title="Private: call dentist", defaults={"planned_date": timezone.now().date(), "current_date": timezone.now().date()})
print("seeded")
