"""Track 2: "What's left before [date]?" from the user's published plans."""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from calendar_contract import CalendarError, ErrorCode, Event
from fastapi import HTTPException
from issue_tracker_contract import ErrorCode as IssueErrorCode
from issue_tracker_contract import ServiceError as IssueServiceError

from app.kickoff_progress import MAX_CARD_LOOKUPS, check_cutoff
from app.kickoff_providers import Provider, ProviderUnavailable, ReconnectRequired
from app.kickoff_sessions import SessionStore
from app.kickoff_user_providers import trello_card_state
from tests.kickoff_fixtures import GoogleStub
from tests.kickoff_plan_fixtures import (
    LIST,
    SECOND,
    Agent,
    Providers,
    User,
    connect,
    sign_in,
)
from tests.test_kickoff_plans import approve, create, publish, trello_status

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
    assert body["unavailable_providers"] == [] and body["unconfirmed"] == []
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

    # A Trello outage is not reported as "reconnect"; its tasks are unconfirmed.
    providers.read_error = IssueServiceError(
        IssueErrorCode.PROVIDER_ERROR, "down", provider_involved=True, cause="x"
    )
    body = ask(user, day(5)).json()
    assert body["missing_providers"] == ["calendar"]
    assert body["unavailable_providers"] == ["trello"]
    assert body["items"] == []
    assert [item["title"] for item in body["unconfirmed"]] == [
        "Overdue",
        "Outline",
        "Finished",
    ]
    assert body["summary"].endswith(
        "Reconnect Calendar to include it. Trello could not be read right now; "
        "try again shortly. 3 tasks could not be confirmed in Trello."
    )

    connect(store, user.id, Provider.TRELLO, "reconnect_required")
    body = ask(user, day(5)).json()
    assert body["missing_providers"] == ["trello", "calendar"]
    assert body["unavailable_providers"] == []
    assert body["summary"].startswith("Nothing left")
    assert "Reconnect Trello and Calendar to include them." in body["summary"]


