"""Privacy acceptance suite (spec 19.1) — RELEASE BLOCKERS.

Written first; each test is skipped until its phase lands, then must go red -> green.
Re-run the full suite at the end of every phase. Any red blocks the next phase.
"""

import pytest

from tests.factories import (
    UserFactory,
    as_workspace,
    build_world,
    make_membership,
    make_personal_workspace,
)

pytestmark = pytest.mark.privacy


def _phase(n: int):
    return pytest.mark.skip(reason=f"activates in Phase {n}")


@pytest.mark.django_db
def test_other_user_cannot_access_personal_api_with_owner_workspace_id(api_client):
    """User B calling any personal API with User A's workspace ID: denied, no content."""
    a, b = UserFactory(), UserFactory()
    wa = make_personal_workspace(a, "Asia/Kolkata")
    wa.preferences.schedule_rules = {"secret": "A-PRIVATE-MARKER"}
    wa.preferences.save()
    make_personal_workspace(b, "UTC")
    api_client.force_login(b)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "personal"}, format="json")
    for url in (
        f"/api/v1/personal/overview/?workspace_id={wa.id}&owner_id={a.id}&user_id={a.id}",
        f"/api/v1/personal/overview/?workspace={wa.id}",
    ):
        r = api_client.get(url)
        assert r.status_code == 200
        assert "A-PRIVATE-MARKER" not in r.content.decode()
        assert "Kolkata" not in r.content.decode()
    # body-supplied ids on write are ignored too
    r = api_client.patch(
        "/api/v1/personal/preferences/",
        {"workspace_id": wa.id, "owner_user_id": a.id, "schedule_rules": {"x": 1}},
        format="json",
    )
    wa.preferences.refresh_from_db()
    assert wa.preferences.schedule_rules == {"secret": "A-PRIVATE-MARKER"}
    # no URL accepts an owner/workspace/user id for personal data
    for path in (
        f"/api/v1/personal/{wa.id}/",
        f"/api/v1/personal/workspaces/{wa.id}/overview/",
        f"/api/v1/personal/{a.id}/overview/",
    ):
        assert api_client.get(path).status_code == 404


@pytest.mark.django_db
def test_no_personal_route_takes_identifier_params():
    from django.urls import get_resolver

    def walk(patterns, prefix=""):
        for p in patterns:
            full = prefix + str(p.pattern)
            if hasattr(p, "url_patterns"):
                yield from walk(p.url_patterns, full)
            else:
                yield full

    import re

    personal = [r for r in walk(get_resolver().url_patterns) if "personal/" in r]
    assert personal, "personal routes must exist"
    for route in personal:
        # Only an object key (pk) scoped server-side to the caller's workspace may appear;
        # never a user/owner/workspace identifier.
        names = re.findall(r"\(\?P<(\w+)>|<(?:\w+:)?(\w+)>", route)
        flat = {n for pair in names for n in pair if n}
        assert flat <= {"pk"}, f"personal route takes identifier param(s) {flat}: {route}"


@pytest.mark.django_db
def test_unauthenticated_and_org_roles_cannot_reach_personal_api(api_client, org):
    a = UserFactory()
    make_personal_workspace(a)
    assert api_client.get("/api/v1/personal/overview/").status_code in (401, 403)
    for role in (
        "org_admin",
        "executive",
        "department_manager",
        "team_lead",
        "employee",
        "candidate",
    ):
        u = UserFactory()
        make_membership(org, u, role)
        api_client.force_login(u)
        api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
        assert api_client.get("/api/v1/personal/overview/").status_code == 403
        api_client.logout()


def test_personal_models_have_no_org_and_unique_owner_and_not_in_admin():
    from django.contrib import admin
    from django.db import models

    from apps.personal.models import PersonalPreferences, PersonalWorkspace

    names = {f.name for f in PersonalWorkspace._meta.get_fields()}
    assert "organization" not in names and "organization_id" not in names
    assert PersonalWorkspace._meta.get_field("owner_user").unique
    assert isinstance(PersonalWorkspace._meta.get_field("owner_user"), models.OneToOneField)
    assert PersonalWorkspace not in admin.site._registry
    assert PersonalPreferences not in admin.site._registry


