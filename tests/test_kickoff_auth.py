"""Browser sign-in and server-side revocation regression checks."""

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import text

from app.kickoff_sessions import SessionStore
from tests.kickoff_fixtures import ALL, CALLBACK, LOGOUT, SESSION, GoogleStub, browser


def test_logout_rejects_saved_cookie_across_clients(
    google: GoogleStub, store: SessionStore
) -> None:
    first, second, other = browser(), browser(), browser()
    csrf = google.login(first)
    saved = first.cookies["__session"]
    google.login(second)
    google.login(other, "student-b")
    assert first.get(SESSION).json()["user"] == second.get(SESSION).json()["user"]
    assert first.get(SESSION).json()["user"] != other.get(SESSION).json()["user"]
    stolen_copy = browser()
    stolen_copy.headers["Cookie"] = f"__session={saved}"
    assert stolen_copy.get(SESSION).status_code == 200
    result = first.post(LOGOUT, headers={"X-CSRF-Token": csrf})
    assert result.status_code == 204 and "Max-Age=0" in result.headers["set-cookie"]
    assert "__session" not in first.cookies
    # Close pooled connections to force a new DB connection during the replay.
    store.engine.dispose()
    assert stolen_copy.get(SESSION).status_code == 401
    assert stolen_copy.post(ALL, headers={"X-CSRF-Token": csrf}).status_code == 401
    assert second.get(SESSION).status_code == other.get(SESSION).status_code == 200


def test_logout_all_and_csrf_isolation(google: GoogleStub) -> None:
    a, b, other = browser(), browser(), browser()
    csrf = google.login(a)
    other_device = google.login(b)
    google.login(other, "student-b")
    for path in (LOGOUT, ALL):
        assert a.post(path).status_code == 403
        assert a.post(path, headers={"X-CSRF-Token": other_device}).status_code == 403
    assert a.get(SESSION).status_code == 200
    assert a.post(ALL, headers={"X-CSRF-Token": csrf}).status_code == 204
    assert b.get(SESSION).status_code == 401
    assert other.get(SESSION).status_code == 200


def test_google_callback_bound_to_browser_and_consumed_once(google: GoogleStub) -> None:
    initiating, different = browser(), browser()
    state = google.begin(initiating)
    pending = initiating.cookies["__session"]
    different.headers["Cookie"] = "__session=unrelated"
    params = {"state": state, "code": "test-code"}
    assert different.get(CALLBACK, params=params).status_code == 400
    assert (
        initiating.get(CALLBACK, params={**params, "state": "wrong"}).status_code == 400
    )
    assert google.exchanges == 0
    assert initiating.get(CALLBACK, params=params).status_code == 303
    different.headers["Cookie"] = f"__session={pending}"
    assert different.get(CALLBACK, params=params).status_code == 400
    assert different.get(SESSION).status_code == 401
    assert google.exchanges == 1


@pytest.mark.parametrize(
    ("claim", "wrong"),
    [
        ("aud", "another-client"),
        ("iss", "https://other.test"),
        ("exp", 1),
        ("sub", ""),
        ("nonce", "unrelated"),
        ("azp", "another-client"),
    ],
)
def test_rejected_signed_google_claims(
    google: GoogleStub, claim: str, wrong: object
) -> None:
    client = browser()
    state = google.begin(client)
    google.claims[claim] = wrong
    response = client.get(CALLBACK, params={"code": "test-code", "state": state})
    assert response.status_code == 401
    assert response.headers["cache-control"] == "private, no-store"
    assert client.get(SESSION).status_code == 401


