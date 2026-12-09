"""Signed-in users, their connections, an authorized Agent and fake providers."""

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from calendar_contract import CalendarError, CreateEvent, Event
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from issue_tracker_contract import Issue
from sqlalchemy import text

from app import (
    kickoff_progress,
    kickoff_publish,
    kickoff_quick_schedule,
    kickoff_run_access,
)
from app.kickoff_grants import get_connection, seal
from app.kickoff_providers import Grant, Provider
from app.kickoff_sessions import SessionStore
from app.kickoff_user_providers import CardState
from app.summary_storage import StoredSummary, SummaryStorageError
from tests.kickoff_fixtures import GoogleStub, browser
from tests.test_kickoff_run_access import service_token

LIST = "a" * 24
OBSERVED = "b" * 24
SECOND = "c" * 24
SCOPES = {
    Provider.CALENDAR: "openid email https://www.googleapis.com/auth/calendar.events",
    Provider.DROPBOX: "account_info.read files.content.write",
    Provider.TRELLO: "read,write",
}


@dataclass
class User:
    client: TestClient
    csrf: str
    id: str
    run: str = ""

    def write(self) -> dict[str, str]:
        return {"X-CSRF-Token": self.csrf}


def connect(
    store: SessionStore,
    owner: str,
    provider: Provider,
    status: str = "connected",
    account: str = "",
) -> None:
    now = int(time.time())
    grant = Grant(
        account_id=account or f"{owner}-{provider}",
        account_label=f"{provider}@example.test",
        access=f"access-{owner}-{provider}",
        refresh="refresh",
        scopes=SCOPES[provider],
        expires=now + 3600,
    )
    with store.engine.begin() as db:
        db.execute(
            text("""
            INSERT INTO kickoff_connections(user_id,provider,status,account_id,
                account_label,consent_expires_at,sealed_grant)
            VALUES (:owner,:provider,:status,:account,:label,:expiry,:grant)
            ON CONFLICT (user_id,provider) DO UPDATE SET status=excluded.status,
                sealed_grant=excluded.sealed_grant, account_id=excluded.account_id
        """),
            {
                "owner": owner,
                "provider": provider,
                "status": status,
                "account": grant.account_id,
                "label": grant.account_label,
                "expiry": now + 86400,
                "grant": seal(owner, provider, grant.__dict__)
                if status == "connected"
                else None,
            },
        )


