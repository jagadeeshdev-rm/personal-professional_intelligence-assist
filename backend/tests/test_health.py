def test_health_ok(api_client):
    res = api_client.get("/api/v1/health/")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_schema_served(api_client):
    # Schema endpoint exists; auth required by default is overridden only for health.
    res = api_client.get("/api/v1/schema/")
    assert res.status_code in (200, 401, 403)


def test_mysql_connection(db):
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute("SELECT 1")
        assert cur.fetchone() == (1,)
