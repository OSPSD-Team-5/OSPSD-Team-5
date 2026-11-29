"""Browser endpoints for Kickoff's Google login and server-side sign-out."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from app.kickoff_google import CALLBACK, GOOGLE_ISSUER, GoogleLogin, get_google_login
from app.kickoff_grants import connection_status
from app.kickoff_limits import Limit, check_limit
from app.kickoff_sessions import (
    LOGIN_SECONDS,
    SESSION_SECONDS,
    Session,
    SessionStore,
    get_session_store,
)

router = APIRouter()
COOKIE = "__session"
Store = Annotated[SessionStore, Depends(get_session_store)]
Google = Annotated[GoogleLogin, Depends(get_google_login)]


def require_cookie(request: Request) -> str:
    cookie = request.cookies.get(COOKIE)
    if not cookie:
        raise HTTPException(401, "Sign in required.")
    return cookie


Browser = Annotated[str, Depends(require_cookie)]


def active_session(request: Request, cookie: Browser, store: Store) -> Session:
    session = store.lookup(cookie)
    if session is None:
        raise HTTPException(401, "Sign in required.")
    request.state.kickoff_actor = session.user_id
    check_limit(store, Limit.USER, session.user_id)
    return session


def set_cookie(response: Response, token: str, lifetime: int) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=lifetime,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


@router.get("/api/auth/google/start")
def start(request: Request, google: Google, store: Store) -> RedirectResponse:
    check_limit(
        store, Limit.LOGIN, request.client.host if request.client else "unknown"
    )
    existing = request.cookies.get(COOKIE)
    if existing and store.lookup(existing):
        return RedirectResponse("/", status_code=303)
    browser = secrets.token_urlsafe(32)
    attempt = store.begin_login(browser)
    response = RedirectResponse(google.authorization_url(attempt), status_code=303)
    set_cookie(response, browser, LOGIN_SECONDS)
    return response


@router.get(CALLBACK)
def callback(
    request: Request, cookie: Browser, google: Google, store: Store
) -> Response:
    params = request.query_params
    state = params.getlist("state")
    if len(state) != 1 or not (attempt := store.consume_login(cookie, state[0])):
        raise HTTPException(400, "Invalid or expired sign-in attempt.")
    if params.get("error") == "access_denied":
        request.state.kickoff_result = "cancelled"
        response = RedirectResponse("/?signin=cancelled", status_code=303)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
        return response
    codes = params.getlist("code")
    if "error" in params or len(codes) != 1 or not codes[0]:
        raise HTTPException(400, "Google sign-in was unsuccessful.")
    subject = google.verified_subject(codes[0], attempt)
    response = RedirectResponse("/", status_code=303)
    token, user_id = store.sign_in(GOOGLE_ISSUER, subject)
    request.state.kickoff_actor = user_id
    set_cookie(response, token, SESSION_SECONDS)
    return response


@router.get("/api/auth/session")
def get_session(
    session: Annotated[Session, Depends(active_session)],
    store: Store,
) -> dict[str, object]:
    return {
        "user": {"id": session.user_id},
        "csrf_token": session.csrf_token,
        "connections": connection_status(store, session.user_id),
    }


def check_csrf(
    request: Request, session: Annotated[Session, Depends(active_session)]
) -> None:
    tokens = request.headers.getlist("x-csrf-token")
    if len(tokens) != 1 or not secrets.compare_digest(
        tokens[0].encode(), session.csrf_token.encode()
    ):
        raise HTTPException(403, "A valid CSRF token is required.")


def end_session(cookie: str, store: SessionStore, *, everywhere: bool) -> Response:
    store.revoke(cookie, everywhere=everywhere)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
    return response


@router.post("/api/auth/logout", dependencies=[Depends(check_csrf)], status_code=204)
def logout(cookie: Browser, store: Store) -> Response:
    return end_session(cookie, store, everywhere=False)


@router.post(
    "/api/auth/logout-all", dependencies=[Depends(check_csrf)], status_code=204
)
def logout_all(cookie: Browser, store: Store) -> Response:
    return end_session(cookie, store, everywhere=True)


# Only these routes use Kickoff sessions in place of the legacy hosted bearer.
AUTH_PATHS = frozenset(route.path for route in router.routes if hasattr(route, "path"))
