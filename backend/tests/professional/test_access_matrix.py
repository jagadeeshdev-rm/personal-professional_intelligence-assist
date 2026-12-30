import pytest

from tests.factories import as_workspace, build_world, make_project, make_task

pytestmark = pytest.mark.django_db
PRO = "/api/v1/professional"
MGR = "/api/v1/manager"

# who (row) may view which employee's professional dashboard (col). Reporting graph:
# dm_a -> lead -> emp1 ; emp2 in Dept A without reporting line ; emp3 in Dept B.
MATRIX = {
    "admin": {"emp1": 200, "emp2": 200, "emp3": 200},
    "exec_": {"emp1": 200, "emp2": 200, "emp3": 200},
    "dm_a": {"emp1": 200, "emp2": 200, "emp3": 404},
    "lead": {"emp1": 200, "emp2": 404, "emp3": 404},
    "emp1": {"emp1": 404, "emp2": 404, "emp3": 404},  # employees have no manager view
    "emp2": {"emp1": 404, "emp2": 404, "emp3": 404},
}


@pytest.fixture
def w():
    w = build_world()
    w.proj_a = make_project(w, owner=w.m_dm_a, members=[w.m_emp1, w.m_emp2])
    w.proj_b = make_project(w, owner=w.m_dm_a, members=[w.m_emp3])
    w.t1 = make_task(w, w.proj_a, w.m_emp1, title="T1")
    w.t2 = make_task(w, w.proj_a, w.m_emp2, title="T2")
    w.t3 = make_task(w, w.proj_b, w.m_emp3, title="T3")
    return w


@pytest.mark.parametrize("viewer", MATRIX)
@pytest.mark.parametrize("target", ["emp1", "emp2", "emp3"])
def test_manager_dashboard_access_matrix(api_client, w, viewer, target):
    as_workspace(api_client, getattr(w, viewer), "professional")
    m = getattr(w, f"m_{target}")
    r = api_client.get(f"{MGR}/members/{m.id}/dashboard/")
    expected = MATRIX[viewer][target]
    assert r.status_code in ({expected} | ({403} if expected == 404 else set())), (
        viewer,
        target,
        r.status_code,
    )
    if expected == 404:
        assert "T1" not in r.content.decode() or target == "emp1"


def test_candidate_has_no_professional_access(api_client, w):
    as_workspace(api_client, w.cand, "professional")  # active membership => can select
    for url in (
        f"{PRO}/tasks/",
        f"{PRO}/projects/",
        f"{MGR}/members/",
        f"{MGR}/members/{w.m_emp1.id}/dashboard/",
    ):
        assert api_client.get(url).status_code == 403, url


@pytest.mark.parametrize(
    "viewer,visible",
    [
        ("emp1", {"T1"}),
        ("emp2", {"T2"}),
        ("emp3", {"T3"}),
        (
            "lead",
            {"T1", "T2"},
        ),  # reporting line (emp1) + project lead of proj_a? lead leads nothing: see below
        ("dm_a", {"T1", "T2"}),
        ("exec_", {"T1", "T2", "T3"}),
        ("admin", {"T1", "T2", "T3"}),
    ],
)
def test_task_list_scoped_by_role(api_client, w, viewer, visible):
    if viewer == "lead":
        visible = {"T1"}  # lead is not a project lead in this fixture
    as_workspace(api_client, getattr(w, viewer), "professional")
    titles = {t["title"] for t in api_client.get(f"{PRO}/tasks/").json()}
    assert titles == visible


def test_project_lead_sees_member_tasks_in_led_project_only(api_client, w):
    from apps.projects.models import ProjectMember

    ProjectMember.objects.filter(project=w.proj_a, membership=w.m_emp2).update(project_role="lead")
    # emp2 now leads proj_a: sees emp1's task there, but not other projects, and not as org-wide
    as_workspace(api_client, w.emp2, "professional")
    titles = {t["title"] for t in api_client.get(f"{PRO}/tasks/").json()}
    assert titles == {"T1", "T2"}
    assert api_client.get(f"{PRO}/tasks/{w.t3.id}/").status_code == 404


def test_task_detail_idor_across_employees_and_orgs(api_client, w):
    from tests.factories import OrganizationFactory, UserFactory, make_membership

    org2 = OrganizationFactory()
    m2 = make_membership(org2, UserFactory(), "executive")
    u2 = m2.user
    as_workspace(api_client, u2, "professional")
    assert api_client.get(f"{PRO}/tasks/{w.t1.id}/").status_code == 404
    assert api_client.get(f"{PRO}/tasks/").json() == []
    assert api_client.get(f"{PRO}/projects/").json() == []
    assert api_client.get(f"{MGR}/members/{w.m_emp1.id}/dashboard/").status_code in (403, 404)
    assert api_client.get("/api/v1/org/memberships/").json()[0]["email"] == u2.email


def test_ended_reporting_relationship_removes_access(api_client, w):
    from django.utils import timezone

    from apps.organizations.models import ReportingRelationship

    as_workspace(api_client, w.lead, "professional")
    assert api_client.get(f"{MGR}/members/{w.m_emp1.id}/dashboard/").status_code == 200
    ReportingRelationship.objects.filter(manager=w.m_lead, subordinate=w.m_emp1).update(
        valid_to=timezone.now() - timezone.timedelta(seconds=1)
    )
    assert api_client.get(f"{MGR}/members/{w.m_emp1.id}/dashboard/").status_code == 404


