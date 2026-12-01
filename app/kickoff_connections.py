"""Persistent, user-scoped provider access and browser connection routes."""

import time
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from app.kickoff_auth import Browser, Store, active_session, check_csrf
from app.kickoff_grants import locked, reveal, revoke_remote, seal
from app.kickoff_providers import (
    Provider,
    ProviderClient,
    ProviderUnavailable,
    ReconnectRequired,
)
from app.kickoff_responses import DisconnectResponse
from app.kickoff_sessions import LOGIN_SECONDS, Session, digest

router = APIRouter(prefix="/api/connections")
Active = Annotated[Session, Depends(active_session)]


@router.get("/{provider}/start")
def start_connection(
    provider: Provider, session: Active, cookie: Browser, store: Store
) -> RedirectResponse:
    owner = session.user_id
    keys = {"owner": owner, "provider": provider}
    with store.engine.begin() as db:
        db.execute(
            text("""
            INSERT INTO kickoff_connections(user_id,provider,status) VALUES (:owner,:provider,'disconnected')
            ON CONFLICT (user_id,provider) DO NOTHING
        """),
            keys,
        )
        status, _ = locked(db, owner, provider)
        if status == "connected":
            raise HTTPException(
                409, "Disconnect this provider before changing accounts."
            )
        attempt = ProviderClient(provider).start()
        db.execute(
            text("""
            INSERT INTO kickoff_connection_attempts(user_id,provider,session_hash,state_hash,sealed_attempt,expires_at)
            VALUES (:owner,:provider,:browser,:state,:sealed,:expires)
            ON CONFLICT (user_id,provider) DO UPDATE SET session_hash=excluded.session_hash,
              state_hash=excluded.state_hash, sealed_attempt=excluded.sealed_attempt, expires_at=excluded.expires_at
        """),
            {
                **keys,
                "browser": digest(cookie),
                "state": digest(attempt.state),
                "sealed": seal(owner, provider, {"verifier": attempt.verifier}),
                "expires": int(time.time()) + LOGIN_SECONDS,
            },
        )
    return RedirectResponse(attempt.url, 303)


@router.get("/{provider}/callback")
def connection_callback(
    provider: Provider, request: Request, session: Active, cookie: Browser, store: Store
) -> RedirectResponse:
    owner = session.user_id
    params = request.query_params
    trello = provider == Provider.TRELLO
    state = params.getlist("oauth_token" if trello else "state")
    if trello and not state:
        state = params.getlist("denied")
    code = params.getlist("oauth_verifier" if trello else "code")
    if len(state) != 1 or not state[0]:
        raise HTTPException(400, "Invalid connection attempt.")
    keys = {"owner": owner, "provider": provider, "browser": digest(cookie)}
    result = "error"
    with store.engine.begin() as db:
        locked(db, owner, provider)
        row = db.execute(
            text("""
            DELETE FROM kickoff_connection_attempts WHERE user_id=:owner AND provider=:provider
              AND session_hash=:browser AND state_hash=:state AND expires_at>:now
            RETURNING sealed_attempt
        """),
            {**keys, "state": digest(state[0]), "now": int(time.time())},
        ).first()
        if row is None:
            raise HTTPException(400, "Invalid or expired connection attempt.")
        if params.get("error") == "access_denied" or (trello and "denied" in params):
            result = "cancelled"
        elif "error" not in params and len(code) == 1 and code[0]:
            verifier = reveal(owner, provider, row.sealed_attempt).get("verifier")
            if not isinstance(verifier, str):
                raise ProviderUnavailable
            try:
                grant = ProviderClient(provider).finish(state[0], verifier, code[0])
            except ProviderUnavailable, ReconnectRequired:
                pass
            else:
                updated = db.execute(
                    text("""
                    UPDATE kickoff_connections SET status='connected',account_id=:account,account_label=:label,consent_expires_at=:consent_expiry,sealed_grant=:blob
                    WHERE user_id=:owner AND provider=:provider AND EXISTS (
                        SELECT 1 FROM kickoff_sessions WHERE session_hash=:browser AND user_id=:owner AND expires_at>:now)
                """),
                    {
                        **keys,
                        "account": grant.account_id,
                        "label": grant.account_label,
                        "consent_expiry": grant.expires if trello else None,
                        "blob": seal(owner, provider, asdict(grant)),
                        "now": int(time.time()),
                    },
                )
                if updated.rowcount:
                    result = "connected"
                else:
                    # The session expired during consent. Discard the new grant.
                    try:
                        ProviderClient(provider).revoke(grant)
                    except ProviderUnavailable, ReconnectRequired:
                        pass
    request.state.kickoff_result = result
    return RedirectResponse(
        f"/connections?provider={provider.value}&result={result}", 303
    )


@router.delete(
    "/{provider}", response_model=DisconnectResponse, dependencies=[Depends(check_csrf)]
)
def disconnect(provider: Provider, session: Active, store: Store) -> DisconnectResponse:
    owner = session.user_id
    keys = {"owner": owner, "provider": provider}
    with store.engine.begin() as db:
        status, blob = locked(db, owner, provider)
        db.execute(
            text(
                "DELETE FROM kickoff_connection_attempts WHERE user_id=:owner AND provider=:provider"
            ),
            keys,
        )
        db.execute(
            text("""
            UPDATE kickoff_connections SET status='disconnected',account_id=NULL,account_label=NULL,consent_expires_at=NULL,sealed_grant=NULL
            WHERE user_id=:owner AND provider=:provider
        """),
            keys,
        )
    return DisconnectResponse(
        status="disconnected",
        provider_revocation="not_connected"
        if status == "disconnected"
        else revoke_remote(owner, provider, blob),
    )