def test_calendar_outage_is_not_reported_as_reconnect(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    published_plan(agent, user)
    providers.upcoming_error = CalendarError(
        ErrorCode.PROVIDER_ERROR, "503", retryable=True
    )
    body = ask(user, day(5)).json()
    assert body["missing_providers"] == []
    assert body["unavailable_providers"] == ["calendar"]
    assert [item["provider"] for item in body["items"]] == ["trello"] * 3
    assert "Reconnect" not in body["summary"]
    assert body["summary"].endswith(
        "Calendar could not be read right now; try again shortly."
    )


def second_list(providers: Providers, user: User) -> None:
    providers.boards.append(
        {
            "name": "Other",
            "memberships": [{"idMember": f"{user.id}-trello", "memberType": "admin"}],
            "lists": [{"id": SECOND, "name": "Doing"}],
        }
    )


def publish_tasks(
    agent: Agent, user: User, list_id: str, *tasks: dict[str, object]
) -> None:
    plan = create(agent, user, tasks=list(tasks), events=[], trello_list_id=list_id)
    assert approve(user, plan).status_code == 200
    assert publish(agent, user, plan).json()["status"] == "succeeded"


def task(task_id: str, title: str, due: object) -> dict[str, object]:
    return {"id": task_id, "title": title, "owner": "", "due_date": due}


def test_an_open_card_moved_out_of_its_list_is_unconfirmed(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    second_list(providers, user)
    publish_tasks(agent, user, LIST, task("a", "In A", str(day(1))))
    publish_tasks(agent, user, SECOND, task("b", "In B", str(day(1))))
    # card-1 moves from its approved list A into B. Moving it does not finish it.
    providers.card_lists["card-1"] = SECOND
    body = ask(user, day(5)).json()
    assert [item["title"] for item in body["items"]] == ["In B"]
    assert [item["title"] for item in body["unconfirmed"]] == ["In A"]
    assert body["unavailable_providers"] == [] and body["missing_providers"] == []
    assert providers.card_lookups == [("card-1", LIST)]
    assert body["summary"] == (
        f"1 task and 0 events left before {day(5):%b} {day(5).day}. "
        "1 task could not be confirmed in Trello."
    )

    # Archived or deleted, it is done.
    providers.closed = {"card-1"}
    assert ask(user, day(5)).json()["unconfirmed"] == []
    providers.closed, providers.gone = set(), {"card-1"}
    body = ask(user, day(5)).json()
    assert [item["title"] for item in body["items"]] == ["In B"]
    assert body["unconfirmed"] == []


def test_a_failed_card_lookup_is_reported(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    publish_tasks(
        agent,
        user,
        LIST,
        task("a", "Moved", str(day(1))),
        task("b", "Also moved", str(day(2))),
    )
    providers.card_lists = {"card-1": SECOND, "card-2": SECOND}

    providers.card_error = ProviderUnavailable()
    body = ask(user, day(5)).json()
    assert body["unavailable_providers"] == ["trello"]
    assert body["missing_providers"] == []
    assert [item["title"] for item in body["unconfirmed"]] == ["Moved", "Also moved"]

    # Once the token is revoked, no further cards are looked up.
    providers.card_error = ReconnectRequired()
    providers.card_lookups.clear()
    body = ask(user, day(5)).json()
    assert body["missing_providers"] == ["trello"]
    assert body["unavailable_providers"] == []
    assert [item["title"] for item in body["unconfirmed"]] == ["Moved", "Also moved"]
    assert len(providers.card_lookups) == 1


def test_card_lookups_are_bounded(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    tasks = [task(f"t{n}", f"Task {n:02}", str(day(1))) for n in range(1, 31)]
    publish_tasks(agent, user, LIST, *tasks)
    providers.card_lists = {f"card-{n}": SECOND for n in range(1, 31)}
    body = ask(user, day(5)).json()
    assert len(providers.card_lookups) == MAX_CARD_LOOKUPS
    assert len(body["unconfirmed"]) == 30 and body["items"] == []


def test_items_outside_kickoff_are_not_included(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    # Open cards and events exist in the accounts, but none came from Kickoff.
    providers.filler_cards = 5
    providers.calendar_events["outside"] = Event(
        id="outside",
        title="Not from Kickoff",
        start=f"{day(1)}T15:00:00Z",
        end=f"{day(1)}T16:00:00Z",
    )
    body = ask(user, day(5)).json()
    assert body["items"] == [] and body["unconfirmed"] == []
    assert body["summary"].startswith("Nothing left")
    assert providers.card_lookups == []


def test_one_failing_list_keeps_the_other_lists(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    second_list(providers, user)
    publish_tasks(agent, user, LIST, task("a", "In A", str(day(1))))
    publish_tasks(agent, user, SECOND, task("b", "In B", str(day(1))))
    providers.list_errors[SECOND] = IssueServiceError(
        IssueErrorCode.ACCESS_DENIED, "gone", provider_involved=True, cause="x"
    )
    body = ask(user, day(5)).json()
    assert [item["title"] for item in body["items"]] == ["In A"]
    assert [item["title"] for item in body["unconfirmed"]] == ["In B"]
    assert body["unavailable_providers"] == ["trello"]
    assert body["missing_providers"] == []


def test_cards_beyond_one_page_are_looked_up(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    publish_tasks(agent, user, LIST, task("a", "Buried", str(day(1))))
    providers.filler_cards = 100
    # Not in the first page, but still open in its own list.
    body = ask(user, day(5)).json()
    assert [item["title"] for item in body["items"]] == ["Buried"]
    assert body["unconfirmed"] == []
    assert providers.card_lookups == [("card-1", LIST)]

    # Archived, it is done.
    providers.closed = {"card-1"}
    body = ask(user, day(5)).json()
    assert body["items"] == [] and body["unconfirmed"] == []


def test_undated_tasks_are_left_out(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    publish_tasks(
        agent,
        user,
        LIST,
        task("a", "Someday", None),
        task("b", "Dated", str(day(1))),
    )
    body = ask(user, day(30)).json()
    assert [item["title"] for item in body["items"]] == ["Dated"]
    assert body["unconfirmed"] == []


def test_items_sort_by_instant_across_offsets(
    google: GoogleStub, store: SessionStore, providers: Providers, agent: Agent
) -> None:
    user = sign_in(google, store, providers)
    tomorrow = day(1)
    plan = create(
        agent,
        user,
        tasks=[],
        trello_list_id=None,
        events=[
            # 18:00Z sorts before "…T17:00…" as text, but is later.
            {
                "id": "west",
                "title": "West coast",
                "start": f"{tomorrow}T10:00:00-08:00",
                "end": f"{tomorrow}T11:00:00-08:00",
            },
            {
                "id": "utc",
                "title": "UTC",
                "start": f"{tomorrow}T17:00:00Z",
                "end": f"{tomorrow}T17:30:00Z",
            },
        ],
    )
    assert approve(user, plan).status_code == 200
    assert publish(agent, user, plan).json()["status"] == "succeeded"
    body = ask(user, day(5)).json()
    assert [item["title"] for item in body["items"]] == ["UTC", "West coast"]


def test_cutoff_limit_uses_the_users_time_zone() -> None:
    # 12:00 UTC on Dec 1 is already Dec 2 in Kiritimati (UTC+14).
    now = datetime(2026, 12, 1, 12, tzinfo=UTC)
    limit = date(2027, 12, 3)  # 366 days after Dec 2
    assert check_cutoff(limit, ZoneInfo("Pacific/Kiritimati"), now) == limit
    with pytest.raises(HTTPException):
        check_cutoff(limit, ZoneInfo("UTC"), now)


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


CARD = "a" * 24


def trello_card(
    monkeypatch: pytest.MonkeyPatch, status: int, body: object
) -> list[str]:
    urls: list[str] = []

    def get(url: str, **kwargs: object) -> httpx.Response:
        urls.append(url)
        content = body if isinstance(body, str) else json.dumps(body)
        return httpx.Response(
            status, content=content.encode(), request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(httpx, "get", get)
    return urls


@pytest.mark.parametrize(
    ("body", "state"),
    [
        ({"closed": False, "idList": LIST}, "open"),
        ({"closed": False, "idList": SECOND}, "moved"),
        ({"closed": True, "idList": LIST}, "closed"),
    ],
)
def test_trello_card_state_reads_the_card(
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, object],
    state: str,
) -> None:
    user = sign_in(google, store, providers)
    urls = trello_card(monkeypatch, 200, body)
    assert trello_card_state(store, user.id, CARD, LIST) == state
    assert urls == [f"https://api.trello.com/1/cards/{CARD}?fields=closed,idList"]


def test_trello_card_state_failures(
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = sign_in(google, store, providers)
    trello_card(monkeypatch, 404, "The requested resource was not found.")
    assert trello_card_state(store, user.id, CARD, LIST) == "gone"

    for status, body in (
        (500, "oops"),
        (200, "not json"),
        (200, ["a", "list"]),
        (200, {"closed": "no", "idList": LIST}),
        (401, "invalid key"),
    ):
        trello_card(monkeypatch, status, body)
        with pytest.raises(ProviderUnavailable):
            trello_card_state(store, user.id, CARD, LIST)
    # A malformed ID is never sent.
    urls = trello_card(monkeypatch, 200, {"closed": False, "idList": LIST})
    with pytest.raises(ProviderUnavailable):
        trello_card_state(store, user.id, "card-1", LIST)
    assert urls == []

    trello_card(monkeypatch, 401, "invalid token")
    with pytest.raises(ReconnectRequired):
        trello_card_state(store, user.id, CARD, LIST)
    assert trello_status(user) == "reconnect_required"
