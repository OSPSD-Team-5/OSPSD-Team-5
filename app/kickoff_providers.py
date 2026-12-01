"""Browser authorization and lifecycle of user-owned Kickoff provider grants."""

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from http.client import HTTPException as TransportError
from http.client import HTTPSConnection
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from oauthlib.oauth1 import Client  # type: ignore[import-untyped]

# OAuthlib's signer includes callback verifiers and signatures in debug records.
logging.getLogger("oauthlib.oauth1.rfc5849").setLevel(logging.WARNING)


class Provider(StrEnum):
    CALENDAR = "calendar"
    DROPBOX = "dropbox"
    TRELLO = "trello"


class ProviderUnavailable(Exception):
    """A transient/configuration failure. Preserve any existing connection."""


class ReconnectRequired(Exception):
    """The grant is missing, expired or rejected by its provider."""


@dataclass(frozen=True, repr=False)
class Grant:
    account_id: str
    account_label: str
    access: str
    refresh: str
    scopes: str
    expires: int


@dataclass(frozen=True, repr=False)
class Attempt:
    state: str
    verifier: str
    url: str


CAL_SCOPES = "openid email https://www.googleapis.com/auth/calendar.events"
DBX_SCOPES = (
    "account_info.read files.metadata.read files.content.read files.content.write"
)
TRELLO_SCOPE = "read,write"


def required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ProviderUnavailable
    return value