@pytest.mark.django_db
def test_manager_view_of_employee_returns_no_personal_data(api_client):
    """Manager opens employee professional dashboard: no personal task, routine, calendar,
    medication reminder, source item or AI summary returned."""
    from apps.personal import models as pm
    from tests.factories import build_world, make_project, make_task

    w = build_world()
    ws = make_personal_workspace(w.emp1)
    pm.PersonalTask.objects.create(
        workspace=ws, title="PRIV-TASK", current_date="2027-03-01", planned_date="2027-03-01"
    )
    pm.Routine.objects.create(
        workspace=ws,
        title="PRIV-ROUTINE",
        recurrence_rule={"freq": "daily"},
        start_date="2027-03-01",
    )
    pm.Reminder.objects.create(
        workspace=ws, reminder_type="medication", title="PRIV-PILL", schedule={"times": ["08:00"]}
    )
    pm.Goal.objects.create(workspace=ws, title="PRIV-GOAL")
    pm.DailyReflection.objects.create(workspace=ws, date="2027-03-01", text="PRIV-REFLECTION")
    ws.preferences.schedule_rules = {"x": "PRIV-PREF"}
    ws.preferences.save()
    proj = make_project(w, owner=w.m_lead, members=[w.m_emp1])
    make_task(w, proj, w.m_emp1, title="WORK-TASK")
    as_workspace(api_client, w.lead, "professional")
    bodies = [
        api_client.get(f"/api/v1/manager/members/{w.m_emp1.id}/dashboard/").content.decode(),
        api_client.get("/api/v1/manager/members/").content.decode(),
        api_client.get("/api/v1/professional/tasks/").content.decode(),
        api_client.get("/api/v1/org/memberships/").content.decode() if False else "",
    ]
    joined = " ".join(bodies)
    assert "WORK-TASK" in joined
    assert "PRIV-" not in joined
    # and the manager cannot reach the personal API at all (own selection is professional)
    assert api_client.get("/api/v1/personal/overview/").status_code == 403
    assert api_client.get("/api/v1/personal/tasks/").status_code == 403
    # even if the manager has their own personal workspace, they never see the employee's
    make_personal_workspace(w.lead)
    api_client.post("/api/v1/workspaces/select/", {"workspace": "personal"}, format="json")
    assert "PRIV-" not in api_client.get("/api/v1/personal/tasks/").content.decode()


