import pytest
from django.utils import timezone

from apps.assistant.models import MAX_CONVERSATIONS, Conversation
from apps.personal.models import PersonalTask, Routine
from tests.factories import UserFactory, as_workspace, build_world, make_personal_workspace

pytestmark = pytest.mark.django_db
A = "/api/v1/assistant"


@pytest.fixture
def me(api_client):
    u = UserFactory(); make_personal_workspace(u, "UTC")
    as_workspace(api_client, u, "personal")
    return u


def chat(c, text, cid=None):
    r = c.post(f"{A}/chat/", {"text": text, **({"conversation_id": cid} if cid else {})}, format="json")
    assert r.status_code == 200, r.content
    return r.json()


def test_chat_creates_task_with_provenance(api_client, me):
    out = chat(api_client, "add task buy milk tomorrow at 5pm")
    card = out["reply"]["meta"]["cards"][0]
    t = PersonalTask.objects.get(id=card["id"])
    assert t.title == "buy milk" and t.due_at is not None
    assert "Created by the chatbot" in t.notes and "buy milk tomorrow" in t.notes


def test_chat_creates_routine_and_asks_when_frequency_missing(api_client, me):
    out = chat(api_client, "create routine read book")
    assert "How often" in out["reply"]["text"] and not Routine.objects.exists()
    out2 = chat(api_client, "every day at 9pm", out["conversation_id"])  # answers the clarifying question
    assert Routine.objects.filter(title="read book").exists()
    assert out2["reply"]["meta"]["cards"][0]["type"] == "routine_created"


def test_navigation_reply(api_client, me):
    assert chat(api_client, "open tasks")["reply"]["meta"]["navigate"] == "/personal/tasks"


def test_unknown_question_does_not_hallucinate(api_client, me):
    t = chat(api_client, "who is the president of mars")["reply"]["text"]
    assert "not available" in t.lower() and "mars" not in t.lower().replace("president of mars", "")


def test_history_keeps_only_20_most_recent(api_client, me):
    for i in range(MAX_CONVERSATIONS + 3):
        chat(api_client, f"open calendar {i}")
    r = api_client.get(f"{A}/conversations/").json()
    assert len(r) == MAX_CONVERSATIONS
    assert Conversation.objects.count() == MAX_CONVERSATIONS


def test_conversation_is_owner_only(api_client, me):
    cid = chat(api_client, "open calendar")["conversation_id"]
    other = UserFactory(); make_personal_workspace(other)
    from rest_framework.test import APIClient

    c2 = APIClient(); as_workspace(c2, other, "personal")
    assert c2.get(f"{A}/conversations/{cid}/").status_code == 404
    assert c2.delete(f"{A}/conversations/{cid}/").status_code == 404
    assert c2.post(f"{A}/chat/", {"text": "hi", "conversation_id": cid}, format="json").status_code == 404
    assert api_client.get(f"{A}/conversations/{cid}/").status_code == 200


def upload(c, name, body):
    return c.post(f"{A}/documents/", {"file": _file(name, body)}, format="multipart")


def _file(name, body):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, body)


def test_upload_ask_extract_accept_delete(api_client, me):
    body = b"Team handbook\nRefunds take 14 days to process.\n- [ ] Book venue\nTODO: send invites\n"
    r = upload(api_client, "handbook.txt", body)
    assert r.status_code == 201, r.content
    ans = chat(api_client, "how many days do refunds take")["reply"]
    assert "14 days" in ans["text"] and ans["meta"]["citations"][0]["document"] == "handbook.txt"
    assert "not available" in chat(api_client, "what is the wifi password")["reply"]["text"]
    ex = chat(api_client, "create tasks from my document")["reply"]
    assert [i["title"] for i in ex["meta"]["candidates"]["items"]] == ["Book venue", "send invites"]
    assert PersonalTask.objects.count() == 0  # nothing created until the user picks
    acc = api_client.post(f"{A}/messages/{ex['id']}/accept/", {"indices": [0, 99]}, format="json")
    assert acc.status_code == 200 and len(acc.json()["created"]) == 1
    again = api_client.post(f"{A}/messages/{ex['id']}/accept/", {"indices": [0]}, format="json")
    assert again.json()["created"] == []  # idempotent
    t = PersonalTask.objects.get()
    assert "handbook.txt" in t.notes and "- [ ] Book venue" in t.notes
    d = api_client.get(f"{A}/documents/").json()[0]["id"]
    assert api_client.delete(f"{A}/documents/{d}/").status_code == 204
    assert "not available" in chat(api_client, "how many days do refunds take")["reply"]["text"]