@dataclass
class Providers:
    """Records every provider write so tests can count side effects."""

    cards: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    summaries: list[tuple[str, str, str]] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    on_card: Mock = field(default_factory=Mock)
    event_error: CalendarError | None = None
    summary_error: SummaryStorageError | None = None
    boards: list[dict[str, object]] = field(default_factory=list)
    boards_status: int = 200
    boards_body: str | None = None
    tokens: list[str] = field(default_factory=list)
    # Archived and deleted cards, and created events.
    closed: set[str] = field(default_factory=set)
    gone: set[str] = field(default_factory=set)
    # Single-card lookups (card ID, expected list) and their optional failure.
    card_lookups: list[tuple[str, str]] = field(default_factory=list)
    card_error: Exception | None = None
    calendar_events: dict[str, Event] = field(default_factory=dict)
    read_error: Exception | None = None
    # card ID -> the list it is in now; per-list read errors; filler open cards.
    card_lists: dict[str, str] = field(default_factory=dict)
    list_errors: dict[str, Exception] = field(default_factory=dict)
    filler_cards: int = 0
    upcoming_error: Exception | None = None

    def issues(self, store: SessionStore, owner: str, list_id: str) -> object:
        # Like the real builder, load the user's grant first.
        get_connection(store, owner, Provider.TRELLO)
        providers = self

        class Issues:
            def create_issue(self, title: str) -> Issue:
                providers.on_card()
                providers.cards.append(title)
                card = f"card-{len(providers.cards)}"
                providers.card_lists[card] = list_id
                return Issue(id=card, title=title)

            def delete_issue(self, issue_id: str) -> None:
                providers.deleted.append(issue_id)

            def list_issues(self, *, limit: int) -> list[Issue]:
                error = providers.list_errors.get(list_id, providers.read_error)
                if error is not None:
                    raise error
                # Filler cards are newer, so they come first.
                filler = [
                    Issue(id=f"filler-{n}", title="Other work")
                    for n in range(providers.filler_cards)
                ]
                return [
                    *filler,
                    *(
                        Issue(id=f"card-{n}", title=title)
                        for n, title in enumerate(providers.cards, 1)
                        if f"card-{n}" not in providers.closed | providers.gone
                        and providers.card_lists.get(f"card-{n}") == list_id
                    ),
                ][:limit]

            def close(self) -> None:
                pass

        assert list_id in (LIST, SECOND)
        return Issues()

    def card_state(
        self, store: SessionStore, owner: str, card_id: str, list_id: str
    ) -> CardState:
        get_connection(store, owner, Provider.TRELLO)
        self.card_lookups.append((card_id, list_id))
        if self.card_error is not None:
            raise self.card_error
        if card_id in self.gone:
            return "gone"
        if card_id in self.closed:
            return "closed"
        return "open" if self.card_lists.get(card_id) == list_id else "moved"

    def calendar(self, store: SessionStore, owner: str) -> object:
        get_connection(store, owner, Provider.CALENDAR)
        providers = self

        class Calendar:
            def create(self, request: CreateEvent) -> Event:
                if providers.event_error is not None:
                    raise providers.event_error
                providers.events.append(request.title)
                created = Event(
                    id=f"event-{len(providers.events)}",
                    title=request.title,
                    start=request.start,
                    end=request.end,
                )
                providers.calendar_events[created.id] = created
                return created

            def list_upcoming(self, start: datetime, end: datetime) -> list[Event]:
                if providers.upcoming_error is not None:
                    raise providers.upcoming_error
                return [
                    event
                    for event in providers.calendar_events.values()
                    if start < datetime.fromisoformat(event.end)
                    and datetime.fromisoformat(event.start) < end
                ]

            def delete(self, event_id: str) -> None:
                providers.deleted.append(event_id)

        return Calendar()

    @contextmanager
    def summary(self, store: SessionStore, owner: str, folder: str) -> Iterator[object]:
        get_connection(store, owner, Provider.DROPBOX)
        providers = self

        class Summaries:
            def save_summary(self, name: str, markdown: str) -> StoredSummary:
                if providers.summary_error is not None:
                    raise providers.summary_error
                providers.summaries.append((folder, name, markdown))
                return StoredSummary(id=f"id:{name}")

        yield Summaries()

    def trello_boards(self, url: str, **kwargs: object) -> httpx.Response:
        headers = kwargs["headers"]
        assert isinstance(headers, dict)
        self.tokens.append(headers["Authorization"])
        body = json.dumps(self.boards) if self.boards_body is None else self.boards_body
        return httpx.Response(
            self.boards_status,
            content=body.encode(),
            request=httpx.Request("GET", url),
        )

    def writes(self) -> int:
        return len(self.cards) + len(self.events) + len(self.summaries)


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> Providers:
    fake = Providers()
    monkeypatch.setenv("KICKOFF_GRANT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("KICKOFF_TRELLO_CLIENT_ID", "trello-key")
    for module in (kickoff_publish, kickoff_quick_schedule, kickoff_progress):
        monkeypatch.setattr(module, "issue_provider", fake.issues)
        monkeypatch.setattr(module, "calendar_service", fake.calendar)
    monkeypatch.setattr(kickoff_progress, "trello_card_state", fake.card_state)
    for module in (kickoff_publish, kickoff_quick_schedule):
        monkeypatch.setattr(module, "summary_store", fake.summary)
    monkeypatch.setattr(httpx, "get", fake.trello_boards)
    return fake


def board(owner: str) -> list[dict[str, object]]:
    return [
        {
            "name": "Team",
            "memberships": [{"idMember": f"{owner}-trello", "memberType": "normal"}],
            "lists": [{"id": LIST, "name": "To do"}],
        },
        {
            "name": "Read only",
            "memberships": [{"idMember": f"{owner}-trello", "memberType": "observer"}],
            "lists": [{"id": OBSERVED, "name": "Done"}],
        },
    ]


class Agent:
    """Calls the API's internal tool routes as the Agent service."""

    def __init__(self, key: rsa.RSAPrivateKey) -> None:
        self.key = key

    def token(self, user: User, operation: str) -> str:
        headers = {"Authorization": service_token(self.key)}
        if operation != "progress":
            headers["X-CSRF-Token"] = user.csrf
        issued = user.client.post(
            f"/api/internal/runs/{user.run}/authorize/{operation}", headers=headers
        )
        assert issued.status_code == 200, issued.text
        token: str = issued.json()["run_token"]
        return token

    def call(
        self,
        user: User,
        operation: str,
        method: str,
        path: str,
        body: object = None,
        run: str | None = None,
    ) -> httpx.Response:
        headers = {
            "Authorization": service_token(self.key),
            "X-Kickoff-Run-Token": self.token(user, operation),
        }
        # The Agent calls the API without the browser cookie.
        client = TestClient(user.client.app, base_url=str(user.client.base_url))
        response: httpx.Response = client.request(
            method,
            f"/api/internal/runs/{run or user.run}{path}",
            headers=headers,
            json=body,
        )
        return response


@pytest.fixture
def agent(
    google: GoogleStub,
    signing_key: rsa.RSAPrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> Agent:
    monkeypatch.setenv("KICKOFF_AGENT_AUDIENCE", "api")
    monkeypatch.setenv("KICKOFF_AGENT_SUBJECT", "agent")
    public = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    certs = SimpleNamespace(
        status=200, data=json.dumps({"test": public.decode()}).encode()
    )
    monkeypatch.setattr(
        kickoff_run_access,
        "GoogleRequest",
        Mock(return_value=Mock(return_value=certs)),
    )
    return Agent(signing_key)


def sign_in(
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    subject: str = "student-a",
    *,
    connected: tuple[Provider, ...] = tuple(Provider),
) -> User:
    client = browser()
    csrf = google.login(client, subject)
    owner = client.get("/api/auth/session").json()["user"]["id"]
    for provider in connected:
        connect(store, owner, provider)
    user = User(client, csrf, owner)
    user.run = client.post("/api/runs", headers=user.write()).json()["run_id"]
    providers.boards = board(owner)
    return user


def draft(**changes: object) -> dict[str, object]:
    plan: dict[str, object] = {
        "assignment_title": "HW4 Kickoff",
        "tasks": [
            {
                "id": "t1",
                "title": "Write the design",
                "owner": "Niriti",
                "due_date": "2026-12-02",
            }
        ],
        "events": [
            {
                "id": "e1",
                "title": "Team sync",
                "start": "2026-12-03T15:00:00Z",
                "end": "2026-12-03T16:00:00Z",
            }
        ],
        "trello_list_id": LIST,
        "summary_folder": "/Kickoff/HW4",
    }
    plan.update(changes)
    return plan
