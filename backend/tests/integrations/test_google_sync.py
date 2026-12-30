import base64
from datetime import UTC, datetime, timedelta

import pytest
import responses

from apps.integrations import tasks
from apps.integrations.models import SourceItem, SyncRun
from tests.factories import UserFactory
from tests.integrations.conftest import (
    G_CAL_SCOPE,
    G_MAIL_SCOPE,
    G_TOKEN,
    GCAL,
    GMAIL,
    jcb,
    make_conn,
)

pytestmark = pytest.mark.django_db


def ev(i, summary="Meet", status="confirmed", start="2027-03-02T09:00:00+05:30", tz="Asia/Kolkata"):
    return {
        "id": f"e{i}", "status": status, "summary": summary,
        "organizer": {"email": "boss@corp.com"},
        "start": {"dateTime": start, "timeZone": tz},
        "end": {"dateTime": start.replace("T09", "T10"), "timeZone": tz},
    }


@pytest.fixture
def conn():
    return make_conn(UserFactory(), scopes=[G_CAL_SCOPE])


def cal_initial(rsps):
    def cb(request, q):
        if q.get("pageToken") == "p2":
            return 200, {"items": [ev(3, "Third")], "nextSyncToken": "ST1"}
        return 200, {"items": [ev(1, "First"), ev(2, "Second")], "nextPageToken": "p2"}

    rsps.add_callback(responses.GET, GCAL, callback=jcb(cb))


def test_initial_calendar_sync_paginates_stores_token_and_timezones(rsps, conn):
    cal_initial(rsps)
    res = tasks.sync_initial(conn.id)
    assert res["status"] == "ok" and res["created"] == 3
    conn.refresh_from_db()
    assert conn.cursors["calendar_sync_token"] == "ST1" and conn.last_sync_at
    it = SourceItem.objects.get(connection=conn, provider_item_id="e1")
    assert it.source_type == "calendar_event" and it.title == "First" and it.sender == "boss@corp.com"
    assert it.start_at == datetime(2027, 3, 2, 3, 30, tzinfo=UTC) and it.event_timezone == "Asia/Kolkata"
    assert (it.workspace_type, it.workspace_id) == ("personal", conn.workspace_id)
    run = SyncRun.objects.get()
    assert run.kind == "initial" and run.status == "ok" and run.items_created == 3
    assert rsps.calls[0].request.headers["Authorization"] == "Bearer AT-secret"


def test_initial_sync_is_bounded_to_recent_window(rsps, conn, settings):
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    q = rsps.calls[0].request.url
    assert "timeMin=" in q and "singleEvents=true" in q


def test_running_twice_creates_no_duplicates(rsps, conn):
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    cal_initial(rsps)
    again = tasks.sync_initial(conn.id)
    assert SourceItem.objects.filter(connection=conn).count() == 3
    assert again["created"] == 0


def test_incremental_updates_and_cancellations_via_sync_token(rsps, conn):
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    rsps.reset()

    def cb(request, q):
        assert q["syncToken"] == "ST1"
        return 200, {"items": [ev(1, "First (renamed)"), ev(2, status="cancelled"), ev(4, "Brand new")],
                     "nextSyncToken": "ST2"}

    rsps.add_callback(responses.GET, GCAL, callback=jcb(cb))
    res = tasks.sync_changes(conn.id)
    assert (res["created"], res["updated"], res["deleted"]) == (1, 1, 1)
    assert SourceItem.objects.get(connection=conn, provider_item_id="e1").title == "First (renamed)"
    assert SourceItem.objects.get(connection=conn, provider_item_id="e2").status == "deleted"
    assert SourceItem.objects.filter(connection=conn).count() == 4
    conn.refresh_from_db()
    assert conn.cursors["calendar_sync_token"] == "ST2"


def test_expired_sync_token_410_triggers_full_resync_and_marks_missing_deleted(rsps, conn):
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    rsps.reset()
    calls = {"n": 0}

    def cb(request, q):
        calls["n"] += 1
        if "syncToken" in q:
            return 410, {"error": {"code": 410}}
        return 200, {"items": [ev(1, "First")], "nextSyncToken": "ST9"}  # e2, e3 vanished

    rsps.add_callback(responses.GET, GCAL, callback=jcb(cb))
    tasks.sync_changes(conn.id)
    conn.refresh_from_db()
    assert conn.cursors["calendar_sync_token"] == "ST9" and calls["n"] == 2
    st = dict(SourceItem.objects.filter(connection=conn).values_list("provider_item_id", "status"))
    assert st == {"e1": "active", "e2": "deleted", "e3": "deleted"}


