import pytest

from apps.assistant import docs, retrieval
from apps.assistant.models import Document, DocumentChunk
from apps.workspaces.context import authorize
from tests.factories import UserFactory, make_personal_workspace

pytestmark = pytest.mark.django_db


def add_doc(user, ctx, name, text):
    d = Document.objects.create(user_id=user.id, workspace_type=ctx.workspace_type.value,
                                workspace_id=ctx.workspace_id, name=name, kind="text", char_count=len(text))
    for i, c in enumerate(retrieval.chunk_text(text)):
        DocumentChunk.objects.create(document=d, idx=i, text=c)
    return d


@pytest.fixture
def me():
    u = UserFactory(); make_personal_workspace(u)
    return u, authorize(u, "personal")


def test_answer_is_verbatim_from_document(me):
    u, ctx = me
    add_doc(u, ctx, "policy.txt", "The office opens at 9am. Lunch is served at noon. Refunds take 14 days to process.")
    hits = retrieval.search(ctx, "how many days do refunds take")
    assert hits and "Refunds take 14 days to process." in hits[0]["quote"]
    flat = lambda s: " ".join(s.split())  # noqa: E731
    assert flat(hits[0]["quote"]) in flat(hits[0]["text"])  # one contiguous passage of the source
    assert "Lunch" not in hits[0]["quote"] and "opens" not in hits[0]["quote"]


def test_unrelated_question_returns_nothing(me):
    u, ctx = me
    add_doc(u, ctx, "policy.txt", "The office opens at 9am. Lunch is served at noon.")
    assert retrieval.search(ctx, "who won the football world cup") == []


def test_no_cross_user_retrieval():
    a, b = UserFactory(), UserFactory()
    make_personal_workspace(a); make_personal_workspace(b)
    ca, cb = authorize(a, "personal"), authorize(b, "personal")
    add_doc(a, ca, "secret.txt", "The launch codename is PROJECT-ORCHID and the budget is 5000.")
    assert retrieval.search(ca, "launch codename")
    assert retrieval.search(cb, "launch codename") == []


def test_task_candidates_only_marked_lines():
    text = "Plan\n- [ ] Book venue\nNotes about things\nTODO: send invites\nAction: pay deposit\nRandom sentence."
    c = docs.task_candidates(text)
    assert [x["title"] for x in c] == ["Book venue", "send invites", "pay deposit"]
    assert all(x["quote"] in text for x in c)


def test_extract_rejects_bad_types_and_empty():
    with pytest.raises(docs.DocError):
        docs.extract("a.exe", b"x")
    with pytest.raises(docs.DocError):
        docs.extract("a.txt", b"   ")
    kind, text = docs.extract("a.md", b"# Title\nhello")
    assert kind == "text" and "hello" in text
