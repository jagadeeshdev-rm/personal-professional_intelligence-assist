import pytest

from tests.factories import UserFactory, as_workspace, make_personal_workspace

pytestmark = pytest.mark.django_db
P = "/api/v1/personal"


@pytest.fixture
def owner(api_client):
    u = UserFactory()
    make_personal_workspace(u, "Asia/Kolkata")
    as_workspace(api_client, u, "personal")
    return u


def post(c, url, data, status=201):
    r = c.post(f"{P}{url}", data, format="json")
    assert r.status_code == status, r.content
    return r.json()


def test_task_crud_and_defaults(api_client, owner):
    t = post(api_client, "/tasks/", {"title": "Read", "estimate_minutes": 30, "priority": 2})
    assert t["status"] == "todo"
    assert t["planned_date"] == t["current_date"]
    assert "workspace" not in t and "owner" not in t
    r = api_client.patch(f"{P}/tasks/{t['id']}/", {"title": "Read more"}, format="json")
    assert r.json()["title"] == "Read more"
    assert api_client.get(f"{P}/tasks/").json()[0]["id"] == t["id"]
    assert api_client.delete(f"{P}/tasks/{t['id']}/").status_code == 204


def test_task_status_cannot_be_set_by_patch(api_client, owner):
    t = post(api_client, "/tasks/", {"title": "x"})
    api_client.patch(f"{P}/tasks/{t['id']}/", {"status": "complete"}, format="json")
    assert api_client.get(f"{P}/tasks/{t['id']}/").json()["status"] == "todo"


@pytest.mark.parametrize("status", ["complete", "skipped"])
def test_task_simple_statuses(api_client, owner, status):
    t = post(api_client, "/tasks/", {"title": "x"})
    r = post(api_client, f"/tasks/{t['id']}/status/", {"status": status}, 200)
    assert r["status"] == status


def test_partial_needs_percent(api_client, owner):
    t = post(api_client, "/tasks/", {"title": "x"})
    post(api_client, f"/tasks/{t['id']}/status/", {"status": "partial"}, 400)
    r = post(api_client, f"/tasks/{t['id']}/status/", {"status": "partial", "percent": 40}, 200)
    assert r["percent_complete"] == 40


def test_postpone_carries_forward_and_keeps_history(api_client, owner):
    t = post(api_client, "/tasks/", {"title": "x"})
    orig = t["planned_date"]
    post(api_client, f"/tasks/{t['id']}/status/", {"status": "postponed"}, 400)  # needs to_date
    r = post(
        api_client,
        f"/tasks/{t['id']}/status/",
        {"status": "postponed", "to_date": "2099-01-05", "reason": "sick"},
        200,
    )
    assert r["status"] == "postponed"
    assert r["current_date"] == "2099-01-05"
    assert r["planned_date"] == orig  # original planned date retained
    ev = r["history"][0]
    assert ev["event_type"] == "postponed"
    assert ev["data"]["from_date"] == orig and ev["data"]["to_date"] == "2099-01-05"
    # carry forward again
    r = post(
        api_client,
        f"/tasks/{t['id']}/status/",
        {"status": "postponed", "to_date": "2099-01-09"},
        200,
    )
    assert r["planned_date"] == orig and len(r["history"]) == 2


def test_routine_recurrence_validation_and_occurrence_status(api_client, owner):
    bad = {"title": "Run", "recurrence_rule": {"freq": "hourly"}, "start_date": "2027-03-01"}
    post(api_client, "/routines/", bad, 400)
    ok = {
        "title": "Run",
        "recurrence_rule": {"freq": "weekdays"},
        "start_date": "2027-03-01",
        "start_time": "06:30",
        "duration_minutes": 45,
        "flexibility": "flexible",
    }
    r = post(api_client, "/routines/", ok)
    occ = post(
        api_client,
        f"/routines/{r['id']}/occurrence/",
        {"date": "2027-03-02", "status": "skipped", "note": "rain"},
        200,
    )
    assert occ["status"] == "skipped"
    sched = api_client.get(f"{P}/schedule/?view=day&date=2027-03-02").json()
    row = [x for x in sched["routines"] if x["routine_id"] == r["id"]][0]
    assert row["status"] == "skipped" and row["date"] == "2027-03-02"
    sat = api_client.get(f"{P}/schedule/?view=day&date=2027-03-06").json()
    assert sat["routines"] == []  # weekdays only


