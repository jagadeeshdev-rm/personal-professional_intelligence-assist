import pytest
from cryptography.fernet import Fernet
from django.db import IntegrityError, transaction

from tests.factories import UserFactory
from tests.integrations.conftest import make_conn

pytestmark = pytest.mark.django_db


def test_encrypt_roundtrip_and_ciphertext_has_no_plaintext():
    from apps.integrations.crypto import decrypt_json, encrypt_json

    blob = encrypt_json({"access_token": "AT-plain", "refresh_token": "RT-plain"})
    assert "AT-plain" not in blob and "RT-plain" not in blob
    assert decrypt_json(blob)["refresh_token"] == "RT-plain"


def test_key_rotation_with_multiple_keys(settings):
    from apps.integrations.crypto import decrypt_json, encrypt_json

    old = settings.FERNET_KEY
    blob = encrypt_json({"a": 1})
    settings.FERNET_KEY = f"{Fernet.generate_key().decode()},{old}"  # new primary, old still decrypts
    assert decrypt_json(blob) == {"a": 1}


def test_missing_key_is_an_error(settings):
    from apps.integrations.crypto import encrypt_json

    settings.FERNET_KEY = ""
    with pytest.raises(RuntimeError):
        encrypt_json({"a": 1})


def test_connection_stores_only_encrypted_tokens():
    u = UserFactory()
    c = make_conn(u)
    assert "AT-secret" not in c.encrypted_tokens and "RT-secret" not in c.encrypted_tokens
    assert c.get_tokens()["access_token"] == "AT-secret"
    assert "AT-secret" not in repr(c) and "AT-secret" not in str(c.__dict__.get("scopes"))


def test_source_item_unique_per_connection_and_cross_connection_ok():
    from apps.integrations.models import SourceItem

    u1, u2 = UserFactory(), UserFactory()
    c1, c2 = make_conn(u1), make_conn(u2)
    kw = dict(source_type="calendar_event", title="x")
    SourceItem.objects.create(connection=c1, provider_item_id="e1", workspace_type="personal",
                              workspace_id=c1.workspace_id, **kw)
    SourceItem.objects.create(connection=c2, provider_item_id="e1", workspace_type="personal",
                              workspace_id=c2.workspace_id, **kw)  # same id, other connection: fine
    with pytest.raises(IntegrityError), transaction.atomic():
        SourceItem.objects.create(connection=c1, provider_item_id="e1", workspace_type="personal",
                                  workspace_id=c1.workspace_id, **kw)


def test_source_item_cannot_be_written_into_another_workspace():
    from apps.integrations.models import SourceItem

    c = make_conn(UserFactory())
    with pytest.raises(ValueError):
        SourceItem.objects.create(connection=c, provider_item_id="x", source_type="email", title="t",
                                  workspace_type="professional", workspace_id=c.workspace_id)
    with pytest.raises(ValueError):
        SourceItem.objects.create(connection=c, provider_item_id="y", source_type="email", title="t",
                                  workspace_type="personal", workspace_id=c.workspace_id + 999)


def test_connection_unique_account_per_workspace():
    from apps.integrations.models import IntegrationConnection

    u = UserFactory()
    c = make_conn(u)
    dup = IntegrationConnection(
        workspace_type=c.workspace_type, workspace_id=c.workspace_id, owner_user=u,
        provider=c.provider, provider_account_id=c.provider_account_id,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        dup.save()
