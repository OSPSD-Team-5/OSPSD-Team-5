"""Persistent Kickoff accounts, one-time login attempts and revocable sessions."""

import hashlib
import os
import secrets
import time
from dataclasses import dataclass
from functools import cache
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import NullPool

LOGIN_SECONDS = 600
SESSION_SECONDS = 24 * 60 * 60


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class LoginAttempt:
    state: str
    nonce: str
    verifier: str


@dataclass(frozen=True)
class Session:
    user_id: str
    csrf_token: str
    session_hash: str


class SessionStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def begin_login(self, browser: str) -> LoginAttempt:
        now = int(time.time())
        attempt = LoginAttempt(
            state=secrets.token_urlsafe(32),
            nonce=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(32),
        )
        with self.engine.begin() as db:
            db.execute(
                text("DELETE FROM kickoff_login_attempts WHERE expires_at <= :now"),
                {"now": now},
            )
            db.execute(
                text("DELETE FROM kickoff_sessions WHERE expires_at <= :now"),
                {"now": now},
            )
            db.execute(
                text("""
                INSERT INTO kickoff_login_attempts (browser_hash, state, nonce, verifier, expires_at)
                VALUES (:browser, :state, :nonce, :verifier, :expires)
            """),
                {
                    "browser": digest(browser),
                    "state": attempt.state,
                    "nonce": attempt.nonce,
                    "verifier": attempt.verifier,
                    "expires": now + LOGIN_SECONDS,
                },
            )
        return attempt

    def consume_login(self, browser: str, state: str) -> LoginAttempt | None:
        with self.engine.begin() as db:
            row = db.execute(
                text("""
                DELETE FROM kickoff_login_attempts
                WHERE browser_hash = :browser AND state = :state AND expires_at > :now
                RETURNING state, nonce, verifier
            """),
                {"browser": digest(browser), "state": state, "now": int(time.time())},
            ).first()
        return LoginAttempt(*row) if row else None

    def sign_in(self, issuer: str, subject: str) -> tuple[str, str]:
        cookie = secrets.token_urlsafe(32)
        with self.engine.begin() as db:
            identity = {"issuer": issuer, "subject": subject}
            # Lock the account through session creation so a concurrent removal
            # request either revokes this session or prevents it from being issued.
            user_id = db.scalar(
                text("""
                INSERT INTO kickoff_accounts (id,issuer,subject) VALUES (:id,:issuer,:subject)
                ON CONFLICT (issuer,subject) DO UPDATE
                  SET deletion_requested_at=kickoff_accounts.deletion_requested_at
                  WHERE kickoff_accounts.deletion_requested_at IS NULL RETURNING id
            """),
                {**identity, "id": str(uuid4())},
            )
            if user_id is None:
                raise HTTPException(403, "Account removal is pending.")
            now = int(time.time())
            db.execute(
                text("""
                INSERT INTO kickoff_sessions (session_hash,user_id,csrf_token,expires_at,authenticated_at)
                VALUES (:session,:owner,:csrf,:expires,:now)
            """),
                {
                    "session": digest(cookie),
                    "owner": user_id,
                    "csrf": secrets.token_urlsafe(32),
                    "expires": now + SESSION_SECONDS,
                    "now": now,
                },
            )
        return cookie, str(user_id)

    def lookup(self, cookie: str) -> Session | None:
        with self.engine.connect() as db:
            row = db.execute(
                text("""
                SELECT user_id, csrf_token, session_hash FROM kickoff_sessions
                WHERE session_hash = :session AND expires_at > :now
            """),
                {"session": digest(cookie), "now": int(time.time())},
            ).first()
        return Session(*row) if row else None

    def revoke(self, cookie: str, *, everywhere: bool) -> None:
        # Recheck the initiating session in the same statement as the revocation.
        predicate = (
            "user_id IN (SELECT user_id FROM kickoff_sessions "
            "WHERE session_hash = :session AND expires_at > :now)"
            if everywhere
            else "session_hash = :session AND expires_at > :now"
        )
        with self.engine.begin() as db:
            deleted = db.execute(
                text(f"DELETE FROM kickoff_sessions WHERE {predicate}"),
                {"session": digest(cookie), "now": int(time.time())},
            )
            if not deleted.rowcount:
                raise HTTPException(401, "Sign in required.")


@cache
def get_session_store() -> SessionStore:
    try:
        url = make_url(os.environ["DATABASE_URL"])
        if url.get_backend_name() != "postgresql" or url.username != "kickoff_runtime":
            raise ValueError
        sslmode = url.query.get("sslmode", "require")
        if not isinstance(sslmode, str) or sslmode not in (
            "require",
            "verify-ca",
            "verify-full",
        ):
            raise ValueError
        if "user" in url.query or "service" in url.query:
            raise ValueError
        engine = create_engine(
            url.set(drivername="postgresql+psycopg"),
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={
                "prepare_threshold": None,
                "connect_timeout": 5,
                "sslmode": sslmode,
            },
        )
    except KeyError, ValueError, ArgumentError:
        raise HTTPException(503, "Session storage is unavailable.") from None
    return SessionStore(engine)