def test_upload_rejects_bad_file(api_client, me):
    assert upload(api_client, "x.exe", b"MZ").status_code == 400


def test_professional_chat_cannot_create_but_can_navigate(api_client):
    w = build_world()
    as_workspace(api_client, w.emp1, "professional")
    assert chat(api_client, "go to reports")["reply"]["meta"]["navigate"] == "/professional/reports"
    out = chat(api_client, "add task test")
    assert "only in your Personal" in out["reply"]["text"]
    assert PersonalTask.objects.count() == 0


def test_public_bot_answers_from_faq_and_needs_no_login(api_client):
    r = api_client.post("/api/v1/public/assistant/", {"text": "can my manager see my personal data"}, format="json")
    assert r.status_code == 200 and "owner-only" in r.json()["text"]
    r = api_client.post("/api/v1/public/assistant/", {"text": "what is the weather in paris"}, format="json")
    assert "not available" in r.json()["text"]


def test_chat_requires_a_selected_workspace(api_client):
    u = UserFactory(); api_client.force_login(u)
    assert api_client.post(f"{A}/chat/", {"text": "hi"}, format="json").status_code == 403


def test_chat_edits_renames_and_reschedules_task(api_client, me):
    from apps.personal.models import PersonalWorkspace

    t = PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=PersonalWorkspace.objects.get(owner_user=me), title="buy milk")
    out = chat(api_client, "rename task buy milk to buy oat milk")
    assert out["reply"]["meta"]["cards"][0]["type"] == "task_updated"
    t.refresh_from_db()
    assert t.title == "buy oat milk"
    chat(api_client, "reschedule task buy oat milk to tomorrow at 3pm")
    t.refresh_from_db()
    assert t.due_at is not None and t.planned_date.isoformat() != ""


def test_chat_delete_requires_confirmation(api_client, me):
    from apps.personal.models import PersonalWorkspace

    ws = PersonalWorkspace.objects.get(owner_user=me)
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=ws, title="old chore")
    first = chat(api_client, "delete task old chore")
    assert "Reply" in first["reply"]["text"] and PersonalTask.objects.filter(title="old chore").exists()
    no = chat(api_client, "no", first["conversation_id"])
    assert PersonalTask.objects.filter(title="old chore").exists() and "kept" in no["reply"]["text"]
    chat(api_client, "delete task old chore", first["conversation_id"])
    yes = chat(api_client, "yes", first["conversation_id"])
    assert yes["reply"]["meta"]["cards"][0]["type"] == "task_deleted"
    assert not PersonalTask.objects.filter(title="old chore").exists()


def test_chat_complete_routine_and_unknown_and_ambiguous(api_client, me):
    from apps.personal.models import PersonalWorkspace, RoutineOccurrence

    ws = PersonalWorkspace.objects.get(owner_user=me)
    chat(api_client, "create routine morning walk every day at 6am")
    out = chat(api_client, "mark routine morning walk done")
    assert out["reply"]["meta"]["cards"][0]["type"] == "routine_completed"
    assert RoutineOccurrence.objects.filter(routine__workspace=ws, status="complete").exists()
    assert "couldn't find" in chat(api_client, "delete task nothing here")["reply"]["text"]
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=ws, title="pay rent now")
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=ws, title="pay rent later")
    assert "More than one" in chat(api_client, "delete task pay rent")["reply"]["text"]


def test_chat_cannot_touch_another_users_items(api_client, me):
    from tests.factories import make_personal_workspace

    other = make_personal_workspace(UserFactory(), "UTC")
    PersonalTask.objects.create(planned_date=timezone.now().date(), current_date=timezone.now().date(), workspace=other, title="private thing")
    assert "couldn't find" in chat(api_client, "delete task private thing")["reply"]["text"]


