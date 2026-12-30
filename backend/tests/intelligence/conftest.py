import pytest

from tests.factories import UserFactory
from tests.integrations.conftest import G_MAIL_SCOPE, make_conn

from .fakes import DEFAULT_REPLY, FakeProvider


@pytest.fixture
def ai(settings):
    from apps.intelligence import vectorstore

    settings.AI_ENABLED = True
    settings.AI_PROVIDER_CLASS = "tests.intelligence.fakes.FakeProvider"
    settings.QDRANT_PATH = ":memory:"
    settings.QDRANT_URL = ""
    settings.AI_EMBED_DIM = 64
    settings.AI_AUTO_CONFIDENCE = 0.8
    settings.AI_MIN_CONFIDENCE = 0.5
    vectorstore.reset_client()
    FakeProvider.prompts, FakeProvider.embedded, FakeProvider.reply = [], [], None
    yield FakeProvider
    vectorstore.reset_client()


def make_email(conn, subject="Q3 report", sender="Ann <ann@corp.com>",
               snippet="Hi, please send the Q3 report by Friday.", pid=None):
    from apps.integrations.models import SourceItem

    return SourceItem.objects.create(
        connection=conn, provider_item_id=pid or f"m-{SourceItem.objects.count()}", source_type="email",
        title=subject, sender=sender, snippet=snippet, workspace_type=conn.workspace_type,
        workspace_id=conn.workspace_id, source_hash=f"h-{SourceItem.objects.count()}",
    )


@pytest.fixture
def pconn():
    return make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])


__all__ = ["ai", "make_email", "pconn", "DEFAULT_REPLY"]
