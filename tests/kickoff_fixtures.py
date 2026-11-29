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
from sqlalchemy import create_engine, event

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
        db.execute("PRAGMA foreign_keys=ON")
        for schema in sorted(SCHEMA.parent.glob("[0-9]*.sql")):
            if not schema.name.endswith("_grants.sql"):
                db.executescript(schema.read_text())
    finally:
        db.close()
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection: sqlite3.Connection, record: object) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    store = SessionStore(engine)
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