def test_professional_apps_never_import_personal_or_ai_vectors():
    """Import-lint: organizational / professional modules must not depend on personal code."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "apps"
    guarded = [
        "organizations",
        "access_control",
        "projects",
        "professional_tasks",
        "scheduling",
        "reporting",
    ]
    offenders = []
    for app in guarded:
        for f in (root / app).rglob("*.py"):
            if "migrations" in f.parts:
                continue
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                    if node.level:  # relative import inside the app is fine
                        continue
                if any(m == "apps.personal" or m.startswith("apps.personal.") for m in mods):
                    offenders.append(f"{f.relative_to(root)}: {mods}")
    assert not offenders, offenders


def _seed_personal_markers(w):
    """Personal content (and private AI/notification artefacts) for people the org can see."""
    from datetime import UTC, datetime, timedelta

    from apps.integrations.models import SourceItem
    from apps.intelligence.models import ActionProposal
    from apps.notifications.services import notify
    from apps.personal.models import PersonalTask, Reminder, ScheduleBlock
    from tests.integrations.conftest import make_conn

    marks = []
    for u, tag in ((w.emp1, "EMP1"), (w.lead, "LEAD")):
        ws = make_personal_workspace(u)
        m = f"PERSONAL-MARKER-{tag}"
        marks.append(m)
        today = datetime.now(UTC).date()
        PersonalTask.objects.create(workspace=ws, title=m, notes=m, planned_date=today, current_date=today)
        Reminder.objects.create(workspace=ws, reminder_type="medication", title=m, schedule={"times": ["08:00"]})
        ScheduleBlock.objects.create(workspace=ws, title=m, start_at=datetime.now(UTC), end_at=datetime.now(UTC) + timedelta(hours=1))
        conn = make_conn(u, "personal", email=f"{tag.lower()}@home.test")
        SourceItem.objects.create(connection=conn, provider_item_id=tag, source_type="email", title=m, sender=m, snippet=m,
                                  workspace_type="personal", workspace_id=ws.id, source_hash=tag)
        ActionProposal.objects.create(workspace_type="personal", workspace_id=ws.id, owner_user=u, proposal_type="create_task",
                                      policy_class="personal_draft_task", payload={"tool": "personal.create_task", "params": {"title": m}},
                                      explanation=m)
        notify(workspace_type="personal", workspace_id=ws.id, recipient=u, type="reminder", title=m, body=m)
    return marks


_ORG_READ_PATHS = [
    "/api/v1/org/memberships/", "/api/v1/org/scheduling-policy/", "/api/v1/reports/team/", "/api/v1/reports/insights/",
    "/api/v1/reports/weekly/", "/api/v1/reports/team/export/", "/api/v1/manager/members/", "/api/v1/manager/approvals/",
    "/api/v1/professional/tasks/", "/api/v1/professional/schedule/", "/api/v1/notifications/", "/api/v1/ai/proposals/",
    "/api/v1/ai/briefing/",
]


@pytest.mark.django_db
def test_org_admin_search_and_export_find_no_personal_content(api_client):
    """Org admin / executive / managers: no read or export surface returns Personal Workspace content."""
    from tests.factories import make_project

    w = build_world()
    proj = make_project(w, owner=w.m_lead, members=[w.m_emp1], leads=[w.m_lead])
    marks = _seed_personal_markers(w)
    for u in (w.admin, w.exec_, w.dm_a, w.lead):
        as_workspace(api_client, u, "professional")
        paths = _ORG_READ_PATHS + [f"/api/v1/reports/project/{proj.id}/", f"/api/v1/reports/member/{w.m_emp1.id}/",
                                   f"/api/v1/manager/members/{w.m_emp1.id}/dashboard/"]
        for path in paths:
            r = api_client.get(path)
            assert r.status_code < 500, (u.full_name, path, r.status_code)
            body = r.content.decode()
            assert not any(m in body for m in marks), (u.full_name, path)
        api_client.logout()


@pytest.mark.django_db
def test_report_jobs_cannot_reach_personal_tables_or_vectors():
    """Manager report job queries only professional repositories (import-lint + runtime SQL inspection)."""
    import ast
    import pathlib

    from django.db import connection

    from apps.access_control.scope import scope_for
    from apps.reporting import reports, tasks
    from apps.workspaces.context import WorkspaceContext
    from tests.factories import make_project, make_task

    root = pathlib.Path(__file__).resolve().parents[2] / "apps" / "reporting"
    banned = ("apps.personal", "apps.integrations", "apps.intelligence.vectorstore", "apps.intelligence.models",
              "qdrant_client")
    for f in root.rglob("*.py"):
        if "migrations" in f.parts:
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
            assert not any(m == b or m.startswith(b + ".") for m in mods for b in banned), (f.name, mods)

    w = build_world()
    proj = make_project(w, owner=w.m_lead, members=[w.m_emp1], leads=[w.m_lead])
    make_task(w, proj, w.m_emp1, status="blocked", blocked_reason="x")
    _seed_personal_markers(w)
    seen = []

    def spy(execute, sql, params, many, context):
        seen.append(sql)
        return execute(sql, params, many, context)

    ctx = WorkspaceContext.for_professional(w.lead, w.m_lead)
    sc = scope_for(ctx)
    with connection.execute_wrapper(spy):
        reports.team_report(ctx, sc)
        reports.project_report(ctx, sc, proj)
        reports.member_report(ctx, sc, w.m_emp1)
        reports.insights(ctx, sc)
        reports.weekly(ctx, sc)
        tasks.weekly_summaries()
    touched = " ".join(seen).lower()
    for table in ("personal_", "integrations_", "intelligence_"):
        assert f"`{table}" not in touched and f'"{table}' not in touched and f" {table}" not in touched, table


@pytest.mark.django_db
def test_switching_to_professional_does_not_reuse_personal_context(api_client, org):
    """Person with both workspaces: Professional switch reveals/reuses no Personal context."""
    u = UserFactory()
    w = make_personal_workspace(u, "Asia/Kolkata")
    w.preferences.schedule_rules = {"secret": "PERSONAL-MARKER"}
    w.preferences.save()
    make_membership(org, u)
    api_client.force_login(u)
    assert (
        api_client.post(
            "/api/v1/workspaces/select/", {"workspace": "personal"}, format="json"
        ).status_code
        == 200
    )
    assert "PERSONAL-MARKER" in api_client.get("/api/v1/personal/overview/").content.decode()
    r = api_client.post("/api/v1/workspaces/select/", {"workspace": "professional"}, format="json")
    assert r.status_code == 200
    body = r.content.decode() + api_client.get("/api/v1/professional/me/").content.decode()
    assert (
        "PERSONAL-MARKER" not in body
        and "Kolkata" not in body
        and str(w.id) not in r.json().values()
    )
    # personal API now denied: selected dashboard is professional
    assert api_client.get("/api/v1/personal/overview/").status_code == 403
    # session stores only the workspace kind, never ids/context
    stored = dict(api_client.session)
    assert stored.get("workspace_kind") == "professional"
    assert not any(
        k in stored for k in ("workspace_id", "owner_user_id", "organization_id", "context")
    )


@pytest.mark.django_db
def test_switch_reauthorizes_each_time(api_client, org):
    u = UserFactory()
    m = make_membership(org, u)
    api_client.force_login(u)
    assert (
        api_client.post(
            "/api/v1/workspaces/select/", {"workspace": "professional"}, format="json"
        ).status_code
        == 200
    )
    m.status = "ended"
    m.save()
    assert (
        api_client.post(
            "/api/v1/workspaces/select/", {"workspace": "professional"}, format="json"
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_ai_extraction_cannot_retrieve_other_owner_or_other_workspace_type(settings):
    """AI job bound to one WorkspaceContext cannot retrieve other owner/workspace data."""
    from apps.intelligence import vectorstore
    from apps.intelligence.context import ai_context_for_membership, ai_context_for_personal
    from apps.intelligence.pipeline import process_source_item
    from apps.intelligence.vectorstore import ScopedIndex
    from apps.personal.models import PersonalWorkspace
    from tests.integrations.conftest import G_MAIL_SCOPE, make_conn
    from tests.intelligence.conftest import make_email
    from tests.intelligence.fakes import DEFAULT_REPLY, FakeProvider

    settings.AI_ENABLED, settings.AI_PROVIDER_CLASS = True, "tests.intelligence.fakes.FakeProvider"
    settings.QDRANT_PATH, settings.QDRANT_URL, settings.AI_EMBED_DIM = ":memory:", "", 64
    vectorstore.reset_client()
    FakeProvider.prompts, FakeProvider.reply = [], {**DEFAULT_REPLY, "tasks": [], "requires_action": False}
    w = build_world()
    mine_p = make_conn(w.lead, "personal", scopes=[G_MAIL_SCOPE])
    mine_w = make_conn(w.lead, "professional", membership=w.m_lead, scopes=[G_MAIL_SCOPE])
    theirs = make_conn(w.emp1, "professional", membership=w.m_emp1, scopes=[G_MAIL_SCOPE])
    other_p = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    secrets = {"mp": "SECRET-PERSONAL", "tw": "SECRET-EMPLOYEE", "op": "SECRET-STRANGER"}
    items = [make_email(c, subject="budget", snippet=f"budget {secrets[k]}", pid=k)
             for k, c in (("mp", mine_p), ("tw", theirs), ("op", other_p))]
    for it in items:
        process_source_item(it.id)
    FakeProvider.prompts.clear()
    process_source_item(make_email(mine_w, subject="budget", snippet="budget review needed", pid="w").id)
    assert not any(s in p for p in FakeProvider.prompts for s in secrets.values())
    ctx_w = ai_context_for_membership(w.m_lead)
    assert {h.source_item_id for h in ScopedIndex(ctx_w).search("budget", k=20)} <= {
        i.id for i in mine_w.items.all()}
    ctx_p = ai_context_for_personal(w.lead, PersonalWorkspace.objects.get(owner_user=w.lead))
    assert {h.source_item_id for h in ScopedIndex(ctx_p).search("budget", k=20)} == {items[0].id}
    vectorstore.reset_client()


@pytest.mark.django_db
def test_revoked_connector_stops_jobs_and_credentials_removed(api_client, rsps):
    """Revoked connector: scheduled jobs stop using it; credentials deleted/invalidated."""
    import responses

    from apps.integrations import tasks
    from tests.integrations.conftest import G_REVOKE, make_conn

    u = UserFactory()
    make_personal_workspace(u)
    c = make_conn(u)
    as_workspace(api_client, u, "personal")
    rsps.add(responses.POST, G_REVOKE, status=200)
    assert api_client.delete(f"/api/v1/personal/connections/{c.id}/").status_code == 204
    c.refresh_from_db()
    assert c.encrypted_tokens == "" and c.get_tokens() == {} and c.status == "revoked"
    calls = len(rsps.calls)
    assert tasks.sync_changes(c.id)["status"] == "skipped"
    assert tasks.reconcile()["enqueued"] == 0
    assert tasks.refresh_tokens()["refreshed"] == 0
    assert len(rsps.calls) == calls


@pytest.mark.django_db
def test_connection_tokens_and_items_never_cross_workspaces_or_roles(api_client):
    from tests.factories import build_world
    from tests.integrations.conftest import make_conn

    w = build_world()
    make_personal_workspace(w.emp1)
    pc = make_conn(w.emp1, "personal", email="private-home@gmail.com")
    for u in (w.lead, w.dm_a, w.exec_, w.admin, w.emp2):
        as_workspace(api_client, u, "professional")
        body = api_client.get("/api/v1/professional/connections/").content.decode()
        assert "private-home@gmail.com" not in body
        assert api_client.delete(f"/api/v1/professional/connections/{pc.id}/").status_code == 404
        assert api_client.get("/api/v1/personal/connections/").status_code == 403
        api_client.logout()


@pytest.mark.django_db
def test_personal_notifications_and_schedule_automation_never_reach_managers_or_org(api_client):
    """Phase 5: reminders, summaries and auto-moved blocks are owner-only; approvals are professional-only."""
    from datetime import UTC, datetime

    import pytest as _p

    from apps.notifications.models import Notification
    from apps.notifications.services import fire_due_reminders, notify, send_daily_summaries
    from apps.personal.models import Reminder

    w = build_world()
    ws = make_personal_workspace(w.emp1)
    ws.preferences.notification_settings = {"daily_summary_time": "07:00"}
    ws.preferences.save()
    Reminder.objects.create(workspace=ws, reminder_type="medication", title="Pills", schedule={"times": ["08:00"]})
    fire_due_reminders(datetime(2027, 3, 2, 8, 1, tzinfo=UTC))
    send_daily_summaries(datetime(2027, 3, 2, 8, 0, tzinfo=UTC))
    assert Notification.objects.filter(workspace_type="personal").count() == 2
    for boss in (w.lead, w.dm_a, w.exec_, w.admin):
        with _p.raises(PermissionError):
            notify(workspace_type="personal", workspace_id=ws.id, recipient=boss, type="reminder", title="x")
        as_workspace(api_client, boss, "professional")
        assert api_client.get("/api/v1/notifications/").json()["results"] == []
        api_client.logout()


@pytest.mark.django_db
def test_assistant_documents_and_chats_are_owner_only(api_client):
    """Chat history, uploaded documents and document answers never reach another user, a manager or an admin."""
    from django.core.files.uploadedfile import SimpleUploadedFile
    from rest_framework.test import APIClient

    from apps.assistant.models import Document

    w = build_world()
    owner = UserFactory(); make_personal_workspace(owner)
    as_workspace(api_client, owner, "personal")
    api_client.post("/api/v1/assistant/documents/", {"file": SimpleUploadedFile("s.txt", b"The vault code is ORCHID-77.")}, format="multipart")
    cid = api_client.post("/api/v1/assistant/chat/", {"text": "what is the vault code"}, format="json").json()["conversation_id"]
    doc_id = Document.objects.get().id

    for who in (w.lead, w.dm_a, w.admin, w.exec_):  # people with the most reach
        c = APIClient(); as_workspace(c, who, "professional")
        assert c.get(f"/api/v1/assistant/conversations/{cid}/").status_code == 404
        assert c.delete(f"/api/v1/assistant/documents/{doc_id}/").status_code == 404
        assert c.get("/api/v1/assistant/documents/").json() == []
        assert c.get("/api/v1/assistant/conversations/").json() == []
        out = c.post("/api/v1/assistant/chat/", {"text": "what is the vault code"}, format="json").json()
        assert "ORCHID" not in str(out)
    assert Document.objects.filter(id=doc_id).exists()


def test_reporting_cannot_import_assistant():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "apps" / "reporting"
    for f in root.rglob("*.py"):
        assert "apps.assistant" not in f.read_text(encoding="utf-8"), f