def test_goals_habits_reminders_reflection(api_client, owner):
    g = post(
        api_client,
        "/goals/",
        {"title": "Learn", "target_date": "2027-12-01", "progress_percent": 10},
    )
    assert (
        api_client.patch(f"{P}/goals/{g['id']}/", {"progress_percent": 50}, format="json").json()[
            "progress_percent"
        ]
        == 50
    )
    h = post(api_client, "/habits/", {"title": "Read", "recurrence_rule": {"freq": "daily"}})
    for d in ("2027-03-01", "2027-03-02", "2027-03-03"):
        post(api_client, f"/habits/{h['id']}/complete/", {"date": d}, 200)
    post(api_client, f"/habits/{h['id']}/complete/", {"date": "2027-03-03"}, 200)  # idempotent
    assert api_client.get(f"{P}/habits/{h['id']}/").json()["current_streak"] >= 0
    assert api_client.get(f"{P}/habits/{h['id']}/").json()["completions_count"] == 3
    post(
        api_client,
        "/reminders/",
        {"reminder_type": "general", "title": "Call mom", "schedule": {"times": ["18:00"]}},
    )
    post(api_client, "/reflections/", {"date": "2027-03-01", "text": "Good day"})
    post(api_client, "/reflections/", {"date": "2027-03-01", "text": "dup"}, 400)


def test_medication_reminder_is_name_and_schedule_only(api_client, owner):
    from apps.personal.models import Reminder

    names = {f.name for f in Reminder._meta.get_fields()}
    assert not names & {"dosage", "dose", "diagnosis", "advice", "instructions"}
    r = post(
        api_client,
        "/reminders/",
        {
            "reminder_type": "medication",
            "title": "Vitamin D",
            "schedule": {"times": ["08:00"]},
            "dosage": "500mg",
            "advice": "take more",
        },
    )
    assert "dosage" not in r and "advice" not in r
    post(
        api_client,
        "/reminders/",
        {"reminder_type": "medication", "title": "x", "schedule": {"times": ["25:99"]}},
        400,
    )


def test_blocks_protected_and_conflict_warning_on_move(api_client, owner):
    prot = post(
        api_client,
        "/blocks/",
        {
            "title": "Deep work",
            "start_at": "2027-03-02T04:00:00Z",
            "end_at": "2027-03-02T06:00:00Z",
            "is_protected": True,
        },
    )["block"]
    assert prot["object_type"] == "protected" and prot["is_protected"] is True
    b = post(
        api_client,
        "/blocks/",
        {"title": "Study", "start_at": "2027-03-02T08:00:00Z", "end_at": "2027-03-02T09:00:00Z"},
    )
    assert b["conflicts"] == []
    r = api_client.patch(
        f"{P}/blocks/{b['block']['id']}/",
        {"start_at": "2027-03-02T05:00:00Z", "end_at": "2027-03-02T06:00:00Z"},
        format="json",
    )
    assert r.status_code == 200
    conflicts = r.json()["conflicts"]
    assert [c["id"] for c in conflicts] == [prot["id"]] and conflicts[0]["is_protected"] is True
    bad = api_client.patch(
        f"{P}/blocks/{b['block']['id']}/",
        {"start_at": "2027-03-02T06:00:00Z", "end_at": "2027-03-02T05:00:00Z"},
        format="json",
    )
    assert bad.status_code == 400


def test_schedule_views_day_week_agenda(api_client, owner):
    post(
        api_client,
        "/blocks/",
        {"title": "A", "start_at": "2027-03-02T04:00:00Z", "end_at": "2027-03-02T05:00:00Z"},
    )
    post(
        api_client,
        "/blocks/",
        {"title": "B", "start_at": "2027-03-09T04:00:00Z", "end_at": "2027-03-09T05:00:00Z"},
    )
    day = api_client.get(f"{P}/schedule/?view=day&date=2027-03-02").json()
    assert [b["title"] for b in day["blocks"]] == ["A"] and day["timezone"] == "Asia/Kolkata"
    week = api_client.get(f"{P}/schedule/?view=week&date=2027-03-02").json()
    assert [b["title"] for b in week["blocks"]] == ["A"]  # week of Mon 1 Mar
    agenda = api_client.get(f"{P}/schedule/?view=agenda&date=2027-03-02").json()
    assert [i["title"] for i in agenda["items"]] == ["A", "B"]
    assert api_client.get(f"{P}/schedule/?view=year&date=2027-03-02").status_code == 400


