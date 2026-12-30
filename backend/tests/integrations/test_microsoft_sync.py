import pytest
import responses

from apps.integrations import tasks
from apps.integrations.models import SourceItem
from tests.factories import UserFactory
from tests.integrations.conftest import GRAPH, jcb, make_conn

pytestmark = pytest.mark.django_db
CAL = f"{GRAPH}/me/calendarView/delta"
MAIL = f"{GRAPH}/me/mailFolders/inbox/messages/delta"


@pytest.fixture
def conn():
    return make_conn(UserFactory(), provider="microsoft", scopes=["Calendars.Read", "Mail.Read"],
                     email="me@corp.com")


def mev(i, subject="Standup"):
    return {"id": f"ev{i}", "subject": subject, "organizer": {"emailAddress": {"address": "boss@corp.com"}},
            "start": {"dateTime": "2027-03-02T09:00:00.0000000", "timeZone": "India Standard Time"},
            "end": {"dateTime": "2027-03-02T10:00:00.0000000", "timeZone": "India Standard Time"},
            "originalStartTimeZone": "India Standard Time"}


def mmsg(i):
    return {"id": f"mm{i}", "subject": f"Mail {i}", "bodyPreview": f"preview {i}",
            "receivedDateTime": "2027-03-01T10:00:00Z", "from": {"emailAddress": {"address": "ann@x.com"}}}


def setup(rsps):
    def cal(request, q):
        if "page2" in request.url:
            return 200, {"value": [mev(2)], "@odata.deltaLink": f"{CAL}?$deltatoken=D1"}
        return 200, {"value": [mev(1)], "@odata.nextLink": f"{CAL}?page2=1"}

    rsps.add_callback(responses.GET, CAL, callback=jcb(cal))
    rsps.add(responses.GET, MAIL, json={"value": [mmsg(1)], "@odata.deltaLink": f"{MAIL}?$deltatoken=M1"})


def test_initial_delta_paginates_and_stores_delta_links(rsps, conn):
    setup(rsps)
    res = tasks.sync_initial(conn.id)
    assert res["created"] == 3
    conn.refresh_from_db()
    assert conn.cursors["graph_calendar_delta"].endswith("D1")
    assert conn.cursors["graph_mail_delta"].endswith("M1")
    it = SourceItem.objects.get(connection=conn, provider_item_id="ev1")
    assert it.source_type == "calendar_event" and it.title == "Standup" and it.sender == "boss@corp.com"
    assert it.start_at.tzinfo and it.start_at.hour == 3 and it.start_at.minute == 30  # IST -> UTC
    m = SourceItem.objects.get(connection=conn, provider_item_id="mm1")
    assert m.source_type == "email" and m.snippet == "preview 1" and m.received_at


def test_incremental_delta_handles_updates_and_removed(rsps, conn):
    setup(rsps)
    tasks.sync_initial(conn.id)
    rsps.reset()
    rsps.add(responses.GET, CAL, json={"value": [mev(1, "Renamed"), {"id": "ev2", "@removed": {"reason": "deleted"}},
                                                  mev(3, "New")], "@odata.deltaLink": f"{CAL}?$deltatoken=D2"})
    rsps.add(responses.GET, MAIL, json={"value": [], "@odata.deltaLink": f"{MAIL}?$deltatoken=M2"})
    res = tasks.sync_changes(conn.id)
    assert (res["created"], res["updated"], res["deleted"]) == (1, 1, 1)
    assert "deltatoken=D1" in rsps.calls[0].request.url
    assert SourceItem.objects.get(connection=conn, provider_item_id="ev2").status == "deleted"
    assert SourceItem.objects.filter(connection=conn, source_type="calendar_event").count() == 3
    conn.refresh_from_db()
    assert conn.cursors["graph_calendar_delta"].endswith("D2")


def test_replay_creates_no_duplicates(rsps, conn):
    setup(rsps)
    tasks.sync_initial(conn.id)
    setup(rsps)
    tasks.sync_initial(conn.id)
    assert SourceItem.objects.filter(connection=conn).count() == 3


def test_expired_delta_410_restarts_full_sync(rsps, conn):
    setup(rsps)
    tasks.sync_initial(conn.id)
    rsps.reset()
    state = {"n": 0}

    def cal(request, q):
        state["n"] += 1
        if "deltatoken=D1" in request.url:
            return 410, {"error": {"code": "syncStateNotFound"}}
        return 200, {"value": [mev(1)], "@odata.deltaLink": f"{CAL}?$deltatoken=D9"}

    rsps.add_callback(responses.GET, CAL, callback=jcb(cal))
    rsps.add(responses.GET, MAIL, json={"value": [], "@odata.deltaLink": f"{MAIL}?$deltatoken=M9"})
    tasks.sync_changes(conn.id)
    conn.refresh_from_db()
    assert conn.cursors["graph_calendar_delta"].endswith("D9")
    st = dict(SourceItem.objects.filter(connection=conn, source_type="calendar_event").values_list("provider_item_id", "status"))
    assert st == {"ev1": "active", "ev2": "deleted"}


class FakeMsal:
    def acquire_token_by_refresh_token(self, rt, scopes, **kw):
        assert rt == "RT-secret"
        return {"access_token": "MS-FRESH", "refresh_token": "RT-rotated", "expires_in": 3600}


def test_microsoft_token_refresh_via_msal_rotates_refresh_token(rsps, conn, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from apps.integrations.adapters.microsoft import MicrosoftAdapter

    monkeypatch.setattr(MicrosoftAdapter, "_app", lambda self: FakeMsal())
    conn.set_tokens({"access_token": "OLD", "refresh_token": "RT-secret",
                     "expires_at": (datetime.now(UTC) - timedelta(minutes=1)).timestamp()})
    conn.save()
    setup(rsps)
    tasks.sync_initial(conn.id)
    assert rsps.calls[0].request.headers["Authorization"] == "Bearer MS-FRESH"
    conn.refresh_from_db()
    assert conn.get_tokens()["refresh_token"] == "RT-rotated"