def field(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ProviderUnavailable
    return value


def endpoint(
    method: str,
    url: str,
    *,
    form: dict[str, str] | None = None,
    authorization: str = "",
    form_response: bool = False,
) -> dict[str, object]:
    # Provider endpoints are chosen by this module. Never log the token-bearing
    # Trello revoke URL or forward the Authorization header through a redirect.
    parts = urlsplit(url)
    assert parts.scheme == "https" and parts.hostname
    conn = HTTPSConnection(parts.hostname, timeout=8)
    headers = {"Authorization": authorization} if authorization else {}
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    try:
        conn.request(
            method,
            path,
            body=urlencode(form) if form is not None else None,
            headers=headers,
        )
        response = conn.getresponse()
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ProviderUnavailable
        if not 200 <= response.status < 300:
            if response.status in (400, 401):
                try:
                    rejection = json.loads(raw)
                except ValueError:
                    rejection = None
                if (
                    isinstance(rejection, dict)
                    and rejection.get("error") == "invalid_grant"
                ):
                    raise ReconnectRequired
            raise ProviderUnavailable
        if method == "DELETE" or parts.path.endswith("/revoke"):
            return {}
        if form_response:
            return dict(parse_qsl(raw.decode(), strict_parsing=True))
        if not raw:
            return {}
        data = json.loads(raw)
        if not isinstance(data, dict):
            # Some providers return JSON null or a string on successful revoke.
            return {}
        return data
    except OSError, TransportError, ValueError:
        raise ProviderUnavailable from None
    finally:
        conn.close()


class ProviderClient:
    def __init__(self, provider: Provider) -> None:
        self.provider = provider
        root = required("KICKOFF_PUBLIC_ORIGIN")
        parts = urlsplit(root)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ProviderUnavailable
        self.callback = f"{root.rstrip('/')}/api/connections/{provider}/callback"
        prefix = {
            Provider.CALENDAR: "KICKOFF_GOOGLE",
            Provider.DROPBOX: "KICKOFF_DROPBOX",
            Provider.TRELLO: "KICKOFF_TRELLO",
        }[provider]
        self.key = required(prefix + "_CLIENT_ID")
        self.secret = required(prefix + "_CLIENT_SECRET")

    def trello_exchange(self, path: str, **oauth: str) -> dict[str, object]:
        url = "https://trello.com/1/" + path
        signer = Client(self.key, client_secret=self.secret, **oauth)
        _, headers, _ = signer.sign(url, http_method="POST")
        return endpoint(
            "POST", url, authorization=headers["Authorization"], form_response=True
        )

    def start(self) -> Attempt:
        if self.provider == Provider.TRELLO:
            data = self.trello_exchange(
                "OAuthGetRequestToken", callback_uri=self.callback
            )
            if data.get("oauth_callback_confirmed") != "true":
                raise ProviderUnavailable
            state, verifier = (
                field(data, "oauth_token"),
                field(data, "oauth_token_secret"),
            )
            url = "https://trello.com/1/OAuthAuthorizeToken?" + urlencode(
                {
                    "oauth_token": state,
                    "scope": TRELLO_SCOPE,
                    "expiration": "30days",
                    "name": "Kickoff",
                }
            )
            return Attempt(state, verifier, url)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        params = {
            "state": state,
            "client_id": self.key,
            "redirect_uri": self.callback,
            "response_type": "code",
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
        if self.provider == Provider.CALENDAR:
            url = "https://accounts.google.com/o/oauth2/v2/auth"
            params.update(scope=CAL_SCOPES, access_type="offline", prompt="consent")
        else:
            url = "https://www.dropbox.com/oauth2/authorize"
            params.update(scope=DBX_SCOPES, token_access_type="offline")
        return Attempt(state, verifier, url + "?" + urlencode(params))

    def oauth_tokens(self, fields: dict[str, str]) -> dict[str, object]:
        url = (
            "https://oauth2.googleapis.com/token"
            if self.provider == Provider.CALENDAR
            else "https://api.dropboxapi.com/oauth2/token"
        )
        return endpoint(
            "POST",
            url,
            form={**fields, "client_id": self.key, "client_secret": self.secret},
        )

    def trello_header(self, token: str) -> str:
        return f'OAuth oauth_consumer_key="{quote(self.key, safe="")}", oauth_token="{quote(token, safe="")}"'

    def finish(self, state: str, verifier: str, code: str) -> Grant:
        now = int(time.time())
        if self.provider == Provider.TRELLO:
            data = self.trello_exchange(
                "OAuthGetAccessToken",
                resource_owner_key=state,
                resource_owner_secret=verifier,
                verifier=code,
            )
            token = field(data, "oauth_token")
            account = endpoint(
                "GET",
                "https://api.trello.com/1/members/me?fields=id,username",
                authorization=self.trello_header(token),
            )
            details = endpoint(
                "GET",
                "https://api.trello.com/1/tokens/"
                + quote(token, safe="")
                + "?fields=idMember,dateExpires",
                authorization=self.trello_header(token),
            )
            if field(details, "idMember") != field(account, "id"):
                raise ProviderUnavailable
            try:
                expiry = datetime.fromisoformat(field(details, "dateExpires"))
                if expiry.tzinfo is None or expiry.timestamp() <= now:
                    raise ValueError
            except ValueError:
                raise ProviderUnavailable from None
            return Grant(
                field(account, "id"),
                field(account, "username"),
                token,
                "",
                TRELLO_SCOPE,
                int(expiry.timestamp()),
            )
        data = self.oauth_tokens(
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.callback,
                "code": code,
                "code_verifier": verifier,
            }
        )
        token, refresh = field(data, "access_token"), field(data, "refresh_token")
        if self.provider == Provider.CALENDAR:
            account = endpoint(
                "GET",
                "https://openidconnect.googleapis.com/v1/userinfo",
                authorization="Bearer " + token,
            )
            account_id, label = field(account, "sub"), field(account, "email")
            scopes = field(data, "scope")
            if "https://www.googleapis.com/auth/calendar.events" not in scopes.split():
                raise ReconnectRequired
        else:
            account = endpoint(
                "POST",
                "https://api.dropboxapi.com/2/users/get_current_account",
                authorization="Bearer " + token,
            )
            account_id, label = field(account, "account_id"), field(account, "email")
            if account_id != field(data, "account_id"):
                raise ProviderUnavailable
            scopes = field(data, "scope")
            if not set(DBX_SCOPES.split()).issubset(scopes.split()):
                raise ReconnectRequired
        return Grant(account_id, label, token, refresh, scopes, now + lifetime(data))

    def renew(self, grant: Grant) -> Grant:
        if not grant.refresh:
            raise ReconnectRequired
        data = self.oauth_tokens(
            {"grant_type": "refresh_token", "refresh_token": grant.refresh}
        )
        replacement = data.get("refresh_token", grant.refresh)
        if not isinstance(replacement, str) or not replacement:
            raise ProviderUnavailable
        scopes = data.get("scope", grant.scopes)
        needed = (
            {"https://www.googleapis.com/auth/calendar.events"}
            if self.provider == Provider.CALENDAR
            else set(DBX_SCOPES.split())
        )
        if not isinstance(scopes, str) or not needed.issubset(scopes.split()):
            raise ReconnectRequired
        return replace(
            grant,
            scopes=scopes,
            access=field(data, "access_token"),
            refresh=replacement,
            expires=int(time.time()) + lifetime(data),
        )

    def revoke(self, grant: Grant) -> None:
        if self.provider == Provider.CALENDAR:
            endpoint(
                "POST",
                "https://oauth2.googleapis.com/revoke",
                form={"token": grant.refresh or grant.access},
            )
        elif self.provider == Provider.DROPBOX:
            if grant.expires <= int(time.time()) + 30:
                grant = self.renew(grant)
            endpoint(
                "POST",
                "https://api.dropboxapi.com/2/auth/token/revoke",
                authorization="Bearer " + grant.access,
            )
        else:
            endpoint(
                "DELETE",
                "https://api.trello.com/1/tokens/" + quote(grant.access, safe=""),
                authorization=self.trello_header(grant.access),
            )


def lifetime(data: dict[str, object]) -> int:
    value = data.get("expires_in")
    if not isinstance(value, int) or value <= 0:
        raise ProviderUnavailable
    return value
