"""Track 2: plans, approval and one owner-scoped execution per approved revision."""

from typing import Any

from calendar_contract import CalendarError, ErrorCode
from sqlalchemy import text

from app.kickoff_providers import Provider
from app.kickoff_sessions import SessionStore
from tests.kickoff_fixtures import GoogleStub
from tests.kickoff_plan_fixtures import (
    LIST,
    OBSERVED,
    Agent,
    Providers,
    User,
    board,
    connect,
    draft,
    sign_in,
)


def create(agent: Agent, user: User, **changes: object) -> dict[str, Any]:
    response = agent.call(user, "chat", "POST", "/plans", {"plan": draft(**changes)})
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "private, no-store"
    plan: dict[str, Any] = response.json()
    return plan


def approve(user: User, plan: dict[str, Any]) -> Any:
    return user.client.post(
        f"/api/plans/{plan['plan_id']}/approval",
        headers=user.write(),
        json={"revision": plan["revision"], "digest": plan["digest"]},
    )


def publish(agent: Agent, user: User, plan: dict[str, Any], revision: int = 0) -> Any:
    return agent.call(
        user,
        "publish",
        "POST",
        f"/plans/{plan['plan_id']}/publish",
        {"revision": revision or plan["revision"]},
    )


def test_agent_drafts_browser_approves_and_publish_runs_once(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    assert plan["approved"] is False and plan["author"] == "agent"
    assert plan["destinations"] == [
        {"provider": "trello", "id": LIST, "label": "Team / To do"},
        {"provider": "calendar", "id": "primary", "label": "Primary calendar"},
        {"provider": "dropbox", "id": "/Kickoff/HW4", "label": "/Kickoff/HW4"},
    ]
    # Trello is called with the user's own grant and the Kickoff app key.
    assert f"access-{user.id}-trello" in providers.tokens[-1]
    assert "trello-key" in providers.tokens[-1]

    listed = user.client.get("/api/plans").json()["plans"]
    assert [item["plan_id"] for item in listed] == [plan["plan_id"]]
    assert listed[0]["assignment_title"] == "HW4 Kickoff"

    # Publishing before approval writes nothing.
    early = publish(agent, user, plan)
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "approval_required"
    assert providers.writes() == 0

    stale = user.client.post(
        f"/api/plans/{plan['plan_id']}/approval",
        headers=user.write(),
        json={"revision": plan["revision"], "digest": "0" * 64},
    )
    assert stale.status_code == 409
    assert (
        user.client.post(
            f"/api/plans/{plan['plan_id']}/approval",
            json={"revision": 1, "digest": plan["digest"]},
        ).status_code
        == 403
    )
    approved = approve(user, plan)
    assert approved.status_code == 200 and approved.json()["approved"] is True

    result = publish(agent, user, plan)
    assert result.status_code == 200, result.text
    record = result.json()
    assert record["status"] == "succeeded" and record["leftovers"] == []
    assert [item["status"] for item in record["items"]] == ["created"] * 3
    assert providers.cards == ["[Due 12/2 - Niriti] Write the design"]
    assert providers.events == ["Team sync"]
    folder, name, markdown = providers.summaries[0]
    assert folder == "/Kickoff/HW4" and name == f"kickoff-plan-{plan['plan_id']}.md"
    assert "`card-1`" in markdown and "`event-1`" in markdown
    assert record["summary"]["markdown"] == markdown

    # Duplicate publish requests return the recorded execution.
    again = publish(agent, user, plan)
    assert again.status_code == 200 and again.json() == record
    assert providers.writes() == 3
    view = user.client.get(f"/api/plans/{plan['plan_id']}").json()
    assert view["execution"] == record

    # The published revision stays fixed.
    edit = user.client.post(
        f"/api/plans/{plan['plan_id']}/revisions",
        headers=user.write(),
        json={"base_revision": 1, "plan": draft(assignment_title="Changed")},
    )
    assert edit.status_code == 409


def test_edit_requires_fresh_approval_and_run_token_cannot_approve(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    assert approve(user, plan).status_code == 200

    edited = user.client.post(
        f"/api/plans/{plan['plan_id']}/revisions",
        headers=user.write(),
        json={"base_revision": 1, "plan": draft(assignment_title="HW4 v2")},
    )
    assert edited.status_code == 201
    revised = edited.json()
    assert revised["revision"] == 2 and revised["approved"] is False
    assert revised["author"] == "user"

    # The earlier approval does not carry over to the edited plan.
    for revision in (1, 2):
        denied = publish(agent, user, plan, revision)
        assert denied.status_code == 409
        assert denied.json()["error"] == {
            "code": "approval_required",
            "message": "Approve the current plan revision before publishing.",
            "retryable": False,
            "step": "validate",
            "leftovers": [],
        }
    assert providers.writes() == 0

    # An edit based on an older revision is rejected rather than overwriting.
    conflict = agent.call(
        user,
        "chat",
        "POST",
        f"/plans/{plan['plan_id']}/revisions",
        {"base_revision": 1, "plan": draft()},
    )
    assert conflict.status_code == 409

    # Only the browser session approves; the Agent has no approval route.
    agent_client = type(user.client)(
        user.client.app, base_url=str(user.client.base_url)
    )
    assert (
        agent_client.post(
            f"/api/plans/{plan['plan_id']}/approval",
            json={"revision": 2, "digest": revised["digest"]},
        ).status_code
        == 401
    )
    assert approve(user, revised).status_code == 200
    assert publish(agent, user, revised).json()["status"] == "succeeded"


def test_other_users_cannot_read_edit_or_publish(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    a = sign_in(google, store, providers)
    plan = create(agent, a)
    assert approve(a, plan).status_code == 200
    b = sign_in(google, store, providers, "student-b")

    assert b.client.get("/api/plans").json() == {"plans": []}
    path = f"/api/plans/{plan['plan_id']}"
    assert b.client.get(path).status_code == 404
    assert (
        b.client.post(
            path + "/approval",
            headers=b.write(),
            json={"revision": 1, "digest": plan["digest"]},
        ).status_code
        == 404
    )
    assert publish(agent, b, plan).status_code == 404
    assert (
        agent.call(b, "progress", "GET", f"/plans/{plan['plan_id']}").status_code == 404
    )
    assert providers.writes() == 0
    providers.boards = board(a.id)
    assert publish(agent, a, plan).json()["status"] == "succeeded"


def test_reconnect_required_before_any_write(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    assert approve(user, plan).status_code == 200
    connect(store, user.id, Provider.CALENDAR, "reconnect_required")

    blocked = publish(agent, user, plan)
    assert blocked.status_code == 409
    assert blocked.json() == {
        "error": {
            "code": "reconnect_required",
            "message": "Reconnect Calendar to publish.",
            "retryable": False,
            "step": "event",
            "leftovers": [],
        }
    }
    assert blocked.headers["cache-control"] == "private, no-store"
    assert providers.writes() == 0

    # Nothing was claimed, so publishing works after reconnecting.
    connect(store, user.id, Provider.CALENDAR)
    assert publish(agent, user, plan).json()["status"] == "succeeded"


def test_list_removed_after_approval_blocks_publish(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    assert approve(user, plan).status_code == 200
    providers.boards = []
    blocked = publish(agent, user, plan)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "destination_unavailable"
    assert providers.writes() == 0


def test_unresolved_destination_blocks_approval(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers, connected=())
    # Without a Trello connection the draft is saved, but the list is unresolved.
    plan = create(agent, user)
    assert plan["destinations"][0] == {"provider": "trello", "id": LIST, "label": None}
    blocked = approve(user, plan)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "destination_required"
    assert blocked.json()["error"]["step"] == "issue"

    missing = create(agent, user, trello_list_id=None)
    assert approve(user, missing).json()["error"]["step"] == "issue"

    connect(store, user.id, Provider.TRELLO)
    observed = agent.call(
        user, "chat", "POST", "/plans", {"plan": draft(trello_list_id=OBSERVED)}
    )
    assert observed.status_code == 422


def test_failure_stops_and_reports_leftovers(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    assert approve(user, plan).status_code == 200
    providers.event_error = CalendarError(
        ErrorCode.PROVIDER_ERROR, "lost response", retryable=False
    )
    record = publish(agent, user, plan).json()
    assert record["status"] == "failed"
    assert record["failure"]["step"] == "event"
    assert [item["status"] for item in record["items"]] == [
        "created",
        "uncertain",
        "pending",
    ]
    assert record["leftovers"] == [
        {"kind": "issue", "id": "card-1", "state": "created"},
        {"kind": "event", "id": None, "state": "uncertain"},
    ]
    assert providers.summaries == [] and providers.deleted == []
    # Retrying does not repeat the Trello write.
    assert publish(agent, user, plan).json() == record
    assert len(providers.cards) == 1


def test_session_end_stops_before_the_next_write(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    assert approve(user, plan).status_code == 200

    def sign_out() -> None:
        with store.engine.begin() as db:
            db.execute(text("DELETE FROM kickoff_sessions"))

    providers.on_card.side_effect = sign_out
    record = publish(agent, user, plan).json()
    assert record["status"] == "failed"
    assert record["failure"]["code"] == "session_ended"
    assert record["leftovers"] == [
        {"kind": "issue", "id": "card-1", "state": "created"}
    ]
    assert providers.events == [] and providers.summaries == []


def test_plans_survive_logout_and_reopen_in_a_new_run(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = create(agent, user)
    user.client.post("/api/auth/logout", headers=user.write())
    again = sign_in(google, store, providers)
    assert again.id == user.id and again.run != user.run
    view = again.client.get(f"/api/plans/{plan['plan_id']}").json()
    assert view["digest"] == plan["digest"]
    assert approve(again, view).status_code == 200
    assert publish(agent, again, view).json()["status"] == "succeeded"


def test_trello_lists_offer_only_writable_lists(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    lists = user.client.get("/api/destinations/trello/lists")
    assert lists.status_code == 200
    assert lists.headers["cache-control"] == "private, no-store"
    assert lists.json() == {"lists": [{"id": LIST, "label": "Team / To do"}]}

    providers.boards_status = 401
    assert user.client.get("/api/destinations/trello/lists").status_code == 409
    status = {
        item["provider"]: item["status"]
        for item in user.client.get("/api/auth/session").json()["connections"]
    }
    assert status["trello"] == "reconnect_required"