def test_missed_webhook_events_recovered_by_reconcile(rsps, conn):
    """No notification ever arrives; the periodic reconcile still picks the change up."""
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    rsps.reset()
    rsps.add_callback(responses.GET, GCAL, callback=jcb(lambda r, q: (200, {"items": [ev(7, "Missed")], "nextSyncToken": "ST3"})))
    res = tasks.reconcile()
    assert res["enqueued"] == 1
    assert SourceItem.objects.filter(connection=conn, provider_item_id="e7").exists()


def msg(i, subject="Hello", frm="Ann <ann@x.com>", ms=1_800_000_000_000):
    return {"id": f"m{i}", "threadId": f"t{i}", "snippet": f"snippet {i}", "internalDate": str(ms),
            "payload": {"headers": [{"name": "Subject", "value": subject}, {"name": "From", "value": frm},
                                    {"name": "Date", "value": "Mon, 1 Mar 2027 10:00:00 +0000"}]}}


def gmail_setup(rsps, history_id="100"):
    rsps.add(responses.GET, f"{GMAIL}/profile", json={"emailAddress": "me@x.com", "historyId": history_id})
    rsps.add(responses.GET, f"{GMAIL}/messages", json={"messages": [{"id": "m1"}, {"id": "m2"}]})
    for i in (1, 2):
        rsps.add(responses.GET, f"{GMAIL}/messages/m{i}", json=msg(i, f"Subj {i}"))


@pytest.fixture
def mconn():
    return make_conn(UserFactory(), scopes=[G_MAIL_SCOPE])


def test_gmail_initial_captures_history_id_and_minimal_metadata(rsps, mconn):
    gmail_setup(rsps)
    res = tasks.sync_initial(mconn.id)
    assert res["created"] == 2
    mconn.refresh_from_db()
    assert mconn.cursors["mail_history_id"] == "100"
    it = SourceItem.objects.get(connection=mconn, provider_item_id="m1")
    assert it.source_type == "email" and it.title == "Subj 1" and "ann@x.com" in it.sender
    assert it.snippet == "snippet 1" and it.received_at
    fmt = [c.request.url for c in rsps.calls if "/messages/m1" in c.request.url][0]
    assert "format=metadata" in fmt  # never pulls full bodies
    assert not any(f.name == "body" for f in SourceItem._meta.get_fields())


def test_gmail_incremental_uses_history_added_and_deleted(rsps, mconn):
    gmail_setup(rsps)
    tasks.sync_initial(mconn.id)
    rsps.reset()
    rsps.add(responses.GET, f"{GMAIL}/history", json={
        "historyId": "105",
        "history": [{"messagesAdded": [{"message": {"id": "m3"}}]},
                    {"messagesDeleted": [{"message": {"id": "m1"}}]}]})
    rsps.add(responses.GET, f"{GMAIL}/messages/m3", json=msg(3, "Subj 3"))
    res = tasks.sync_changes(mconn.id)
    assert (res["created"], res["deleted"]) == (1, 1)
    assert "startHistoryId=100" in [c.request.url for c in rsps.calls][0]
    assert SourceItem.objects.get(connection=mconn, provider_item_id="m1").status == "deleted"
    mconn.refresh_from_db()
    assert mconn.cursors["mail_history_id"] == "105"
    # idempotent replay
    rsps.add(responses.GET, f"{GMAIL}/history", json={"historyId": "105", "history": [
        {"messagesAdded": [{"message": {"id": "m3"}}]}]})
    rsps.add(responses.GET, f"{GMAIL}/messages/m3", json=msg(3, "Subj 3"))
    assert tasks.sync_changes(mconn.id)["created"] == 0
    assert SourceItem.objects.filter(connection=mconn, provider_item_id="m3").count() == 1


def test_gmail_history_expired_404_falls_back_to_resync(rsps, mconn):
    gmail_setup(rsps)
    tasks.sync_initial(mconn.id)
    rsps.reset()
    rsps.add(responses.GET, f"{GMAIL}/history", status=404, json={"error": {"code": 404}})
    gmail_setup(rsps, history_id="500")
    tasks.sync_changes(mconn.id)
    mconn.refresh_from_db()
    assert mconn.cursors["mail_history_id"] == "500"


def test_calendar_and_mail_cursors_are_independent(rsps):
    c = make_conn(UserFactory(), scopes=[G_CAL_SCOPE, G_MAIL_SCOPE])
    cal_initial(rsps)
    gmail_setup(rsps)
    tasks.sync_initial(c.id)
    c.refresh_from_db()
    assert c.cursors["calendar_sync_token"] == "ST1" and c.cursors["mail_history_id"] == "100"
    assert SourceItem.objects.filter(connection=c, source_type="calendar_event").count() == 3
    assert SourceItem.objects.filter(connection=c, source_type="email").count() == 2


