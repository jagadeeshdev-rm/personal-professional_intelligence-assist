import pytest
from rest_framework.test import APIClient


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def org(db):
    from tests.factories import OrganizationFactory

    return OrganizationFactory()


@pytest.fixture
def user_factory(db):
    from tests.factories import UserFactory

    return UserFactory


@pytest.fixture
def login(api_client):
    def _login(user):
        api_client.force_login(user)
        return api_client

    return _login


@pytest.fixture
def select_workspace(api_client):
    def _select(kind):
        return api_client.post("/api/v1/workspaces/select/", {"workspace": kind}, format="json")

    return _select


@pytest.fixture(autouse=True)
def _fast_hasher(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def _integration_settings(settings):
    from cryptography.fernet import Fernet

    settings.FERNET_KEY = Fernet.generate_key().decode()
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True
    settings.GOOGLE_CLIENT_ID = "g-client"
    settings.GOOGLE_CLIENT_SECRET = "g-secret"
    settings.GOOGLE_REDIRECT_URI = "https://app.test/api/v1/integrations/google/callback/"
    settings.MS_CLIENT_ID = "ms-client"
    settings.MS_CLIENT_SECRET = "ms-secret"
    settings.MS_REDIRECT_URI = "https://app.test/api/v1/integrations/microsoft/callback/"
    settings.WEBHOOKS_ENABLED = False


@pytest.fixture(autouse=True)
def _clear_cache():
    from django.core.cache import cache

    cache.clear()


@pytest.fixture
def rsps():
    import responses

    with responses.RequestsMock(assert_all_requests_are_fired=False) as r:
        yield r


@pytest.fixture(autouse=True)
def _require_verification(settings):
    # Tests always run with verification enforced, regardless of a dev .env override.
    settings.REQUIRE_EMAIL_VERIFICATION = True


@pytest.fixture(autouse=True)
def _ai_off_by_default(settings):
    # A developer's real .env (AI on + live Gemini key) must never leak into tests or cause real API calls.
    # Tests that exercise AI switch it on themselves with a fake provider.
    settings.AI_ENABLED = False
    settings.GEMINI_API_KEY = ""


@pytest.fixture(autouse=True)
def _sync_inline(settings):
    settings.AUTOSYNC_THREADED = False  # no background threads in tests
