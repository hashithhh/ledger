"""/healthz is 200 only when the database answers SELECT 1, and 503 when it does not."""

from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.config import Settings


def test_healthz_ok_when_db_reachable(db_url):
    with TestClient(create_app(Settings(database_url=db_url))) as client:
        r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok"}


def test_healthz_503_when_db_unreachable():
    # Port 1 on localhost: nothing listens there, so the connection is refused.
    settings = Settings(database_url="postgresql://ledger:x@127.0.0.1:1/ledger", health_timeout_s=2.0)
    with TestClient(create_app(settings)) as client:
        r = client.get("/healthz")
    assert r.status_code == 503
    assert r.json()["status"] == "unavailable"
