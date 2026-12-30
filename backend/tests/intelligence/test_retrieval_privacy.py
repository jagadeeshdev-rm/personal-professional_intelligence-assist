import pytest

from tests.factories import UserFactory, build_world
from tests.integrations.conftest import G_MAIL_SCOPE, make_conn

from .conftest import make_email
from .fakes import DEFAULT_REPLY, FakeProvider

pytestmark = pytest.mark.django_db


def ctx_of(conn):
    from apps.intelligence.context import ai_context_for_membership, ai_context_for_personal
    from apps.personal.models import PersonalWorkspace

    if conn.workspace_type == "personal":
        return ai_context_for_personal(conn.owner_user, PersonalWorkspace.objects.get(id=conn.workspace_id))
    return ai_context_for_membership(conn.membership)


def test_search_returns_only_current_owner_and_workspace_type(ai):
    from apps.intelligence.vectorstore import ScopedIndex

    w = build_world()
    a_p = make_conn(w.lead, "personal", scopes=[G_MAIL_SCOPE])
    a_w = make_conn(w.lead, "professional", membership=w.m_lead, scopes=[G_MAIL_SCOPE])
    b_p = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    items = {
        "a_p": make_email(a_p, subject="budget planning", snippet="budget planning dentist appointment", pid="1"),
        "a_w": make_email(a_w, subject="budget planning", snippet="budget planning quarterly review", pid="2"),
        "b_p": make_email(b_p, subject="budget planning", snippet="budget planning secret surprise party", pid="3"),
    }
    for it in items.values():
        ScopedIndex(ctx_of(it.connection)).upsert(it)
    q = "budget planning"
    hits = lambda key: {h.source_item_id for h in ScopedIndex(ctx_of(items[key].connection)).search(q, k=10)}  # noqa: E731
    assert hits("a_p") == {items["a_p"].id}
    assert hits("a_w") == {items["a_w"].id}
    assert hits("b_p") == {items["b_p"].id}


def test_index_refuses_items_from_another_workspace(ai):
    from apps.intelligence.vectorstore import ScopedIndex

    a, b = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE]), make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    with pytest.raises(PermissionError):
        ScopedIndex(ctx_of(a)).upsert(make_email(b))


def test_search_api_accepts_no_caller_supplied_filter():
    import inspect

    from apps.intelligence.vectorstore import ScopedIndex

    assert set(inspect.signature(ScopedIndex.search).parameters) == {"self", "query", "k"}
    assert set(inspect.signature(ScopedIndex.__init__).parameters) == {"self", "ctx"}


def test_prompt_for_one_owner_never_contains_another_owners_data(ai):
    from apps.intelligence.pipeline import process_source_item

    a = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    b = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    FakeProvider.reply = {**DEFAULT_REPLY, "tasks": [], "requires_action": False, "classification": "informational"}
    ib = make_email(b, subject="PRIVATE-B", snippet="PRIVATE-B budget review secret", pid="b1")
    process_source_item(ib.id)
    ia = make_email(a, subject="budget review", snippet="budget review please send the Q3 report", pid="a1")
    process_source_item(ia.id)
    assert all("PRIVATE-B" not in p for p in FakeProvider.prompts[1:])


def test_personal_content_never_reaches_professional_context(ai):
    from apps.intelligence.pipeline import process_source_item

    w = build_world()
    personal = make_conn(w.lead, "personal", scopes=[G_MAIL_SCOPE])
    work = make_conn(w.lead, "professional", membership=w.m_lead, scopes=[G_MAIL_SCOPE])
    FakeProvider.reply = {**DEFAULT_REPLY, "tasks": [], "requires_action": False, "classification": "informational"}
    process_source_item(make_email(personal, subject="HOME-SECRET", snippet="HOME-SECRET budget therapy", pid="p").id)
    process_source_item(make_email(work, subject="budget", snippet="budget review needed", pid="w").id)
    assert "HOME-SECRET" not in FakeProvider.prompts[-1]


def test_ai_run_for_item_uses_context_derived_from_the_item_owner_not_arguments(ai):
    import inspect

    from apps.intelligence.pipeline import process_source_item

    assert list(inspect.signature(process_source_item).parameters) == ["source_item_id"]


def test_removed_item_is_removed_from_index(ai):
    from apps.intelligence.vectorstore import ScopedIndex

    c = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    it = make_email(c, snippet="unique zebra phrase")
    idx = ScopedIndex(ctx_of(c))
    idx.upsert(it)
    assert idx.search("zebra", k=3)
    idx.delete(it)
    assert idx.search("zebra", k=3) == []
