import factory
from django.utils import timezone

PASSWORD = "S3cure-pass-phrase!"


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "identity.User"
        skip_postgeneration_save = True

    email = factory.Sequence(lambda n: f"user{n}@example.com")
    full_name = factory.Faker("name")
    is_email_verified = True

    @factory.post_generation
    def password(self, create, extracted, **kwargs):
        self.set_password(extracted or PASSWORD)
        if create:
            self.save()


class OrganizationFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "organizations.Organization"

    name = factory.Sequence(lambda n: f"Org {n}")
    timezone = "UTC"


def make_membership(org, user, role_key="employee", department=None, status="active"):
    from apps.organizations.models import OrganizationMembership, Role
    from apps.organizations.seed import ensure_system_roles

    ensure_system_roles()
    role = Role.objects.get(organization__isnull=True, key=role_key)
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        role=role,
        department=department,
        status=status,
        joined_at=timezone.now(),
    )


def make_personal_workspace(user, tz="UTC"):
    from apps.personal.models import PersonalWorkspace

    return PersonalWorkspace.objects.create(owner_user=user, timezone=tz)


def as_workspace(client, user, kind):
    client.force_login(user)
    r = client.post("/api/v1/workspaces/select/", {"workspace": kind}, format="json")
    assert r.status_code == 200, r.content
    return client


def build_world():
    """Org with two departments and a known reporting graph.

    admin, exec_, dm_a (dept A manager), lead (reports to dm_a; manages emp1),
    emp1 (reports to lead), emp2 (dept A, no reporting line), emp3 (dept B), cand.
    """
    from types import SimpleNamespace

    from apps.organizations.models import Department, ReportingRelationship

    org = OrganizationFactory()
    a = Department.objects.create(organization=org, name="Dept A")
    b = Department.objects.create(organization=org, name="Dept B")
    w = SimpleNamespace(org=org, dept_a=a, dept_b=b)
    spec = {
        "admin": ("org_admin", None),
        "exec_": ("executive", None),
        "dm_a": ("department_manager", a),
        "lead": ("team_lead", a),
        "emp1": ("employee", a),
        "emp2": ("employee", a),
        "emp3": ("employee", b),
        "cand": ("candidate", None),
    }
    for name, (role, dept) in spec.items():
        u = UserFactory(full_name=name)
        setattr(w, name, u)
        setattr(w, f"m_{name}", make_membership(org, u, role, department=dept))
    now = timezone.now() - timezone.timedelta(days=1)
    ReportingRelationship.objects.create(manager=w.m_lead, subordinate=w.m_emp1, valid_from=now)
    ReportingRelationship.objects.create(manager=w.m_dm_a, subordinate=w.m_lead, valid_from=now)
    return w


def make_project(w, owner=None, members=(), leads=(), **kw):
    from apps.projects.models import Project, ProjectMember

    p = Project.objects.create(
        organization=w.org, name=kw.pop("name", "Proj"), owner_membership=owner or w.m_lead, **kw
    )
    for m in members:
        ProjectMember.objects.create(project=p, membership=m, project_role="member")
    for m in leads:
        ProjectMember.objects.create(project=p, membership=m, project_role="lead")
    return p


def make_task(w, project, assignee=None, status="assigned", due_in_days=7, **kw):
    from apps.professional_tasks.models import Task

    due = timezone.now() + timezone.timedelta(days=due_in_days)
    return Task.objects.create(
        organization=w.org,
        project=project,
        title=kw.pop("title", "Task"),
        assignee=assignee,
        created_by=kw.pop("created_by", w.m_lead),
        status=status,
        original_due_at=due,
        due_at=due,
        estimate_minutes=kw.pop("estimate_minutes", 60),
        acceptance_criteria=kw.pop("acceptance_criteria", "done when done"),
        **kw,
    )
