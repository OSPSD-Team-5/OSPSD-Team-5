"""Encrypted, owner-scoped grants for the service performing provider operations."""

import json
import os
import time
from dataclasses import asdict, dataclass
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Connection, text

from app.kickoff_providers import (
    Grant,
    Provider,
    ProviderClient,
    ProviderUnavailable,
    ReconnectRequired,
)
from app.kickoff_responses import ProviderConnection
from app.kickoff_sessions import SessionStore


def vault() -> Fernet:
    try:
        return Fernet(os.environ["KICKOFF_GRANT_KEY"])
    except KeyError, ValueError:
        raise ProviderUnavailable from None


def seal(owner: str, provider: Provider, payload: dict[str, object]) -> str:
    return vault().encrypt(json.dumps([owner, provider, payload]).encode()).decode()


def reveal(owner: str, provider: Provider, blob: str) -> dict[str, object]:
    try:
        bound_owner, bound_provider, payload = json.loads(
            vault().decrypt(blob.encode())
        )
        if (bound_owner, bound_provider) != (owner, provider) or not isinstance(
            payload, dict
        ):
            raise ValueError
        return payload
    except InvalidToken, ValueError, TypeError:
        raise ProviderUnavailable from None


def open_grant(owner: str, provider: Provider, blob: str) -> Grant:
    raw = reveal(owner, provider, blob)
    values = [
        raw.get(key)
        for key in ("account_id", "account_label", "access", "refresh", "scopes")
    ]
    expires = raw.get("expires")
    if not all(isinstance(v, str) for v in values) or not isinstance(expires, int):
        raise ProviderUnavailable
    account, label, access, refresh, scopes = values
    return Grant(
        str(account), str(label), str(access), str(refresh), str(scopes), expires
    )


def connection_status(store: SessionStore, owner: str) -> list[ProviderConnection]:
    with store.engine.connect() as db:
        rows = db.execute(
            text(
                """SELECT provider, CASE WHEN status='connected' AND consent_expires_at<=:now
                THEN 'reconnect_required' ELSE status END AS status, account_label
                FROM kickoff_connections WHERE user_id=:owner"""
            ),
            {"owner": owner, "now": int(time.time())},
        )
        known = {row.provider: row for row in rows}
    return [
        ProviderConnection(
            provider=p,
            status=known[p].status if p in known else "disconnected",
            account_label=known[p].account_label if p in known else None,
            target_label=None,
        )
        for p in Provider
    ]


def locked(db: Connection, owner: str, provider: Provider) -> tuple[str, str | None]:
    # A write lock serializes grant rotation, reconnect and disconnect on all API instances.
    row = db.execute(
        text("""
        UPDATE kickoff_connections SET status=CASE WHEN status='connected' AND consent_expires_at<=:now
        THEN 'reconnect_required' ELSE status END WHERE user_id=:owner AND provider=:provider
        RETURNING status, sealed_grant
    """),
        {"owner": owner, "provider": provider, "now": int(time.time())},
    ).first()
    return (row.status, row.sealed_grant) if row else ("disconnected", None)


@dataclass(frozen=True, repr=False)
class ProviderAccess:
    account_id: str
    access: str
    scopes: str
    expires: int

    @classmethod
    def from_grant(cls, grant: Grant) -> "ProviderAccess":
        return cls(grant.account_id, grant.access, grant.scopes, grant.expires)


def get_connection(
    store: SessionStore, owner: str, provider: Provider
) -> ProviderAccess:
    """Track 2 calls this with the verified owner immediately before each operation."""
    keys = {"owner": owner, "provider": provider}
    with store.engine.begin() as db:
        status, blob = locked(db, owner, provider)
        if status != "connected" or not blob:
            raise ReconnectRequired
        grant = open_grant(owner, provider, blob)
        margin = {Provider.CALENDAR: 240, Provider.DROPBOX: 30, Provider.TRELLO: 0}[
            provider
        ]
        if grant.expires > int(time.time()) + margin:
            return ProviderAccess.from_grant(grant)
        try:
            refreshed = ProviderClient(provider).renew(grant)
        except ReconnectRequired:
            db.execute(
                text("""
                UPDATE kickoff_connections SET status='reconnect_required', sealed_grant=NULL
                WHERE user_id=:owner AND provider=:provider
            """),
                keys,
            )
        else:
            db.execute(
                text("""
                UPDATE kickoff_connections SET sealed_grant=:blob WHERE user_id=:owner AND provider=:provider
            """),
                {**keys, "blob": seal(owner, provider, asdict(refreshed))},
            )
            return ProviderAccess.from_grant(refreshed)
    raise ReconnectRequired


def report_revoked(
    store: SessionStore, owner: str, provider: Provider, rejected: ProviderAccess
) -> None:
    """Call only on confirmed invalid credentials, conditional on the grant still matching."""
    with store.engine.begin() as db:
        status, blob = locked(db, owner, provider)
        if (
            status == "connected"
            and blob
            and ProviderAccess.from_grant(open_grant(owner, provider, blob)) == rejected
        ):
            db.execute(
                text("""
                UPDATE kickoff_connections SET status='reconnect_required', sealed_grant=NULL
                WHERE user_id=:owner AND provider=:provider
            """),
                {"owner": owner, "provider": provider},
            )


def revoke_remote(
    owner: str, provider: Provider, blob: str | None
) -> Literal["revoked", "unconfirmed"]:
    if blob:
        try:
            ProviderClient(provider).revoke(open_grant(owner, provider, blob))
            return "revoked"
        except ProviderUnavailable, ReconnectRequired:
            pass
    return "unconfirmed"
