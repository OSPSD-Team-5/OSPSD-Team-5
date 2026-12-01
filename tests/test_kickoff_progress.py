"""Track 2: "What's left before [date]?" from the user's published plans."""

from datetime import date, timedelta
from typing import Any

from issue_tracker_contract import ErrorCode as IssueErrorCode
from issue_tracker_contract import ServiceError as IssueServiceError

from app.kickoff_providers import Provider
from app.kickoff_sessions import SessionStore
from tests.kickoff_fixtures import GoogleStub
from tests.kickoff_plan_fixtures import Agent, Providers, User, connect, sign_in
from tests.test_kickoff_plans import approve, create, publish

PATH = "/api/progress/whats-left"
TODAY = date.today()


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def published_plan(agent: Agent, user: User) -> dict[str, Any]:
    plan = create(
        agent,
        user,
        tasks=[
            {"id": "late", "title": "Overdue", "owner": "", "due_date": str(day(-1))},
            {"id": "soon", "title": "Outline", "owner": "Jim", "due_date": str(day(1))},
            {
                "id": "done",
                "title": "Finished",
                "owner": "Juno",
                "due_date": str(day(2)),
            },
            {
                "id": "later",
                "title": "Final",
                "owner": "Kristie",
                "due_date": str(day(9)),
            },
        ],
        events=[
            {
                "id": "sync",
                "title": "Team sync",
                "start": f"{day(2)}T15:00:00Z",
                "end": f"{day(2)}T16:00:00Z",
            },
            {
                "id": "demo",
                "title": "Demo",
                "start": f"{day(12)}T15:00:00Z",
                "end": f"{day(12)}T16:00:00Z",
            },
        ],
    )
    assert approve(user, plan).status_code == 200
    assert publish(agent, user, plan).json()["status"] == "succeeded"
    return plan


def ask(user: User, cutoff: date, **params: str) -> Any:
    return user.client.get(PATH, params={"cutoff_date": str(cutoff), **params})


def test_whats_left_lists_open_tasks_and_upcoming_events_before_the_date(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    plan = published_plan(agent, user)
    providers.closed = {"card-3"}  # "Finished" was moved out of the list.

    response = ask(user, day(5), question="What's left before the demo?")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["question"] == "What's left before the demo?"
    assert body["missing_providers"] == []
    assert [(item["provider"], item["title"]) for item in body["items"]] == [
        ("trello", "Overdue"),
        ("trello", "Outline"),
        ("calendar", "Team sync"),
    ]
    outline = body["items"][1]
    assert outline == {
        "id": "card-2",
        "provider": "trello",
        "title": "Outline",
        "due_at": str(day(1)),
        "owner": "Jim",
        "url": "https://trello.com/c/card-2",
        "plan_id": plan["plan_id"],
        "assignment_title": "HW4 Kickoff",
    }
    assert body["summary"].startswith("2 tasks and 1 event left before ")

    # A later cutoff includes the later task and event.
    later = ask(user, day(20)).json()
    assert {item["title"] for item in later["items"]} == {
        "Overdue",
        "Outline",
        "Final",
        "Team sync",
        "Demo",
    }

    # Another user's plans are never included.
    other = sign_in(google, store, providers, "student-b")
    empty = ask(other, day(20)).json()
    assert empty["items"] == [] and empty["summary"].startswith("Nothing left")


def test_disconnected_provider_is_reported_and_the_rest_still_returned(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    published_plan(agent, user)

    connect(store, user.id, Provider.CALENDAR, "reconnect_required")
    body = ask(user, day(5)).json()
    assert body["missing_providers"] == ["calendar"]
    assert [item["provider"] for item in body["items"]] == ["trello"] * 3
    assert body["summary"].endswith("Reconnect Calendar to include it.")

    providers.read_error = IssueServiceError(
        IssueErrorCode.PROVIDER_ERROR, "down", provider_involved=True, cause="x"
    )
    body = ask(user, day(5)).json()
    assert body["missing_providers"] == ["trello", "calendar"]
    assert body["items"] == []
    assert body["summary"].endswith("Reconnect Trello and Calendar to include them.")


def test_agent_reads_with_a_progress_token_and_inputs_are_checked(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    published_plan(agent, user)
    path = f"/progress/whats-left?cutoff_date={day(5)}&timezone=America/New_York"
    response = agent.call(user, "progress", "GET", path)
    assert response.status_code == 200
    assert len(response.json()["items"]) == 4

    assert ask(user, day(5), timezone="Mars/Olympus").status_code == 422
    assert ask(user, day(400)).status_code == 422
    assert user.client.get(PATH).status_code == 422
    signed_out = type(user.client)(user.client.app, base_url=str(user.client.base_url))
    assert signed_out.get(PATH, params={"cutoff_date": str(day(5))}).status_code == 401
