"""Track 2: "What's left before [date]?" from the user's published plans.

Read-only. The issue-tracker contract stores only a card title, so each task's
owner and due date come from the approved plan revision that created it. Trello
confirms which of those cards are still open in their approved list, and the
user's Calendar supplies each Kickoff event's current time. A provider that is
disconnected or unavailable is reported in ``missing_providers`` and the rest
of the answer is still returned.
"""

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from calendar_contract import CalendarError
from fastapi import APIRouter, Depends, HTTPException, Query
from issue_tracker_contract import MAX_LIST_LIMIT
from issue_tracker_contract import ServiceError as IssueServiceError
from pydantic import BaseModel
from sqlalchemy import text

from app.kickoff_auth import Store, active_session
from app.kickoff_plans import ExecutionItem, PlanDraft, PlanExecution
from app.kickoff_providers import ProviderUnavailable, ReconnectRequired
from app.kickoff_run_access import Operation, run_owner
from app.kickoff_sessions import Session, SessionStore
from app.kickoff_user_providers import calendar_service, issue_provider

router = APIRouter()
ProgressProvider = Literal["trello", "calendar"]
# A plan's events are within a term; look no further than a year ahead.
MAX_DAYS = 366


class RemainingItem(BaseModel):
    id: str
    provider: ProgressProvider
    title: str
    # A task's due date (YYYY-MM-DD) or an event's start time (RFC 3339).
    due_at: str
    owner: str | None
    url: str | None
    plan_id: UUID
    assignment_title: str


class WhatsLeft(BaseModel):
    cutoff_date: date
    question: str
    summary: str
    items: list[RemainingItem]
    missing_providers: list[ProgressProvider]


class _Published(BaseModel):
    plan_id: UUID
    plan: PlanDraft
    items: list[ExecutionItem]


def published(store: SessionStore, owner: str) -> list[_Published]:
    """Every plan this user published, with the items that were created."""
    with store.engine.connect() as db:
        rows = db.execute(
            text("""
            SELECT e.plan_id, e.result, r.body FROM kickoff_plan_executions e
            JOIN kickoff_plans p ON p.plan_id=e.plan_id
            JOIN kickoff_plan_revisions r
              ON r.plan_id=e.plan_id AND r.revision=e.revision
            WHERE p.user_id=:owner
        """),
            {"owner": owner},
        ).all()
    found = []
    for row in rows:
        record = PlanExecution.model_validate_json(row.result)
        found.append(
            _Published(
                plan_id=UUID(row.plan_id),
                plan=PlanDraft.model_validate(json.loads(row.body)["plan"]),
                items=[item for item in record.items if item.status == "created"],
            )
        )
    return found


def open_cards(store: SessionStore, owner: str, list_id: str) -> set[str]:
    provider = issue_provider(store, owner, list_id)
    try:
        return {issue.id for issue in provider.list_issues(limit=MAX_LIST_LIMIT)}
    except IssueServiceError:
        raise ProviderUnavailable from None
    finally:
        provider.close()


def whats_left(
    store: SessionStore,
    owner: str,
    cutoff: date,
    zone: ZoneInfo,
    question: str,
    now: datetime | None = None,
) -> WhatsLeft:
    now = now or datetime.now(UTC)
    # Include the whole cutoff day in the user's time zone.
    end = datetime.combine(cutoff + timedelta(days=1), time(), zone)
    plans = published(store, owner)
    missing: list[ProgressProvider] = []
    items: list[RemainingItem] = []

    cards = [
        (entry, task, item)
        for entry in plans
        for task in entry.plan.tasks
        for item in entry.items
        if item.ref == f"task:{task.id}"
        and item.external_id
        and task.due_date <= cutoff
    ]
    if cards:
        try:
            still_open: set[str] = set()
            for list_id in {entry.plan.trello_list_id for entry, _, _ in cards}:
                if list_id:
                    still_open |= open_cards(store, owner, list_id)
        except ReconnectRequired, ProviderUnavailable:
            missing.append("trello")
        else:
            items += [
                RemainingItem(
                    id=str(item.external_id),
                    provider="trello",
                    title=task.title,
                    due_at=task.due_date.isoformat(),
                    owner=task.owner or None,
                    url=f"https://trello.com/c/{item.external_id}",
                    plan_id=entry.plan_id,
                    assignment_title=entry.plan.assignment_title,
                )
                for entry, task, item in cards
                if item.external_id in still_open
            ]

    events = {
        str(item.external_id): entry
        for entry in plans
        for item in entry.items
        if item.kind == "event" and item.external_id
    }
    if events and end > now:
        try:
            upcoming = calendar_service(store, owner).list_upcoming(now, end)
        except ReconnectRequired, ProviderUnavailable, CalendarError:
            missing.append("calendar")
        else:
            items += [
                RemainingItem(
                    id=event.id,
                    provider="calendar",
                    title=event.title,
                    due_at=event.start,
                    owner=None,
                    url=None,
                    plan_id=events[event.id].plan_id,
                    assignment_title=events[event.id].plan.assignment_title,
                )
                for event in upcoming
                if event.id in events
            ]

    items.sort(key=lambda item: (item.due_at, item.title))
    return WhatsLeft(
        cutoff_date=cutoff,
        question=question,
        summary=summarize(items, missing, cutoff),
        items=items,
        missing_providers=missing,
    )


def summarize(
    items: list[RemainingItem], missing: list[ProgressProvider], cutoff: date
) -> str:
    def count(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"

    tasks = sum(item.provider == "trello" for item in items)
    events = len(items) - tasks
    day = f"{cutoff:%b} {cutoff.day}"
    text_ = (
        f"Nothing left before {day}."
        if not items
        else f"{count(tasks, 'task')} and {count(events, 'event')} left before {day}."
    )
    labels = {"trello": "Trello", "calendar": "Calendar"}
    if missing:
        names = " and ".join(labels[name] for name in missing)
        text_ += (
            f" Reconnect {names} to include {'it' if len(missing) == 1 else 'them'}."
        )
    return text_


def parse_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        raise HTTPException(422, "timezone must be an IANA time zone name.") from None


def check_cutoff(cutoff: date) -> date:
    if cutoff > date.today() + timedelta(days=MAX_DAYS):
        raise HTTPException(422, "cutoff_date must be within a year.")
    return cutoff


Cutoff = Annotated[date, Query(description="Last day to include (YYYY-MM-DD).")]
Question = Annotated[str, Query(max_length=500)]
Zone = Annotated[str, Query(max_length=64)]


@router.get("/api/progress/whats-left", response_model=WhatsLeft)
def browser_whats_left(
    cutoff_date: Cutoff,
    session: Annotated[Session, Depends(active_session)],
    store: Store,
    question: Question = "",
    timezone: Zone = "UTC",
) -> WhatsLeft:
    return whats_left(
        store,
        session.user_id,
        check_cutoff(cutoff_date),
        parse_zone(timezone),
        question,
    )


@router.get("/api/internal/runs/{run_id}/progress/whats-left", response_model=WhatsLeft)
def agent_whats_left(
    run_id: UUID,
    cutoff_date: Cutoff,
    owner: Annotated[str, Depends(run_owner(Operation.PROGRESS))],
    store: Store,
    question: Question = "",
    timezone: Zone = "UTC",
) -> WhatsLeft:
    """The same read for the Agent, scoped by a progress run token."""
    return whats_left(
        store, owner, check_cutoff(cutoff_date), parse_zone(timezone), question
    )