# ---------- failure handling ----------
def test_rate_limit_is_transient_and_keeps_connection_active(rsps, conn):
    from apps.integrations.sync import run_sync

    rsps.add(responses.GET, GCAL, status=429, json={"error": {"code": 429}})
    run = run_sync(conn.id, "initial")
    assert run.status == "failed" and run.error_code == "rate_limited" and run.transient is True
    conn.refresh_from_db()
    assert conn.status == "active"


def test_permission_error_is_permanent_and_flags_connection(rsps, conn):
    from apps.integrations.sync import run_sync

    rsps.add(responses.GET, GCAL, status=403, json={"error": {"code": 403}})
    run = run_sync(conn.id, "initial")
    assert run.status == "failed" and run.transient is False
    conn.refresh_from_db()
    assert conn.status == "error"
    assert tasks.sync_changes(conn.id)["status"] == "skipped"  # no more jobs until fixed


def test_concurrent_sync_lock_skips_second_run(rsps, conn):
    from django.utils import timezone

    conn.lock_until = timezone.now() + timedelta(minutes=5)
    conn.save()
    assert tasks.sync_changes(conn.id)["status"] == "skipped"
    assert len(rsps.calls) == 0


def test_lock_released_after_sync(rsps, conn):
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    conn.refresh_from_db()
    assert conn.lock_until is None or conn.lock_until <= datetime.now(UTC)


# ---------- token refresh ----------
def test_expired_token_refreshed_before_api_call(rsps, conn):
    conn.set_tokens({"access_token": "OLD", "refresh_token": "RT-secret",
                     "expires_at": (datetime.now(UTC) - timedelta(minutes=5)).timestamp()})
    conn.save()
    rsps.add(responses.POST, G_TOKEN, json={"access_token": "FRESH", "expires_in": 3600})
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    assert rsps.calls[0].request.url == G_TOKEN
    assert rsps.calls[1].request.headers["Authorization"] == "Bearer FRESH"
    conn.refresh_from_db()
    t = conn.get_tokens()
    assert t["access_token"] == "FRESH" and t["refresh_token"] == "RT-secret"  # kept when not rotated
    assert "FRESH" not in conn.encrypted_tokens


def test_valid_token_is_not_refreshed(rsps, conn):
    cal_initial(rsps)
    tasks.sync_initial(conn.id)
    assert not [c for c in rsps.calls if c.request.url == G_TOKEN]


def test_invalid_grant_marks_needs_reauth_and_stops_jobs(rsps, conn):
    conn.set_tokens({"access_token": "OLD", "refresh_token": "RT-secret",
                     "expires_at": (datetime.now(UTC) - timedelta(minutes=5)).timestamp()})
    conn.save()
    rsps.add(responses.POST, G_TOKEN, status=400, json={"error": "invalid_grant"})
    res = tasks.sync_initial(conn.id)
    conn.refresh_from_db()
    assert conn.status == "needs_reauth" and res["status"] == "failed"
    assert tasks.sync_changes(conn.id)["status"] == "skipped"


def test_refresh_tokens_task_refreshes_only_expiring_active(rsps):
    soon = make_conn(UserFactory(), tokens={"access_token": "A", "refresh_token": "R",
                                            "expires_at": (datetime.now(UTC) + timedelta(minutes=2)).timestamp()})
    far = make_conn(UserFactory())
    dead = make_conn(UserFactory(), status="revoked", tokens={})
    rsps.add(responses.POST, G_TOKEN, json={"access_token": "NEW", "expires_in": 3600})
    res = tasks.refresh_tokens()
    assert res["refreshed"] == 1
    soon.refresh_from_db(); far.refresh_from_db(); dead.refresh_from_db()
    assert soon.get_tokens()["access_token"] == "NEW" and far.get_tokens()["access_token"] == "AT-secret"
    assert dead.get_tokens() == {}


def test_no_content_in_sync_run_or_connection_errors(rsps, conn):
    from apps.integrations.sync import run_sync

    rsps.add(responses.GET, GCAL, status=500, json={"error": {"message": "SECRET-SUBJECT in body"}})
    run = run_sync(conn.id, "initial")
    conn.refresh_from_db()
    assert "SECRET-SUBJECT" not in f"{run.error_code}{conn.last_error}"
    assert base64  # silence unused