@pytest.mark.parametrize("msg,title", [
    ("I need to call mom tomorrow at 6pm", "call mom"),
    ("put dentist visit on my list", "dentist visit"),
    ("add buy flowers", "buy flowers"),
    ("don't forget to pay rent", "pay rent"),
])
def test_natural_phrasings_create_tasks(api_client, me, msg, title):
    out = chat(api_client, msg)
    assert out["reply"]["meta"]["cards"][0]["type"] == "task_created"
    assert PersonalTask.objects.filter(title=title).exists()


def test_natural_phrasing_routine_and_finished(api_client, me):
    assert chat(api_client, "add yoga every day at 7am")["reply"]["meta"]["cards"][0]["type"] == "routine_created"
    out = chat(api_client, "I finished yoga")
    assert out["reply"]["meta"]["cards"][0]["type"] == "routine_completed"


def test_off_topic_gets_one_short_polite_line(api_client, me):
    t = chat(api_client, "tell me a joke about cats")["reply"]["text"]
    assert t.startswith("Sorry") and len(t) < 60


def test_llm_intent_is_validated(api_client, me, monkeypatch):
    from apps.assistant import intent_llm

    class Fake:
        def __init__(self, data):
            self.data = data

        def generate_structured(self, *a, **k):
            return {"data": self.data}

    monkeypatch.setattr(intent_llm, "ai_enabled", lambda: True)
    # invented title not in the user's message => rejected
    monkeypatch.setattr(intent_llm, "get_provider", lambda: Fake({"intent": "create_task", "title": "launch rocket"}))
    assert chat(api_client, "gotta handle the groceries soon")["reply"]["text"].startswith("Sorry")
    # grounded title => accepted
    monkeypatch.setattr(intent_llm, "get_provider", lambda: Fake({"intent": "create_task", "title": "groceries", "date": "2030-01-02"}))
    out = chat(api_client, "gotta handle the groceries soon")
    assert out["reply"]["meta"]["cards"][0]["type"] == "task_created"
    # unknown intent value => ignored
    monkeypatch.setattr(intent_llm, "get_provider", lambda: Fake({"intent": "drop_database"}))
    assert chat(api_client, "xyzzy plugh")["reply"]["text"].startswith("Sorry")


def test_replies_offer_follow_up_suggestions(api_client, me):
    m = chat(api_client, "add task buy tea")["reply"]["meta"]
    assert "what's due today?" in m["suggestions"]
    assert chat(api_client, "tell me a joke")["reply"]["meta"]["suggestions"]  # even a polite refusal points somewhere
    first = chat(api_client, "add task old pot")
    ask = chat(api_client, "delete task old pot", first["conversation_id"])["reply"]["meta"]
    assert ask["suggestions"] == ["yes", "no"]  # confirmation keeps its own chips


def test_follow_ups_use_the_real_item_name(api_client, me):
    s = chat(api_client, "add task buy tea")["reply"]["meta"]["suggestions"]
    assert "mark task buy tea done" in s and "reschedule task buy tea to tomorrow" in s
    r = chat(api_client, "add yoga every day at 7am")["reply"]["meta"]["suggestions"]
    assert "mark routine yoga done" in r
    # the suggested command really works
    out = chat(api_client, "mark task buy tea done")
    assert out["reply"]["meta"]["cards"][0]["type"] == "task_completed"


def test_chat_plan_my_day(api_client, me):
    from apps.personal.models import ScheduleBlock

    chat(api_client, "add task write report")
    out = chat(api_client, "plan my day")["reply"]["text"]
    assert "Planned 1 task" in out and ScheduleBlock.objects.filter(object_type="task").count() == 1


def test_generic_question_about_uploaded_document_gets_overview(api_client, me):
    upload(api_client, "plan.txt", b"Project Falcon launch plan. We ship the beta in March and hire two engineers.")
    for q in ("what is inside it", "summarize my pdf", "what's in the document?"):
        out = chat(api_client, q)["reply"]
        assert "plan.txt" in out["text"] and "beta in March" in out["text"], q
        assert out["meta"]["citations"]
