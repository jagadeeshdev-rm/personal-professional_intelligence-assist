import base64
import json
from datetime import UTC, datetime, timedelta

import pytest
import responses
from django.core.cache import cache

from apps.integrations import tasks
from tests.factories import UserFactory
from tests.integrations.conftest import G_CAL_SCOPE, G_MAIL_SCOPE, GCAL, GMAIL, GRAPH, make_conn

pytestmark = pytest.mark.django_db


# ---------- Celery / Beat ----------
def test_hello_world_task_runs():
    assert tasks.hello_world.delay().get() == "hello from celery"


def test_beat_schedule_and_task_names_registered():
    from django.conf import settings

    from config.celery import app

    sched = settings.CELERY_BEAT_SCHEDULE
    assert sched["integrations-reconcile"]["schedule"] == 900  # every 15 minutes
    assert sched["integrations-reconcile"]["task"] == "integrations.reconcile"
    app.loader.import_default_modules()
    for name in ("hello_world", "sync_initial", "sync_changes", "refresh_tokens", "reconcile", "renew_watches"):
        assert f"integrations.{name}" in app.tasks


def test_worker_config_is_solo_friendly(settings):
    assert settings.CELERY_TASK_ACKS_LATE is True
    assert settings.CELERY_BROKER_URL.startswith("redis://")


def test_reconcile_only_enqueues_active_connections():
    ok = make_conn(UserFactory())
    make_conn(UserFactory(), status="revoked", tokens={})
    make_conn(UserFactory(), status="needs_reauth")
    seen = []
    import apps.integrations.tasks as t

    orig = t.sync_changes.delay
    t.sync_changes.delay = lambda cid: seen.append(cid)
    try:
        assert t.reconcile()["enqueued"] == 1
    finally:
        t.sync_changes.delay = orig
    assert seen == [ok.id]


# ---------- webhooks ----------
@pytest.fixture
def wh(settings):
    settings.WEBHOOKS_ENABLED = True
    settings.WEBHOOK_SHARED_SECRET = "shared-secret"
    settings.WEBHOOK_BASE_URL = "https://hooks.test"
    enq = []
    orig = tasks.sync_changes.delay
    tasks.sync_changes.delay = lambda cid: enq.append(cid)
    yield enq
    tasks.sync_changes.delay = orig


def test_webhooks_disabled_by_default(api_client):
    assert api_client.post("/api/v1/webhooks/google/calendar/", {}, format="json").status_code == 404


def test_google_calendar_webhook_validates_channel_token_and_enqueues_only(api_client, wh):
    c = make_conn(UserFactory())
    c.watch_state = {"calendar_channel_id": "chan-1", "calendar_token": "tok-1"}
    c.save()
    h = {"HTTP_X_GOOG_CHANNEL_ID": "chan-1", "HTTP_X_GOOG_CHANNEL_TOKEN": "tok-1", "HTTP_X_GOOG_RESOURCE_STATE": "exists"}
    assert api_client.post("/api/v1/webhooks/google/calendar/", {}, format="json", **h).status_code == 200
    assert wh == [c.id]
    # duplicate delivery inside the dedupe window does not enqueue twice
    api_client.post("/api/v1/webhooks/google/calendar/", {}, format="json", **h)
    assert wh == [c.id]
    # handshake message enqueues nothing
    bad = {**h, "HTTP_X_GOOG_CHANNEL_TOKEN": "wrong"}
    assert api_client.post("/api/v1/webhooks/google/calendar/", {}, format="json", **bad).status_code == 403
    unknown = {**h, "HTTP_X_GOOG_CHANNEL_ID": "nope"}
    assert api_client.post("/api/v1/webhooks/google/calendar/", {}, format="json", **unknown).status_code == 403


def test_google_calendar_sync_handshake_enqueues_nothing(api_client, wh):
    c = make_conn(UserFactory())
    c.watch_state = {"calendar_channel_id": "chan-1", "calendar_token": "tok-1"}
    c.save()
    h = {"HTTP_X_GOOG_CHANNEL_ID": "chan-1", "HTTP_X_GOOG_CHANNEL_TOKEN": "tok-1", "HTTP_X_GOOG_RESOURCE_STATE": "sync"}
    assert api_client.post("/api/v1/webhooks/google/calendar/", {}, format="json", **h).status_code == 200
    assert wh == []


def test_gmail_pubsub_webhook(api_client, wh):
    c = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE], email="me@x.com")
    data = base64.b64encode(json.dumps({"emailAddress": "me@x.com", "historyId": "999"}).encode()).decode()
    body = {"message": {"data": data, "messageId": "1"}, "subscription": "s"}
    assert api_client.post("/api/v1/webhooks/google/gmail/?token=wrong", body, format="json").status_code == 403
    assert api_client.post("/api/v1/webhooks/google/gmail/?token=shared-secret", body, format="json").status_code == 200
    assert wh == [c.id]


