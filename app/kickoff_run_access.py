"""API-side authorization shared with the Kickoff Agent and tool handlers."""

import os
import secrets
import time
from collections.abc import Callable
from enum import StrEnum
from functools import partial
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from google.auth import exceptions as google_errors
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from sqlalchemy import text

from app.kickoff_auth import Browser, Store, active_session, check_csrf
from app.kickoff_limits import Limit, check_limit
from app.kickoff_responses import StartRunResponse
from app.kickoff_sessions import Session, SessionStore, digest

router = APIRouter()
RUN_SECONDS = 300


class Operation(StrEnum):
    PROGRESS = "progress"
    CHAT = "chat"
    CANCEL = "cancel"
    PUBLISH = "publish"


def agent_identity(request: Request) -> None:
    audience = os.getenv("KICKOFF_AGENT_AUDIENCE")
    expected = os.getenv("KICKOFF_AGENT_SUBJECT")
    if not audience or not expected:
        raise HTTPException(503, "Agent authentication is unavailable.")
    headers = request.headers.getlist("authorization")
    if len(headers) != 1:
        raise HTTPException(401, "Agent identity required.")
    scheme, _, token = headers[0].partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Agent identity required.")
    try:
        claims = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
            token, partial(GoogleRequest(), timeout=8), audience=audience
        )
    except google_errors.TransportError:
        raise HTTPException(503, "Agent authentication is unavailable.") from None
    except ValueError, TypeError, KeyError, google_errors.GoogleAuthError:
        raise HTTPException(401, "Agent identity required.") from None
    if claims.get("sub") != expected:
        raise HTTPException(403, "Agent identity is not authorized.")


@router.post(
    "/api/runs",
    status_code=201,
    response_model=StartRunResponse,
    dependencies=[Depends(check_csrf)],
)
def start_run(cookie: Browser, store: Store) -> StartRunResponse:
    run = uuid4()
    with store.engine.begin() as db:
        result = db.execute(
            text("""
          INSERT INTO kickoff_run_access(run_id,session_hash)
          SELECT :run,session_hash FROM kickoff_sessions WHERE session_hash=:session AND expires_at>:now
        """),
            {"run": str(run), "session": digest(cookie), "now": int(time.time())},
        )
        if not result.rowcount:
            raise HTTPException(401, "Sign in required.")
    return StartRunResponse(run_id=run)


@router.post(
    "/api/internal/runs/{run_id}/authorize/{operation}",
    dependencies=[Depends(agent_identity)],
)
def issue_run_token(
    run_id: UUID,
    operation: Operation,
    request: Request,
    cookie: Browser,
    session: Annotated[Session, Depends(active_session)],
    store: Store,
) -> dict[str, object]:
    """The Agent forwards the browser cookie and, for writes, the browser's CSRF header."""
    if operation != Operation.PROGRESS:
        check_csrf(request, session)
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    with store.engine.begin() as db:
        db.execute(
            text("DELETE FROM kickoff_run_tokens WHERE expires_at<=:now"), {"now": now}
        )
        result = db.execute(
            text("""
            INSERT INTO kickoff_run_tokens(token_hash,run_id,operation,expires_at)
            SELECT :token,r.run_id,:operation,:expiry FROM kickoff_run_access r
            JOIN kickoff_sessions s ON r.session_hash=s.session_hash
            WHERE r.run_id=:run AND s.session_hash=:session AND s.user_id=:owner AND s.expires_at>:now
        """),
            {
                "token": digest(token),
                "operation": operation,
                "expiry": now + RUN_SECONDS,
                "run": str(run_id),
                "session": digest(cookie),
                "owner": session.user_id,
                "now": now,
            },
        )
        if not result.rowcount:
            raise HTTPException(404, "Run unavailable.")
    return {"run_token": token, "expires_in": RUN_SECONDS}


def run_owner(
    operation: Operation,
) -> Callable[[UUID, Request, SessionStore, None], str]:
    """Attach to each tool route with a server-selected operation. Returns the verified owner."""

    def verify(
        run_id: UUID,
        request: Request,
        store: Store,
        identity: Annotated[None, Depends(agent_identity)],
    ) -> str:
        tokens = request.headers.getlist("x-kickoff-run-token")
        if len(tokens) != 1 or not tokens[0]:
            raise HTTPException(401, "Run authorization required.")
        with store.engine.connect() as db:
            owner = db.scalar(
                text("""
                SELECT s.user_id FROM kickoff_run_tokens t
                JOIN kickoff_run_access r ON r.run_id=t.run_id
                JOIN kickoff_sessions s ON s.session_hash=r.session_hash
                WHERE t.token_hash=:token AND r.run_id=:run AND t.operation=:operation
                    AND t.expires_at>:now AND s.expires_at>:now
            """),
                {
                    "token": digest(tokens[0]),
                    "run": str(run_id),
                    "operation": operation,
                    "now": int(time.time()),
                },
            )
        if not isinstance(owner, str):
            raise HTTPException(403, "Run authorization denied.")
        request.state.kickoff_actor = owner
        check_limit(store, Limit.USER, owner)
        return owner

    return verify