def test_suggest_and_schedule_task_uses_engine(api_client, owner):
    prot = post(
        api_client,
        "/blocks/",
        {
            "title": "Protected",
            "start_at": "2099-03-02T00:00:00Z",
            "end_at": "2099-03-02T23:59:00Z",
            "is_protected": True,
        },
    )
    t = post(
        api_client,
        "/tasks/",
        {"title": "Write", "estimate_minutes": 60, "due_at": "2099-03-02T20:00:00Z"},
    )
    early = {"earliest": "2099-03-02T00:00:00Z"}
    r = post(api_client, f"/tasks/{t['id']}/suggest-slot/", early, 200)
    assert r["slot"] is None and r["code"] == "no_slot_before_deadline" and r["reason"]
    t2 = post(api_client, "/tasks/", {"title": "Free", "estimate_minutes": 30})
    s = post(api_client, f"/tasks/{t2['id']}/suggest-slot/", {}, 200)
    assert s["slot"] and s["code"] == "ok"
    placed = post(api_client, f"/tasks/{t2['id']}/schedule/", {}, 201)
    assert placed["block"]["object_type"] == "task"
    assert prot["block"]["is_protected"]
    post(api_client, f"/tasks/{t['id']}/schedule/", early, 409)  # unplaceable => reason, no block


def test_overview_progress(api_client, owner):
    t = post(api_client, "/tasks/", {"title": "x"})
    post(api_client, f"/tasks/{t['id']}/status/", {"status": "complete"}, 200)
    o = api_client.get(f"{P}/overview/").json()
    assert o["today"]["timezone"] == "Asia/Kolkata" and "completion" in o["today"]


# ---- isolation between two owners (object-level IDOR) ----
def test_other_owner_objects_are_404_for_every_verb(api_client):
    a, b = UserFactory(), UserFactory()
    make_personal_workspace(a)
    make_personal_workspace(b)
    as_workspace(api_client, a, "personal")
    ids = {
        "tasks": post(api_client, "/tasks/", {"title": "A-secret"})["id"],
        "routines": post(
            api_client,
            "/routines/",
            {"title": "r", "recurrence_rule": {"freq": "daily"}, "start_date": "2027-03-01"},
        )["id"],
        "goals": post(api_client, "/goals/", {"title": "g"})["id"],
        "habits": post(
            api_client, "/habits/", {"title": "h", "recurrence_rule": {"freq": "daily"}}
        )["id"],
        "reminders": post(
            api_client,
            "/reminders/",
            {"reminder_type": "medication", "title": "Pill", "schedule": {"times": ["08:00"]}},
        )["id"],
        "blocks": post(
            api_client,
            "/blocks/",
            {"title": "b", "start_at": "2027-03-02T04:00:00Z", "end_at": "2027-03-02T05:00:00Z"},
        )["block"]["id"],
        "reflections": post(api_client, "/reflections/", {"date": "2027-03-01", "text": "secret"})[
            "id"
        ],
    }
    as_workspace(api_client, b, "personal")
    for kind, pk in ids.items():
        url = f"{P}/{kind}/{pk}/"
        assert api_client.get(url).status_code == 404, kind
        assert api_client.patch(url, {"title": "pwn"}, format="json").status_code == 404, kind
        assert api_client.delete(url).status_code == 404, kind
        listing = api_client.get(f"{P}/{kind}/").content.decode()
        assert "A-secret" not in listing and "Pill" not in listing and "secret" not in listing
    assert (
        api_client.post(
            f"{P}/tasks/{ids['tasks']}/status/", {"status": "complete"}, format="json"
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"{P}/habits/{ids['habits']}/complete/", {"date": "2027-03-01"}, format="json"
        ).status_code
        == 404
    )
    assert (
        api_client.post(f"{P}/tasks/{ids['tasks']}/schedule/", {}, format="json").status_code == 404
    )


def test_client_cannot_inject_workspace_on_create(api_client, owner):
    other = UserFactory()
    w = make_personal_workspace(other)
    t = post(
        api_client,
        "/tasks/",
        {"title": "x", "workspace": w.id, "workspace_id": w.id, "owner_user": other.id},
    )
    from apps.personal.models import PersonalTask

    assert PersonalTask.objects.get(id=t["id"]).workspace.owner_user_id == owner.id


