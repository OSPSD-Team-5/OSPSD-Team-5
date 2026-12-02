"""Scripted progress chat through the Agent and real API authorization."""

import httpx
import pytest
from fastapi.testclient import TestClient
from issue_tracker_contract import ErrorCode, ServiceError

from app.kickoff_providers import Provider
from app.kickoff_sessions import SessionStore
from tests.kickoff_fixtures import GoogleStub
from tests.kickoff_plan_fixtures import LIST, SECOND, Agent, Providers, connect, sign_in
from tests.test_kickoff_agent import agent_client as agent_client
from tests.test_kickoff_progress import (
    day,
    publish_tasks,
    published_plan,
    second_list,
    task,
)


def test_chat_reports_confirmed_and_partial_results_without_writes(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = sign_in(google, store, providers)
    published_plan(agent, user)
    second_list(providers, user)
    publish_tasks(agent, user, SECOND, task("peer", "Peer review", str(day(3))))
    providers.closed.add("card-3")
    writes = providers.writes()
    original = httpx.ASGITransport.handle_async_request
    calls: list[str] = []

    async def record(
        transport: httpx.ASGITransport, request: httpx.Request
    ) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/progress/whats-left"):
            assert request.method == "GET"
            assert "X-Kickoff-Run-Token" in request.headers
            assert "Cookie" not in request.headers
            assert dict(request.url.params) == {
                "cutoff_date": str(day(5)),
                "timezone": "America/New_York",
            }
        return await original(transport, request)

    monkeypatch.setattr(httpx.ASGITransport, "handle_async_request", record)
    headers = {"Cookie": f"__session={user.client.cookies['__session']}"}
    path = f"/agent/runs/{user.run}/chat"
    question = {
        "message": f"What’s left before {day(5)}?",
        "timezone": "America/New_York",
    }
    success = agent_client.post(path, json=question, headers=headers)
    assert success.status_code == 200
    assert success.headers["cache-control"] == "private, no-store"
    body = success.json()
    assert body["status"] == "answered"
    assert body["cutoff_date"] == str(day(5))
    assert [item["title"] for item in body["items"]] == [
        "Overdue",
        "Outline",
        "Team sync",
        "Peer review",
    ]
    assert (
        body["unconfirmed"]
        == body["missing_providers"]
        == body["unavailable_providers"]
        == []
    )

    connect(store, user.id, Provider.CALENDAR, "reconnect_required")
    failure = ServiceError(
        ErrorCode.PROVIDER_ERROR,
        "Private diagnostic",
        provider_involved=True,
        cause="x",
    )
    providers.list_errors[LIST] = failure
    partial = agent_client.post(path, json=question, headers=headers)
    assert partial.status_code == 200
    body = partial.json()
    assert [item["title"] for item in body["items"]] == ["Peer review"]
    assert [item["title"] for item in body["unconfirmed"]] == [
        "Overdue",
        "Outline",
        "Finished",
    ]
    assert body["missing_providers"] == ["calendar"]
    assert body["unavailable_providers"] == ["trello"]
    assert "Confirmed items due through" in body["message"]
    assert "Reconnect Calendar" in body["message"]
    assert "Couldn't read Trello right now" in body["message"]
    assert "Private diagnostic" not in partial.text

    providers.read_error = failure
    both_lists_down = agent_client.post(path, json=question, headers=headers).json()
    assert both_lists_down["items"] == []
    assert "No confirmed items" in both_lists_down["message"]
    assert len(both_lists_down["unconfirmed"]) == 4
    assert calls == [
        f"/api/internal/runs/{user.run}/{suffix}"
        for suffix in ("authorize/progress", "progress/whats-left") * 3
    ]
    assert providers.writes() == writes


def test_chat_clarifies_cutoff_and_rejects_other_sessions(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
) -> None:
    user = sign_in(google, store, providers)
    other = sign_in(google, store, providers, "student-b")
    headers = {"Cookie": f"__session={user.client.cookies['__session']}"}
    other_headers = {"Cookie": f"__session={other.client.cookies['__session']}"}
    path = f"/agent/runs/{user.run}/chat"

    for message in (
        "What's left before Friday?",
        f"What's left before {day(1)} or {day(2)}?",
        "2026-02-30",
    ):
        reply = agent_client.post(path, json={"message": message}, headers=headers)
        assert reply.status_code == 200
        assert reply.json() == {
            "status": "awaiting_input",
            "message": "Which date should I check through? Use YYYY-MM-DD.",
        }

    date_reply = {"message": str(day(5))}
    assert (
        agent_client.post(path, json=date_reply, headers=headers).json()["status"]
        == "answered"
    )
    assert (
        agent_client.post(path, json=date_reply, headers=other_headers).status_code
        == 404
    )
    invalid_zone = {**date_reply, "timezone": "Not/A_Zone"}
    assert (
        agent_client.post(path, json=invalid_zone, headers=headers).status_code == 422
    )
    assert user.client.post("/api/auth/logout", headers=user.write()).status_code == 204
    assert agent_client.post(path, json=date_reply, headers=headers).status_code == 401
    assert providers.writes() == 0