def test_cancelled_login_and_absolute_expiry(
    google: GoogleStub, store: SessionStore
) -> None:
    client = browser()
    state = google.begin(client)
    cancelled = client.get(CALLBACK, params={"state": state, "error": "access_denied"})
    assert (
        cancelled.headers["location"] == "/?signin=cancelled" and google.exchanges == 0
    )
    assert client.get(SESSION).status_code == 401
    state = google.begin(client)
    with store.engine.begin() as db:
        db.execute(text("UPDATE kickoff_login_attempts SET expires_at = 0"))
    assert (
        client.get(CALLBACK, params={"state": state, "code": "test-code"}).status_code
        == 400
    )
    csrf = google.login(client)
    with store.engine.begin() as db:
        db.execute(text("UPDATE kickoff_sessions SET expires_at = 0"))
    assert client.get(SESSION).status_code == 401
    assert client.post(LOGOUT, headers={"X-CSRF-Token": csrf}).status_code == 401


def test_hosted_auth_routes_use_sessions(
    google: GoogleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CALENDAR_MODE", "hosted")
    client = browser()
    assert client.get("/events/example").status_code == 401
    assert client.get(SESSION).status_code == 401
    google.login(client)
    assert client.get(SESSION).status_code == 200
    assert client.get("/events/example").status_code == 401


def test_rejects_unknown_signing_key(google: GoogleStub) -> None:
    client = browser()
    state = google.begin(client)
    google.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert (
        client.get(CALLBACK, params={"code": "test-code", "state": state}).status_code
        == 401
    )
    assert client.get(SESSION).status_code == 401


def test_storage_failure_never_reports_successful_logout(
    google: GoogleStub, store: SessionStore
) -> None:
    client = browser()
    csrf = google.login(client)
    with store.engine.begin() as db:
        db.execute(
            text("ALTER TABLE kickoff_sessions RENAME TO temporarily_unavailable")
        )
    failed = client.post(LOGOUT, headers={"X-CSRF-Token": csrf})
    assert failed.status_code == 503
    assert failed.headers["cache-control"] == "private, no-store"
    assert "set-cookie" not in failed.headers
    assert failed.json() == {"detail": "Session storage is unavailable."}
    with store.engine.begin() as db:
        db.execute(
            text("ALTER TABLE temporarily_unavailable RENAME TO kickoff_sessions")
        )
    assert client.get(SESSION).status_code == 200
    assert client.post(LOGOUT, headers={"X-CSRF-Token": csrf}).status_code == 204


def test_kickoff_mode_serves_only_m2_routes(
    google: GoogleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CALENDAR_MODE", "kickoff")
    with browser() as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 204
        for path in (
            "/events/example",
            "/openapi.json",
            "/docs",
            "/workflows/scheduled-issues",
        ):
            assert client.get(path).status_code == 404
        google.login(client)
        assert client.get(SESSION).status_code == 200
        missing = client.get("/api/unknown")
        assert (
            missing.status_code == 404
            and missing.headers["cache-control"] == "private, no-store"
        )


def test_removal_request_needs_recent_login_and_stops_new_access(
    google: GoogleStub, store: SessionStore
) -> None:
    a, b, old = browser(), browser(), browser()
    csrf = google.login(a)
    google.login(old)
    google.login(b, "student-b")
    path = "/api/auth/deletion-request"
    confirm = {"confirm": "delete my account"}
    assert a.post(path, json=confirm).status_code == 403
    assert a.post(path, json={}, headers={"X-CSRF-Token": csrf}).status_code == 422
    with store.engine.begin() as db:
        db.execute(text("UPDATE kickoff_sessions SET authenticated_at=0"))
    assert a.post(path, json=confirm, headers={"X-CSRF-Token": csrf}).status_code == 403
    a.post(LOGOUT, headers={"X-CSRF-Token": csrf})
    csrf = google.login(a)
    accepted = a.post(path, json=confirm, headers={"X-CSRF-Token": csrf})
    assert accepted.status_code == 202
    assert accepted.json() == {
        "status": "pending_removal",
        "revocation_unconfirmed": [],
    }
    assert "Max-Age=0" in accepted.headers["set-cookie"]
    assert "__session" not in a.cookies
    assert old.get(SESSION).status_code == 401
    assert b.get(SESSION).status_code == 200
    state = google.begin(a)
    assert (
        a.get(CALLBACK, params={"state": state, "code": "test-code"}).status_code == 403
    )
