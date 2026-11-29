import json
import logging

import pytest
from sqlalchemy import text

from app.kickoff_limits import PER_MINUTE, Limit
from app.kickoff_sessions import SessionStore
from tests.kickoff_fixtures import GoogleStub, browser


def test_login_limit_persists_across_clients(
    store: SessionStore, google: GoogleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.kickoff_limits.time", lambda: 180.0)
    monkeypatch.setitem(PER_MINUTE, Limit.LOGIN, 1)
    assert browser().get("/api/auth/google/start").status_code == 303
    denied = browser().get("/api/auth/google/start")
    assert denied.status_code == 429 and 1 <= int(denied.headers["retry-after"]) <= 60
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM kickoff_login_attempts")) == 1


def test_user_quota_and_sanitized_audit(
    google: GoogleStub,
    store: SessionStore,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("app.kickoff_limits.time", lambda: 180.0)
    caplog.set_level(logging.INFO, logger="calendar_service")
    a, b = browser(), browser()
    csrf = google.login(a)
    google.login(b, "another")
    owner = a.get("/api/auth/session").json()["user"]["id"]
    cookie = a.cookies["__session"]
    with store.engine.begin() as db:
        db.execute(text("DELETE FROM kickoff_rate_limits WHERE bucket='user'"))
    monkeypatch.setitem(PER_MINUTE, Limit.USER, 1)
    assert a.get("/api/auth/session").status_code == 200
    denied = a.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert denied.status_code == 429
    assert store.lookup(cookie) is not None
    assert b.get("/api/auth/session").status_code == 200
    audit = [r.getMessage() for r in caplog.records if r.name == "calendar_service"]
    assert all(
        value not in "".join(audit)
        for value in (csrf, cookie, "test-code", "client-secret")
    )
    events = [json.loads(line) for line in audit]
    assert any(
        e.get("actor_id") == owner and e["status"] == 429 and e["operation"] == "logout"
        for e in events
    )
