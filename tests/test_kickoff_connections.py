"""Real routes, database, grant encryption and OAuth construction with offline providers."""

from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import kickoff_providers
from app.kickoff_grants import get_connection, open_grant, report_revoked
from app.kickoff_providers import (
    CAL_SCOPES,
    DBX_SCOPES,
    Provider,
    ProviderUnavailable,
    ReconnectRequired,
)
from app.kickoff_sessions import SessionStore
from tests.kickoff_fixtures import GoogleStub, browser


class ProviderTransport:
    def __init__(self) -> None:
        self.renewals = 0
        self.fail: type[Exception] | None = None
        self.fail_revoke = False

    def __call__(
        self,
        method: str,
        url: str,
        *,
        form: dict[str, str] | None = None,
        authorization: str = "",
        form_response: bool = False,
    ) -> dict[str, object]:
        if "OAuthGetRequestToken" in url:
            assert (
                "oauth_signature=" in authorization
                and "oauth_callback=" in authorization
            )
            return {
                "oauth_token": "request-token",
                "oauth_token_secret": "request-secret",
                "oauth_callback_confirmed": "true",
            }
        if "OAuthGetAccessToken" in url:
            assert (
                "oauth_verifier=" in authorization
                and "oauth_signature=" in authorization
            )
            return {"oauth_token": "trello-access"}
        if "/tokens/" in url and method == "GET":
            return {"idMember": "trello-account", "dateExpires": "2099-01-01T00:00:00Z"}
        if "/members/me" in url:
            return {"id": "trello-account", "username": "Trello Student"}
        if "userinfo" in url:
            return {"sub": "calendar-account", "email": "calendar@example.test"}
        if "get_current_account" in url:
            return {"account_id": "dropbox-account", "email": "dropbox@example.test"}
        if "revoke" in url or method == "DELETE":
            if self.fail_revoke:
                raise ProviderUnavailable
            return {}
        assert form and method == "POST"
        if form["grant_type"] == "refresh_token":
            self.renewals += 1
            if self.fail:
                raise self.fail
            return {
                "access_token": "renewed",
                "refresh_token": "rotated",
                "expires_in": 3600,
            }
        assert form["grant_type"] == "authorization_code" and form["code_verifier"]
        return {
            "access_token": "sample-access",
            "refresh_token": "sample-refresh",
            "expires_in": 5,
            "scope": DBX_SCOPES if "dropbox" in url else CAL_SCOPES,
            "account_id": "dropbox-account",
        }


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> ProviderTransport:
    monkeypatch.setenv("KICKOFF_GRANT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("KICKOFF_PUBLIC_ORIGIN", "https://kickoff.test")
    for name in ["GOOGLE", "DROPBOX", "TRELLO"]:
        monkeypatch.setenv(f"KICKOFF_{name}_CLIENT_ID", "app-key")
        monkeypatch.setenv(f"KICKOFF_{name}_CLIENT_SECRET", "app-secret")
    result = ProviderTransport()
    monkeypatch.setattr(kickoff_providers, "endpoint", result)
    return result


def start(client: TestClient, p: Provider) -> dict[str, str]:
    url = client.get(f"/api/connections/{p}/start")
    assert url.status_code == 303
    query = parse_qs(urlsplit(url.headers["location"]).query)
    if p == Provider.TRELLO:
        assert query["expiration"] == ["30days"]
        return {
            "oauth_token": query["oauth_token"][0],
            "oauth_verifier": "test-verifier",
        }
    assert query["code_challenge_method"] == ["S256"]
    return {"state": query["state"][0], "code": "example"}


@pytest.mark.parametrize("p", list(Provider))
def test_connection_lifecycle(
    p: Provider, google: GoogleStub, store: SessionStore, transport: ProviderTransport
) -> None:
    a, b, other_device = browser(), browser(), browser()
    csrf = google.login(a)
    google.login(other_device)
    google.login(b, "second")
    owner = a.get("/api/auth/session").json()["user"]["id"]
    other = b.get("/api/auth/session").json()["user"]["id"]
    params = start(a, p)
    callback = f"/api/connections/{p}/callback"
    for wrong in (b, other_device):
        assert wrong.get(callback, params=params).status_code == 400
    done = a.get(callback, params=params)
    assert done.headers["location"] == f"/connections?provider={p}&result=connected"
    assert a.get(callback, params=params).status_code == 400
    session = a.get("/api/auth/session")
    status = next(c for c in session.json()["connections"] if c["provider"] == p)
    assert status["status"] == "connected" and status["account_label"]
    assert "sample-access" not in session.text and "sample-refresh" not in session.text
    with pytest.raises(ReconnectRequired):
        get_connection(store, other, p)
    store.engine.dispose()
    grant = get_connection(store, owner, p)
    if p != Provider.TRELLO:
        assert grant.access == "renewed"
        assert get_connection(store, owner, p) == grant and transport.renewals == 1
    with store.engine.connect() as db:
        sealed = db.scalar(
            text("SELECT sealed_grant FROM kickoff_connections WHERE user_id=:id"),
            {"id": owner},
        )
        assert isinstance(sealed, str) and grant.access not in sealed
        if p != Provider.TRELLO:
            assert open_grant(owner, p, sealed).refresh == "rotated"
    path = f"/api/connections/{p}"
    assert a.delete(path).status_code == 403
    transport.fail_revoke = True
    result = a.delete(path, headers={"X-CSRF-Token": csrf})
    assert result.json() == {
        "status": "disconnected",
        "provider_revocation": "unconfirmed",
    }
    with pytest.raises(ReconnectRequired):
        get_connection(store, owner, p)


def test_refresh_failure_and_reconnect(
    google: GoogleStub, store: SessionStore, transport: ProviderTransport
) -> None:
    a = browser()
    google.login(a)
    owner = a.get("/api/auth/session").json()["user"]["id"]
    p = Provider.DROPBOX
    params = start(a, p)
    a.get("/api/connections/dropbox/callback", params=params)
    transport.fail = ProviderUnavailable
    with pytest.raises(ProviderUnavailable):
        get_connection(store, owner, p)

    def states() -> str:
        return str(
            next(
                c["status"]
                for c in a.get("/api/auth/session").json()["connections"]
                if c["provider"] == "dropbox"
            )
        )

    assert states() == "connected"
    transport.fail = ReconnectRequired
    with pytest.raises(ReconnectRequired):
        get_connection(store, owner, p)
    assert states() == "reconnect_required"
    a.get("/api/connections/dropbox/callback", params=start(a, p))
    transport.fail = None
    grant = get_connection(store, owner, p)
    report_revoked(store, owner, p, grant)
    assert states() == "reconnect_required"


@pytest.mark.parametrize("provider", [Provider.CALENDAR, Provider.DROPBOX])
def test_provider_pkce_matches_sent_verifier(
    provider: Provider, transport: ProviderTransport
) -> None:
    import base64
    import hashlib

    from app.kickoff_providers import ProviderClient

    auth = ProviderClient(provider).start()
    query = parse_qs(urlsplit(auth.url).query)
    digest = (
        base64.urlsafe_b64encode(hashlib.sha256(auth.verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    assert query["code_challenge"] == [digest]
    assert auth.verifier not in auth.url


def test_cancel_preserves_other_users_connection(
    google: GoogleStub, store: SessionStore, transport: ProviderTransport
) -> None:
    a, b = browser(), browser()
    acsrf = google.login(a)
    google.login(b, "another-student")
    provider = Provider.TRELLO
    route = "/api/connections/trello/callback"
    assert "connected" in b.get(route, params=start(b, provider)).headers["location"]
    state = start(a, provider)["oauth_token"]
    cancelled = a.get(route, params={"denied": state})
    assert cancelled.headers["location"].endswith("result=cancelled")
    assert a.get(route, params={"denied": state}).status_code == 400
    a.delete("/api/connections/trello", headers={"X-CSRF-Token": acsrf})
    owner = b.get("/api/auth/session").json()["user"]["id"]
    assert get_connection(store, owner, provider).account_id == "trello-account"


def test_disconnect_commits_before_contacting_provider(
    google: GoogleStub,
    store: SessionStore,
    transport: ProviderTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = browser()
    csrf = google.login(client)
    owner = client.get("/api/auth/session").json()["user"]["id"]
    path = "/api/connections/trello"
    client.get(path + "/callback", params=start(client, Provider.TRELLO))
    calls = []

    def observe_revoke(
        method: str, url: str, *, authorization: str
    ) -> dict[str, object]:
        assert method == "DELETE"
        calls.append(method)
        with store.engine.connect() as db:
            row = db.execute(
                text("""
                SELECT status, sealed_grant FROM kickoff_connections
                WHERE user_id=:owner AND provider='trello'
            """),
                {"owner": owner},
            ).one()
            assert tuple(row) == ("disconnected", None)
        raise ProviderUnavailable

    monkeypatch.setattr(kickoff_providers, "endpoint", observe_revoke)
    headers = {"X-CSRF-Token": csrf}
    assert client.delete(path, headers=headers).json() == {
        "status": "disconnected",
        "provider_revocation": "unconfirmed",
    }
    assert (
        client.delete(path, headers=headers).json()["provider_revocation"]
        == "not_connected"
    )
    assert calls == ["DELETE"]
