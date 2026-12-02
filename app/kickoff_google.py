"""Google OpenID Connect for Kickoff sign-in, independent of Calendar grants."""

import base64
import hashlib
import os
import secrets
from dataclasses import dataclass
from functools import partial
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException
from google.auth import exceptions as google_errors
from google.auth.transport.requests import (
    Request as GoogleRequest,
)
from google.oauth2 import id_token

from app.kickoff_sessions import LoginAttempt

GOOGLE_ISSUER = "https://accounts.google.com"
CALLBACK = "/api/auth/google/callback"


@dataclass(frozen=True, repr=False)
class GoogleLogin:
    client_id: str
    client_secret: str
    redirect_uri: str

    def authorization_url(self, attempt: LoginAttempt) -> str:
        challenge = hashlib.sha256(attempt.verifier.encode("ascii")).digest()
        params = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "scope": "openid",
                "state": attempt.state,
                "nonce": attempt.nonce,
                "code_challenge_method": "S256",
                "code_challenge": base64.urlsafe_b64encode(challenge)
                .rstrip(b"=")
                .decode(),
            }
        )
        return f"{GOOGLE_ISSUER}/o/oauth2/v2/auth?{params}"

    def verified_subject(self, code: str, attempt: LoginAttempt) -> str:
        try:
            response = httpx.post(
                "https://oauth2.googleapis.com/token",
                timeout=8,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "redirect_uri": self.redirect_uri,
                    "code_verifier": attempt.verifier,
                },
            )
            if response.status_code == 400:
                raise HTTPException(401, "Google sign-in was rejected.")
            response.raise_for_status()
            token = response.json()["id_token"]
            if not isinstance(token, str) or not token:
                raise ValueError
            claims = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
                token, partial(GoogleRequest(), timeout=8), audience=self.client_id
            )
            nonce, subject = claims.get("nonce"), claims.get("sub")
            if (
                not isinstance(nonce, str)
                or not secrets.compare_digest(nonce.encode(), attempt.nonce.encode())
                or not isinstance(subject, str)
                or not subject
                or len(subject) > 255
                or claims.get("azp", self.client_id) != self.client_id
            ):
                raise ValueError
            return subject
        except httpx.HTTPError, google_errors.TransportError:
            raise HTTPException(503, "Google sign-in is unavailable.") from None
        except ValueError, TypeError, KeyError, google_errors.GoogleAuthError:
            raise HTTPException(401, "Google sign-in was rejected.") from None


def get_google_login() -> GoogleLogin:
    try:
        client_id = os.environ["KICKOFF_GOOGLE_CLIENT_ID"]
        secret = os.environ["KICKOFF_GOOGLE_CLIENT_SECRET"]
        redirect = os.environ["KICKOFF_GOOGLE_REDIRECT_URI"]
        uri = urlsplit(redirect)
        if (
            not client_id
            or not secret
            or uri.scheme != "https"
            or not uri.hostname
            or uri.username is not None
            or uri.path != CALLBACK
            or uri.fragment
            or uri.query
        ):
            raise ValueError
    except KeyError, ValueError:
        raise HTTPException(503, "Google sign-in is unavailable.") from None
    return GoogleLogin(client_id, secret, redirect)