def test_delete_task_removes_its_schedule_block(api_client, owner):
    from apps.personal.models import ScheduleBlock

    t = post(api_client, "/tasks/", {"title": "Plan", "estimate_minutes": 30})
    r = api_client.post(f"{P}/tasks/{t['id']}/schedule/", {}, format="json")
    assert r.status_code == 201, r.content
    assert ScheduleBlock.objects.filter(object_type="task", object_id=t["id"]).exists()
    assert api_client.delete(f"{P}/tasks/{t['id']}/").status_code == 204
    assert not ScheduleBlock.objects.filter(object_type="task", object_id=t["id"]).exists()


def test_delete_routine_cascades_occurrences(api_client, owner):
    from apps.personal.models import Routine, RoutineOccurrence

    rt = post(api_client, "/routines/", {
        "title": "Run", "recurrence_rule": {"freq": "daily"}, "start_date": "2026-12-01",
        "start_time": "07:00", "duration_minutes": 30,
    })
    post(api_client, f"/routines/{rt['id']}/occurrence/", {"date": "2026-12-02", "status": "complete"}, 200)
    assert api_client.delete(f"{P}/routines/{rt['id']}/").status_code == 204
    assert not Routine.objects.filter(id=rt["id"]).exists()
    assert not RoutineOccurrence.objects.filter(routine_id=rt["id"]).exists()


def test_cannot_delete_another_users_task(api_client, owner):
    from apps.personal.models import PersonalTask

    other = UserFactory()
    ws = make_personal_workspace(other, "UTC")
    from datetime import date

    ot = PersonalTask.objects.create(workspace=ws, title="theirs", planned_date=date.today(), current_date=date.today())
    assert api_client.delete(f"{P}/tasks/{ot.id}/").status_code == 404
    assert PersonalTask.objects.filter(id=ot.id).exists()


def test_overview_breakdown_counts_statuses(api_client, owner):
    a = post(api_client, "/tasks/", {"title": "a"})
    post(api_client, "/tasks/", {"title": "b"})
    api_client.post(f"{P}/tasks/{a['id']}/status/", {"status": "complete"}, format="json")
    d = api_client.get(f"{P}/overview/").json()
    assert d["today"]["breakdown"]["complete"] == 1 and d["today"]["breakdown"]["pending"] == 1
    assert d["all"]["breakdown"]["complete"] == 1 and d["week"]["breakdown"]["pending"] == 1


def test_routine_done_then_undo(api_client, owner):
    from apps.personal.models import RoutineOccurrence

    rt = post(api_client, "/routines/", {
        "title": "Walk", "recurrence_rule": {"freq": "daily"}, "start_date": "2026-12-01",
        "start_time": "07:00", "duration_minutes": 30,
    })
    post(api_client, f"/routines/{rt['id']}/occurrence/", {"date": "2026-12-02", "status": "complete"}, 200)
    assert RoutineOccurrence.objects.filter(routine_id=rt["id"], status="complete").count() == 1
    post(api_client, f"/routines/{rt['id']}/occurrence/", {"date": "2026-12-02", "status": "todo"}, 200)
    assert RoutineOccurrence.objects.filter(routine_id=rt["id"]).count() == 0


def test_edit_routine_and_task(api_client, owner):
    rt = post(api_client, "/routines/", {
        "title": "Walk", "recurrence_rule": {"freq": "daily"}, "start_date": "2026-12-01",
        "start_time": "07:00", "duration_minutes": 30,
    })
    r = api_client.patch(f"{P}/routines/{rt['id']}/", {"title": "Run", "duration_minutes": 45,
                         "recurrence_rule": {"freq": "weekdays"}}, format="json")
    assert r.status_code == 200 and r.json()["title"] == "Run" and r.json()["recurrence_rule"]["freq"] == "weekdays"
    t = post(api_client, "/tasks/", {"title": "x"})
    r = api_client.patch(f"{P}/tasks/{t['id']}/", {"title": "y", "notes": "n", "priority": 1,
                         "estimate_minutes": 20, "due_at": None}, format="json")
    assert r.status_code == 200 and r.json()["priority"] == 1 and r.json()["notes"] == "n"
