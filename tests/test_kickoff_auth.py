"""Exercise the browser contract with persistent sessions and offline Google responses."""

import base64
import hashlib
import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import kickoff_google
from app.kickoff_google import GoogleLogin, get_google_login
from app.kickoff_sessions import SESSION_SECONDS, SessionStore, get_session_store
from app.main import app

ORIGIN = "https://kickoff.test"
START = "/api/auth/google/start"
CALLBACK = "/api/auth/google/callback"
SESSION = "/api/auth/session"
LOGOUT = "/api/auth/logout"
ALL = "/api/auth/logout-all"
SCHEMA = Path(__file__).resolve().parents[1] / "migrations/001_kickoff_auth.sql"


def b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class GoogleStub:
    def __init__(self, key: rsa.RSAPrivateKey) -> None:
        self.key = key
        self.claims: dict[str, object] = {}
        self.challenge = ""
        self.exchanges = 0

    def exchange(
        self, url: str, *, data: dict[str, str], timeout: int
    ) -> httpx.Response:
        assert url == "https://oauth2.googleapis.com/token"
        assert data["redirect_uri"] == ORIGIN + CALLBACK
        assert (
            b64(hashlib.sha256(data["code_verifier"].encode()).digest())
            == self.challenge
        )
        self.exchanges += 1
        header = b64(b'{"alg":"RS256","kid":"test"}')
        payload = b64(json.dumps(self.claims).encode())
        message = f"{header}.{payload}"
        signature = self.key.sign(message.encode(), padding.PKCS1v15(), hashes.SHA256())
        return httpx.Response(
            200,
            json={"id_token": f"{message}.{b64(signature)}"},
            request=httpx.Request("POST", url),
        )

    def begin(self, client: TestClient, subject: str = "student-a") -> str:
        result = client.get(START)
        assert result.status_code == 303
        assert result.headers["cache-control"] == "private, no-store"
        target = urlsplit(result.headers["location"])
        assert (target.scheme, target.netloc) == ("https", "accounts.google.com")
        fields: dict[str, list[str]] = parse_qs(target.query)
        assert fields["scope"] == ["openid"]
        assert fields["code_challenge_method"] == ["S256"]
        self.challenge = fields["code_challenge"][0]
        self.claims = {
            "iss": "https://accounts.google.com",
            "aud": "client-id",
            "sub": subject,
            "nonce": fields["nonce"][0],
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
        }
        return fields["state"][0]

    def login(self, client: TestClient, subject: str = "student-a") -> str:
        state = self.begin(client, subject)
        pending = client.cookies["__session"]
        assert client.get(SESSION).status_code == 401
        result = client.get(CALLBACK, params={"state": state, "code": "test-code"})
        assert result.status_code == 303 and result.headers["location"] == "/"
        cookie = result.headers["set-cookie"]
        assert all(
            flag in cookie
            for flag in (
                "Secure",
                "HttpOnly",
                "SameSite=lax",
                "Path=/",
                f"Max-Age={SESSION_SECONDS}",
            )
        )
        assert "Domain=" not in cookie and client.cookies["__session"] != pending
        session = client.get(SESSION)
        assert (
            session.status_code == 200
            and session.headers["cache-control"] == "private, no-store"
        )
        token: str = session.json()["csrf_token"]
        return token


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionStore]:
    path = tmp_path / "kickoff.sqlite"
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA.read_text())
    finally:
        db.close()
    store = SessionStore(create_engine(f"sqlite:///{path}"))
    monkeypatch.setattr(app, "dependency_overrides", app.dependency_overrides.copy())
    app.dependency_overrides[get_session_store] = lambda: store
    try:
        yield store
    finally:
        store.engine.dispose()


@pytest.fixture
def google(
    store: SessionStore, monkeypatch: pytest.MonkeyPatch, signing_key: rsa.RSAPrivateKey
) -> GoogleStub:
    stub = GoogleStub(signing_key)
    public = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    certs = SimpleNamespace(
        status=200, data=json.dumps({"test": public.decode()}).encode()
    )
    monkeypatch.setattr(
        kickoff_google, "GoogleRequest", Mock(return_value=Mock(return_value=certs))
    )
    monkeypatch.setattr(httpx, "post", stub.exchange)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_google_login,
        lambda: GoogleLogin("client-id", "client-secret", ORIGIN + CALLBACK),
    )
    return stub


def browser() -> TestClient:
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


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