def test_gmail_webhook_ignores_revoked_connection(api_client, wh):
    make_conn(UserFactory(), scopes=[G_MAIL_SCOPE], email="me@x.com", status="revoked", tokens={})
    data = base64.b64encode(json.dumps({"emailAddress": "me@x.com", "historyId": "1"}).encode()).decode()
    api_client.post("/api/v1/webhooks/google/gmail/?token=shared-secret", {"message": {"data": data}}, format="json")
    assert wh == []


def test_graph_validation_handshake_and_notifications(api_client, wh):
    c = make_conn(UserFactory(), provider="microsoft", scopes=["Calendars.Read"])
    c.watch_state = {"graph_subscriptions": {"sub-1": "client-state-1"}}
    c.save()
    r = api_client.post("/api/v1/webhooks/microsoft/graph/?validationToken=abc123", {}, format="json")
    assert r.status_code == 200 and r.content == b"abc123" and r["Content-Type"].startswith("text/plain")
    ok = {"value": [{"subscriptionId": "sub-1", "clientState": "client-state-1", "resource": "me/events"}]}
    assert api_client.post("/api/v1/webhooks/microsoft/graph/", ok, format="json").status_code == 202
    assert wh == [c.id]
    bad = {"value": [{"subscriptionId": "sub-1", "clientState": "WRONG", "resource": "me/events"}]}
    wh.clear()
    cache.clear()
    api_client.post("/api/v1/webhooks/microsoft/graph/", bad, format="json")
    assert wh == []


# ---------- watch start / renewal ----------
def test_google_calendar_watch_registration_and_renewal(rsps, settings):
    from apps.integrations.adapters import get_adapter

    settings.WEBHOOKS_ENABLED = True
    settings.WEBHOOK_BASE_URL = "https://hooks.test"
    c = make_conn(UserFactory(), scopes=[G_CAL_SCOPE])
    exp = int((datetime.now(UTC) + timedelta(days=7)).timestamp() * 1000)
    rsps.add(responses.POST, f"{GCAL}/watch", json={"id": "chan-new", "resourceId": "res-1", "expiration": str(exp)})
    get_adapter("google").start_watch(c.id)
    c.refresh_from_db()
    assert c.watch_state["calendar_channel_id"] and c.watch_state["calendar_token"]
    assert c.watch_expiry is not None
    sent = json.loads(rsps.calls[-1].request.body)
    assert sent["type"] == "web_hook" and sent["address"] == "https://hooks.test/api/v1/webhooks/google/calendar/"


def test_gmail_watch_uses_topic(rsps, settings):
    from apps.integrations.adapters import get_adapter

    settings.WEBHOOKS_ENABLED = True
    settings.GMAIL_PUBSUB_TOPIC = "projects/p/topics/t"
    c = make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])
    exp = int((datetime.now(UTC) + timedelta(days=7)).timestamp() * 1000)
    rsps.add(responses.POST, f"{GMAIL}/watch", json={"historyId": "55", "expiration": str(exp)})
    get_adapter("google").start_watch(c.id)
    assert json.loads(rsps.calls[-1].request.body)["topicName"] == "projects/p/topics/t"


def test_graph_subscription_create(rsps, settings, monkeypatch):
    from apps.integrations.adapters import get_adapter

    settings.WEBHOOKS_ENABLED = True
    settings.WEBHOOK_BASE_URL = "https://hooks.test"
    c = make_conn(UserFactory(), provider="microsoft", scopes=["Calendars.Read"])
    exp = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")
    rsps.add(responses.POST, f"{GRAPH}/subscriptions", json={"id": "sub-9", "expirationDateTime": exp})
    get_adapter("microsoft").start_watch(c.id)
    c.refresh_from_db()
    assert "sub-9" in c.watch_state["graph_subscriptions"]
    body = json.loads(rsps.calls[-1].request.body)
    assert body["clientState"] and body["notificationUrl"].endswith("/api/v1/webhooks/microsoft/graph/")


def test_renew_watches_only_touches_expiring_active_connections(settings, monkeypatch):
    from apps.integrations.adapters.google import GoogleAdapter

    settings.WEBHOOKS_ENABLED = True
    soon = make_conn(UserFactory()); soon.watch_expiry = datetime.now(UTC) + timedelta(hours=2); soon.save()
    far = make_conn(UserFactory()); far.watch_expiry = datetime.now(UTC) + timedelta(days=5); far.save()
    dead = make_conn(UserFactory(), status="revoked", tokens={}); dead.watch_expiry = datetime.now(UTC) + timedelta(hours=1); dead.save()
    renewed = []
    monkeypatch.setattr(GoogleAdapter, "start_watch", lambda self, cid: renewed.append(cid))
    assert tasks.renew_watches()["renewed"] == 1
    assert renewed == [soon.id]


def test_renew_is_noop_when_webhooks_disabled(settings):
    settings.WEBHOOKS_ENABLED = False
    assert tasks.renew_watches()["renewed"] == 0
