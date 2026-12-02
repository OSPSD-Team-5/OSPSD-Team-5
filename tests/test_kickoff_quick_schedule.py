"""Quick schedule and provider construction with one user's own connections."""

from typing import Any

import pytest
from calendar_contract import CalendarError, ErrorCode
from google.oauth2.credentials import Credentials

from app import kickoff_user_providers
from app.kickoff_providers import Provider, ProviderUnavailable, ReconnectRequired
from app.kickoff_sessions import SessionStore
from app.main import app
from tests.kickoff_fixtures import GoogleStub
from tests.kickoff_plan_fixtures import LIST, OBSERVED, Providers, connect, sign_in

PATH = "/api/workflows/scheduled-issues"


def body(**changes: object) -> dict[str, object]:
    value: dict[str, object] = {
        "title": "Write the design",
        "start": "2026-12-03T15:00:00Z",
        "end": "2026-12-03T16:00:00Z",
        "trello_list_id": LIST,
        "summary_folder": "Kickoff/Quick",
    }
    value.update(changes)
    return value


def test_quick_schedule_uses_the_signed_in_users_accounts(
    google: GoogleStub, store: SessionStore, providers: Providers
) -> None:
    user = sign_in(google, store, providers)
    assert user.client.post(PATH, json=body()).status_code == 403
    created = user.client.post(PATH, headers=user.write(), json=body())
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "private, no-store"
    result: dict[str, Any] = created.json()
    assert result["issue"] == {"id": "card-1", "title": "Write the design"}
    assert result["event"]["id"] == "event-1"
    assert providers.summaries[0][0] == "/Kickoff/Quick"


def test_quick_schedule_checks_session_and_csrf_before_the_body(
    google: GoogleStub, store: SessionStore, providers: Providers
) -> None:
    user = sign_in(google, store, providers)
    for invalid in ({"title": ""}, "not json"):
        kwargs: dict[str, Any] = (
            {"json": invalid} if isinstance(invalid, dict) else {"content": invalid}
        )
        anonymous = type(user.client)(user.client.app, base_url="https://testserver")
        assert anonymous.post(PATH, **kwargs).status_code == 401
        assert user.client.post(PATH, **kwargs).status_code == 403
    malformed = user.client.post(
        PATH,
        headers={**user.write(), "Content-Type": "application/json"},
        content="{",
    )
    assert malformed.status_code == 400
    assert malformed.json()["error"]["step"] == "validate"
    assert providers.writes() == 0


def test_quick_schedule_validates_and_checks_connections_first(
    google: GoogleStub, store: SessionStore, providers: Providers
) -> None:
    user = sign_in(google, store, providers)
    for invalid in (body(trello_list_id="nope"), body(end="2026-12-03T14:00:00Z")):
        response = user.client.post(PATH, headers=user.write(), json=invalid)
        assert response.status_code == 422
        assert response.json()["error"]["step"] == "validate"

    observed = user.client.post(
        PATH, headers=user.write(), json=body(trello_list_id=OBSERVED)
    )
    assert observed.status_code == 409
    assert observed.json()["error"]["code"] == "destination_unavailable"

    connect(store, user.id, Provider.DROPBOX, "reconnect_required")
    blocked = user.client.post(PATH, headers=user.write(), json=body())
    assert blocked.status_code == 409
    assert blocked.json()["error"] == {
        "code": "reconnect_required",
        "message": "Reconnect Dropbox to publish.",
        "retryable": False,
        "step": "summary",
        "leftovers": [],
    }
    assert providers.writes() == 0


def test_quick_schedule_keeps_m1_compensation(
    google: GoogleStub, store: SessionStore, providers: Providers
) -> None:
    user = sign_in(google, store, providers)
    providers.event_error = CalendarError(
        ErrorCode.ACCESS_DENIED, "denied", retryable=False
    )
    failed = user.client.post(PATH, headers=user.write(), json=body())
    assert failed.status_code == 403
    assert failed.json()["error"]["step"] == "event"
    assert failed.json()["error"]["leftovers"] == []
    assert providers.deleted == ["card-1"]


def test_providers_are_built_only_from_the_users_grant(
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = sign_in(google, store, providers)
    # The shared M1 settings must never be used for a Kickoff user.
    monkeypatch.setenv("TRELLO_TOKEN", "shared-token")
    monkeypatch.setenv("TRELLO_LIST_ID", OBSERVED)
    issues = kickoff_user_providers.issue_provider(store, user.id, LIST)
    headers = issues._headers()
    assert f'oauth_token="access-{user.id}-trello"' in headers["Authorization"]
    assert issues._target_list_id() == LIST
    with pytest.raises(ValueError):
        kickoff_user_providers.issue_provider(store, user.id, "")

    captured: list[Credentials] = []
    monkeypatch.setattr(
        kickoff_user_providers,
        "create_calendar_service",
        lambda *, credentials: captured.append(credentials),
    )
    kickoff_user_providers.calendar_service(store, user.id)
    assert captured[0].token == f"access-{user.id}-calendar"
    assert "https://www.googleapis.com/auth/calendar.events" in (
        captured[0].scopes or []
    )

    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    with pytest.raises(ProviderUnavailable):
        with kickoff_user_providers.summary_store(store, user.id, "/Kickoff"):
            pass

    connect(store, user.id, Provider.CALENDAR, "reconnect_required")
    with pytest.raises(ReconnectRequired):
        kickoff_user_providers.calendar_service(store, user.id)


def test_track2_response_schemas() -> None:
    spec = app.openapi()
    for path, method, code, model in (
        ("/api/plans", "get", "200", "PlanList"),
        ("/api/plans/{plan_id}", "get", "200", "PlanView"),
        ("/api/plans/{plan_id}/revisions", "post", "201", "PlanView"),
        ("/api/plans/{plan_id}/approval", "post", "200", "PlanView"),
        ("/api/plans/{plan_id}/approval", "post", "409", "PlanErrorResponse"),
        ("/api/destinations/trello/lists", "get", "200", "TrelloLists"),
        ("/api/progress/whats-left", "get", "200", "WhatsLeft"),
        (PATH, "post", "201", "ScheduledIssue"),
        (PATH, "post", "403", "WorkflowErrorResponse"),
        (PATH, "post", "409", "PlanErrorResponse"),
        (
            "/api/internal/runs/{run_id}/turns/{turn_id}/plans",
            "post",
            "201",
            "PlanView",
        ),
        (
            "/api/internal/runs/{run_id}/turns/{turn_id}/plans",
            "post",
            "200",
            "PlanView",
        ),
        (
            "/api/internal/runs/{run_id}/plans/{plan_id}/publish",
            "post",
            "200",
            "PlanExecution",
        ),
    ):
        content = spec["paths"][path][method]["responses"][code]["content"]
        assert (
            content["application/json"]["schema"]["$ref"]
            == f"#/components/schemas/{model}"
        )

    body_schema = spec["paths"][PATH]["post"]["requestBody"]["content"]
    assert set(body_schema["application/json"]["schema"]["required"]) == {
        "title",
        "start",
        "end",
        "trello_list_id",
        "summary_folder",
    }