def test_manager_members_list_matches_scope(api_client, w):
    as_workspace(api_client, w.lead, "professional")
    ids = {m["membership_id"] for m in api_client.get(f"{MGR}/members/").json()}
    assert ids == {w.m_emp1.id}
    as_workspace(api_client, w.dm_a, "professional")
    ids = {m["membership_id"] for m in api_client.get(f"{MGR}/members/").json()}
    assert ids == {w.m_lead.id, w.m_emp1.id, w.m_emp2.id}  # reporting line + department
    as_workspace(api_client, w.exec_, "professional")
    ids = {m["membership_id"] for m in api_client.get(f"{MGR}/members/").json()}
    assert w.m_emp3.id in ids and w.m_exec_.id not in ids


# ---------- manager view specifics ----------
def test_manager_dashboard_banner_identity_and_audit(api_client, w):
    from apps.audit.models import AuditEvent

    as_workspace(api_client, w.lead, "professional")
    r = api_client.get(f"{MGR}/members/{w.m_emp1.id}/dashboard/")
    d = r.json()
    assert d["banner"] == "Viewing professional workspace for emp1"
    assert d["viewer"]["email"] == w.lead.email  # manager's own identity, not the employee's
    assert d["employee"]["membership_id"] == w.m_emp1.id
    assert {t["title"] for t in d["tasks"]} == {"T1"}
    ev = AuditEvent.objects.get(action="manager.dashboard.view")
    assert ev.actor_id == w.lead.id and ev.object_ref == f"membership:{w.m_emp1.id}"
    assert ev.organization_id == w.org.id


def test_manager_view_is_read_only_and_session_is_managers(api_client, w):
    as_workspace(api_client, w.lead, "professional")
    url = f"{MGR}/members/{w.m_emp1.id}/dashboard/"
    for verb in ("post", "put", "patch", "delete"):
        assert getattr(api_client, verb)(url).status_code == 405
    assert api_client.get("/api/v1/me/").json()["email"] == w.lead.email


def test_reading_others_task_detail_is_audited_own_is_not(api_client, w):
    from apps.audit.models import AuditEvent

    as_workspace(api_client, w.emp1, "professional")
    api_client.get(f"{PRO}/tasks/{w.t1.id}/")
    assert not AuditEvent.objects.filter(action="task.view.other").exists()
    as_workspace(api_client, w.lead, "professional")
    api_client.get(f"{PRO}/tasks/{w.t1.id}/")
    assert AuditEvent.objects.filter(action="task.view.other", actor=w.lead).count() == 1


# ---------- org structure admin ----------
def test_org_structure_endpoints_permissions(api_client, w):
    as_workspace(api_client, w.emp1, "professional")
    assert (
        api_client.post("/api/v1/org/departments/", {"name": "X"}, format="json").status_code == 403
    )
    as_workspace(api_client, w.admin, "professional")
    d = api_client.post("/api/v1/org/departments/", {"name": "Ops"}, format="json")
    assert d.status_code == 201
    t = api_client.post(
        "/api/v1/org/teams/", {"name": "Core", "department_id": d.json()["id"]}, format="json"
    )
    assert t.status_code == 201
    r = api_client.post(
        "/api/v1/org/reporting-relationships/",
        {"manager_membership_id": w.m_lead.id, "subordinate_membership_id": w.m_emp2.id},
        format="json",
    )
    assert r.status_code == 201
    from apps.audit.models import AuditEvent

    assert AuditEvent.objects.filter(action="org.reporting.created").exists()
    as_workspace(api_client, w.lead, "professional")
    assert api_client.get(f"{MGR}/members/{w.m_emp2.id}/dashboard/").status_code == 200


def test_reporting_relationship_across_orgs_rejected(api_client, w):
    from tests.factories import OrganizationFactory, UserFactory, make_membership

    mo = make_membership(OrganizationFactory(), UserFactory())
    as_workspace(api_client, w.admin, "professional")
    r = api_client.post(
        "/api/v1/org/reporting-relationships/",
        {"manager_membership_id": w.m_lead.id, "subordinate_membership_id": mo.id},
        format="json",
    )
    assert r.status_code in (400, 404)


def test_project_creation_and_membership_rules(api_client, w):
    as_workspace(api_client, w.emp1, "professional")
    assert api_client.post(f"{PRO}/projects/", {"name": "P"}, format="json").status_code == 403
    as_workspace(api_client, w.lead, "professional")
    r = api_client.post(f"{PRO}/projects/", {"name": "P"}, format="json")
    assert r.status_code == 201
    pid = r.json()["id"]
    assert (
        api_client.post(
            f"{PRO}/projects/{pid}/members/",
            {"membership_id": w.m_emp1.id, "project_role": "member"},
            format="json",
        ).status_code
        == 201
    )
    from tests.factories import OrganizationFactory, UserFactory, make_membership

    foreign = make_membership(OrganizationFactory(), UserFactory())
    assert api_client.post(
        f"{PRO}/projects/{pid}/members/",
        {"membership_id": foreign.id, "project_role": "member"},
        format="json",
    ).status_code in (400, 404)
    m = api_client.post(
        f"{PRO}/projects/{pid}/milestones/",
        {"title": "Beta", "target_date": "2027-06-01"},
        format="json",
    )
    assert m.status_code == 201
    assert api_client.get(f"{PRO}/projects/{pid}/milestones/").json()[0]["title"] == "Beta"
