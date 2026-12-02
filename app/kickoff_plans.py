"""Track 2: saved plans, revisions and approvals for Kickoff.

The Agent drafts and revises plans with a run token (operation ``chat``). The
browser reviews, edits and approves the exact revision it shows, using its own
session and CSRF token. A run token alone never approves a plan. Plans belong
to the account, so a saved draft survives logout and a new run can reopen it.
An approval belongs to the approving session: after logout the user approves
again, and only runs started by that session may publish.
"""

import hashlib
import json
import time
from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid4

from calendar_contract import CreateEvent
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from issue_tracker_contract import IssueCreate
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Connection, text

from app.kickoff_auth import Store, active_session, check_csrf
from app.kickoff_grants import get_connection
from app.kickoff_providers import Provider, ProviderUnavailable, ReconnectRequired
from app.kickoff_run_access import Operation, run_owner
from app.kickoff_sessions import Session, SessionStore
from app.kickoff_user_providers import (
    TRELLO_LIST_ID,
    TrelloList,
    resolve_trello_list,
    writable_trello_lists,
)
from app.storage_paths import storage_path
from app.workflow import Leftover, ResourceKind, Step, SummaryDocument

router = APIRouter()
MAX_ITEMS = 50
ItemId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
LABELS = {
    Provider.TRELLO: "Trello",
    Provider.CALENDAR: "Calendar",
    Provider.DROPBOX: "Dropbox",
}
STEPS: dict[Provider, Step] = {
    Provider.TRELLO: "issue",
    Provider.CALENDAR: "event",
    Provider.DROPBOX: "summary",
}


class PlanError(Exception):
    """A publish or approval failure in the M1 workflow error shape."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        step: Step,
        retryable: bool = False,
        leftovers: list[Leftover] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.step = step
        self.retryable = retryable
        self.leftovers = leftovers or []


class PlanErrorDetails(BaseModel):
    code: str
    message: str
    retryable: bool
    step: Step
    leftovers: list[Leftover]


class PlanErrorResponse(BaseModel):
    error: PlanErrorDetails


def plan_error_handler(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, PlanError)
    body = PlanErrorResponse(
        error=PlanErrorDetails(
            code=error.code,
            message=error.message,
            retryable=error.retryable,
            step=error.step,
            leftovers=error.leftovers,
        )
    )
    return JSONResponse(status_code=error.status, content=body.model_dump(mode="json"))


PLAN_ERRORS: dict[int | str, dict[str, object]] = {
    status: {"model": PlanErrorResponse} for status in (409, 503)
}


class PlanTask(BaseModel):
    """One Trello card. Owner and due date are carried in the card title."""

    model_config = ConfigDict(extra="forbid")
    id: ItemId
    title: str = Field(min_length=1, max_length=200)
    owner: str = Field(default="", max_length=80)
    due_date: date | None = None


class PlanEvent(BaseModel):
    """One event on the user's primary Google Calendar."""

    model_config = ConfigDict(extra="forbid")
    id: ItemId
    title: str
    start: str
    end: str

    @model_validator(mode="after")
    def valid_event(self) -> "PlanEvent":
        try:
            CreateEvent(title=self.title, start=self.start, end=self.end)
        except ValidationError:
            raise ValueError(
                "Event title must be 1-256 characters; start and end must be "
                "RFC 3339 times with end after start."
            ) from None
        return self


def card_title(task: PlanTask) -> str:
    parts = [f"Due {task.due_date.month}/{task.due_date.day}"] if task.due_date else []
    if owner := " ".join(task.owner.split()):
        parts.append(owner)
    title = " ".join(task.title.split())
    return f"[{' - '.join(parts)}] {title}" if parts else title


class PlanDraft(BaseModel):
    """The content and chosen destinations, exactly as the approval screen shows them."""

    model_config = ConfigDict(extra="forbid")
    assignment_title: str = Field(min_length=1, max_length=200)
    tasks: list[PlanTask] = Field(default_factory=list, max_length=MAX_ITEMS)
    events: list[PlanEvent] = Field(default_factory=list, max_length=MAX_ITEMS)
    trello_list_id: str | None = None
    # None = not chosen yet; like trello_list_id, approval waits until it is set.
    summary_folder: str | None = None

    @model_validator(mode="after")
    def consistent(self) -> "PlanDraft":
        if not self.assignment_title.strip():
            raise ValueError("assignment_title must contain a non-space character.")
        ids = [task.id for task in self.tasks] + [event.id for event in self.events]
        if len(ids) != len(set(ids)):
            raise ValueError("Task and event IDs must be unique within a plan.")
        if self.trello_list_id is not None and not TRELLO_LIST_ID.fullmatch(
            self.trello_list_id
        ):
            raise ValueError("trello_list_id must be a Trello list ID.")
        if self.summary_folder is not None:
            try:
                self.summary_folder = storage_path(self.summary_folder)
            except Exception:
                raise ValueError(
                    "summary_folder must be a Dropbox folder path."
                ) from None
        for task in self.tasks:
            try:
                IssueCreate(title=card_title(task))
            except ValidationError:
                raise ValueError(f"Task {task.id} has an invalid title.") from None
        return self


class PlanDestination(BaseModel):
    """account_id = the connected provider account the approval is bound to."""

    provider: Provider
    id: str | None
    label: str | None
    account_id: str | None


class ExecutionItem(BaseModel):
    ref: str
    kind: ResourceKind
    title: str
    status: Literal["pending", "created", "failed", "uncertain"]
    external_id: str | None = None


class ExecutionFailure(BaseModel):
    code: str
    message: str
    step: Step


class PlanExecution(BaseModel):
    plan_id: UUID
    revision: int
    status: Literal["running", "succeeded", "failed"]
    items: list[ExecutionItem]
    failure: ExecutionFailure | None = None
    leftovers: list[Leftover] = Field(default_factory=list)
    summary: SummaryDocument | None = None


class PlanView(BaseModel):
    plan_id: UUID
    revision: int
    digest: str
    author: Literal["agent", "user"]
    approved: bool
    plan: PlanDraft
    destinations: list[PlanDestination]
    execution: PlanExecution | None
    updated_at: int


class PlanSummary(BaseModel):
    plan_id: UUID
    assignment_title: str
    revision: int
    approved: bool
    execution_status: Literal["running", "succeeded", "failed"] | None
    updated_at: int


class PlanList(BaseModel):
    plans: list[PlanSummary]


class TrelloLists(BaseModel):
    lists: list[TrelloList]


class NewPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: PlanDraft


class NewRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_revision: int
    plan: PlanDraft


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    digest: str


def connected_account(
    store: SessionStore, owner: str, provider: Provider
) -> str | None:
    try:
        return get_connection(store, owner, provider).account_id
    except ReconnectRequired, ProviderUnavailable:
        return None


def destinations_for(
    store: SessionStore, owner: str, draft: PlanDraft
) -> list[PlanDestination]:
    """Resolve each destination with the user's own grant and keep its label."""
    found: list[PlanDestination] = []
    if draft.tasks or draft.trello_list_id:
        label = None
        account = connected_account(store, owner, Provider.TRELLO)
        if draft.trello_list_id:
            try:
                label = resolve_trello_list(store, owner, draft.trello_list_id).label
            except LookupError:
                raise HTTPException(
                    422, "Choose a Trello list you can add cards to."
                ) from None
            except ReconnectRequired, ProviderUnavailable:
                # Saved unresolved; approval waits until the list can be checked.
                label = None
        found.append(
            PlanDestination(
                provider=Provider.TRELLO,
                id=draft.trello_list_id,
                label=label,
                account_id=account,
            )
        )
    if draft.events:
        found.append(
            PlanDestination(
                provider=Provider.CALENDAR,
                id="primary",
                label="Primary calendar",
                account_id=connected_account(store, owner, Provider.CALENDAR),
            )
        )
    found.append(
        PlanDestination(
            provider=Provider.DROPBOX,
            id=draft.summary_folder,
            label=draft.summary_folder,
            account_id=connected_account(store, owner, Provider.DROPBOX),
        )
    )
    return found


def encode(draft: PlanDraft, destinations: list[PlanDestination]) -> tuple[str, str]:
    body = json.dumps(
        {
            "plan": draft.model_dump(mode="json"),
            "destinations": [item.model_dump(mode="json") for item in destinations],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return body, hashlib.sha256(body.encode()).hexdigest()


def insert_revision(
    db: Connection,
    plan_id: UUID,
    revision: int,
    author: str,
    body: str,
    digest: str,
    now: int,
) -> None:
    db.execute(
        text("""
        INSERT INTO kickoff_plan_revisions(plan_id,revision,author,body,digest,created_at)
        VALUES (:plan,:revision,:author,:body,:digest,:now)
    """),
        {
            "plan": str(plan_id),
            "revision": revision,
            "author": author,
            "body": body,
            "digest": digest,
            "now": now,
        },
    )


def run_session(store: SessionStore, run_id: UUID) -> str:
    """The browser session that started an authorized run."""
    with store.engine.connect() as db:
        session = db.scalar(
            text("SELECT session_hash FROM kickoff_run_access WHERE run_id=:run"),
            {"run": str(run_id)},
        )
    if not isinstance(session, str):
        raise HTTPException(403, "Run authorization denied.")
    return session


def load_plan(store: SessionStore, owner: str, plan_id: UUID, session: str) -> PlanView:
    """Every read is scoped to the verified owner; another user's plan is 404.

    approved = approved by ``session``, the reader's own browser session.
    """
    with store.engine.connect() as db:
        row = db.execute(
            text("""
            SELECT p.current_revision, p.updated_at, r.author, r.body, r.digest,
                   r.approved_at, r.approved_session, e.result
            FROM kickoff_plans p
            JOIN kickoff_plan_revisions r
              ON r.plan_id=p.plan_id AND r.revision=p.current_revision
            LEFT JOIN kickoff_plan_executions e ON e.plan_id=p.plan_id
            WHERE p.plan_id=:plan AND p.user_id=:owner
        """),
            {"plan": str(plan_id), "owner": owner},
        ).first()
    if row is None:
        raise HTTPException(404, "Plan not found.")
    body = json.loads(row.body)
    return PlanView(
        plan_id=plan_id,
        revision=row.current_revision,
        digest=row.digest,
        author=row.author,
        approved=row.approved_at is not None and row.approved_session == session,
        plan=PlanDraft.model_validate(body["plan"]),
        destinations=[PlanDestination.model_validate(d) for d in body["destinations"]],
        execution=(
            PlanExecution.model_validate_json(row.result) if row.result else None
        ),
        updated_at=row.updated_at,
    )


def create_plan(
    store: SessionStore, owner: str, run_id: UUID, turn_id: UUID, draft: PlanDraft
) -> tuple[PlanView, bool]:
    """Create once per run and turn. A retry returns the saved plan and False."""
    keys = {"owner": owner, "run": str(run_id), "turn": str(turn_id)}
    with store.engine.connect() as db:
        existing = db.scalar(
            text("""SELECT plan_id FROM kickoff_plans WHERE user_id=:owner
                AND origin_run_id=:run AND origin_turn_id=:turn"""),
            keys,
        )
    session = run_session(store, run_id)
    if existing is not None:
        return load_plan(store, owner, UUID(existing), session), False
    destinations = destinations_for(store, owner, draft)
    body, digest = encode(draft, destinations)
    plan_id, now = uuid4(), int(time.time())
    with store.engine.begin() as db:
        # A concurrent retry for the same turn inserts nothing and reads the winner.
        created = db.scalar(
            text("""
            INSERT INTO kickoff_plans(plan_id,user_id,origin_run_id,origin_turn_id,
                                      current_revision,created_at,updated_at)
            VALUES (:plan,:owner,:run,:turn,1,:now,:now)
            ON CONFLICT (user_id,origin_run_id,origin_turn_id) DO NOTHING
            RETURNING plan_id
        """),
            {**keys, "plan": str(plan_id), "now": now},
        )
        if created is not None:
            insert_revision(db, plan_id, 1, "agent", body, digest, now)
    if created is None:
        return create_plan(store, owner, run_id, turn_id, draft)
    return load_plan(store, owner, plan_id, session), True


def add_revision(
    store: SessionStore,
    owner: str,
    plan_id: UUID,
    change: NewRevision,
    author: Literal["agent", "user"],
    session: str,
) -> PlanView:
    """Any edit creates a new revision that needs fresh approval."""
    destinations = destinations_for(store, owner, change.plan)
    body, digest = encode(change.plan, destinations)
    now = int(time.time())
    keys = {"plan": str(plan_id), "owner": owner}
    with store.engine.begin() as db:
        # Conditions on the plan row serialize edits with the publish claim.
        revision = db.scalar(
            text("""
            UPDATE kickoff_plans SET current_revision=current_revision+1, updated_at=:now
            WHERE plan_id=:plan AND user_id=:owner AND current_revision=:base
              AND published_revision IS NULL
            RETURNING current_revision
        """),
            {**keys, "base": change.base_revision, "now": now},
        )
        if revision is None:
            current = db.execute(
                text("""SELECT published_revision FROM kickoff_plans
                WHERE plan_id=:plan AND user_id=:owner"""),
                keys,
            ).first()
            if current is None:
                raise HTTPException(404, "Plan not found.")
            if current.published_revision is not None:
                raise HTTPException(409, "This plan was already published.")
            raise HTTPException(
                409, "The plan changed. Reload it and edit the latest revision."
            )
        insert_revision(db, plan_id, revision, author, body, digest, now)
    return load_plan(store, owner, plan_id, session)


def unresolved(view: PlanView) -> PlanDestination | None:
    return next(
        (
            item
            for item in view.destinations
            if not item.id or not item.label or not item.account_id
        ),
        None,
    )


# Browser routes: the signed-in user reviews, edits and approves.

CurrentSession = Annotated[Session, Depends(active_session)]


@router.get("/api/plans", response_model=PlanList)
def list_plans(session: CurrentSession, store: Store) -> PlanList:
    with store.engine.connect() as db:
        rows = db.execute(
            text("""
            SELECT p.plan_id, p.current_revision, p.updated_at, r.body, r.approved_at,
                   r.approved_session, e.status
            FROM kickoff_plans p
            JOIN kickoff_plan_revisions r
              ON r.plan_id=p.plan_id AND r.revision=p.current_revision
            LEFT JOIN kickoff_plan_executions e ON e.plan_id=p.plan_id
            WHERE p.user_id=:owner ORDER BY p.updated_at DESC LIMIT 100
        """),
            {"owner": session.user_id},
        ).all()
    return PlanList(
        plans=[
            PlanSummary(
                plan_id=UUID(row.plan_id),
                assignment_title=json.loads(row.body)["plan"]["assignment_title"],
                revision=row.current_revision,
                approved=row.approved_at is not None
                and row.approved_session == session.session_hash,
                execution_status=row.status,
                updated_at=row.updated_at,
            )
            for row in rows
        ]
    )


@router.get("/api/destinations/trello/lists", response_model=TrelloLists)
def trello_lists(session: CurrentSession, store: Store) -> TrelloLists:
    """Lists on open boards where the signed-in user can add cards."""
    return TrelloLists(lists=writable_trello_lists(store, session.user_id))


@router.get("/api/plans/{plan_id}", response_model=PlanView)
def get_plan(plan_id: UUID, session: CurrentSession, store: Store) -> PlanView:
    return load_plan(store, session.user_id, plan_id, session.session_hash)


@router.post(
    "/api/plans/{plan_id}/revisions",
    status_code=201,
    response_model=PlanView,
    dependencies=[Depends(check_csrf)],
)
def edit_plan(
    plan_id: UUID, change: NewRevision, session: CurrentSession, store: Store
) -> PlanView:
    return add_revision(
        store, session.user_id, plan_id, change, "user", session.session_hash
    )


@router.post(
    "/api/plans/{plan_id}/approval",
    response_model=PlanView,
    responses=PLAN_ERRORS,
    dependencies=[Depends(check_csrf)],
)
def approve_plan(
    plan_id: UUID, approval: Approval, session: CurrentSession, store: Store
) -> PlanView:
    """Approve exactly the revision and content the browser displayed."""
    owner = session.user_id
    view = load_plan(store, owner, plan_id, session.session_hash)
    if view.execution is not None:
        raise HTTPException(409, "This plan was already published.")
    if view.revision != approval.revision or view.digest != approval.digest:
        raise HTTPException(
            409, "The plan changed. Review the latest revision before approving."
        )
    if missing := unresolved(view):
        if missing.id and missing.label:
            raise PlanError(
                409,
                "reconnect_required",
                f"Connect {LABELS[missing.provider]}, then save the plan again "
                "before approving.",
                step=STEPS[missing.provider],
            )
        raise PlanError(
            409,
            "destination_required",
            f"Choose a {LABELS[missing.provider]} destination before approving.",
            step=STEPS[missing.provider],
        )
    with store.engine.begin() as db:
        db.execute(
            text("""
            UPDATE kickoff_plan_revisions SET approved_at=:now, approved_session=:session
            WHERE plan_id=:plan AND revision=:revision AND digest=:digest
              AND EXISTS (
                SELECT 1 FROM kickoff_plans WHERE plan_id=:plan AND user_id=:owner
                  AND current_revision=:revision AND published_revision IS NULL)
        """),
            {
                "now": int(time.time()),
                "session": session.session_hash,
                "plan": str(plan_id),
                "owner": owner,
                "revision": approval.revision,
                "digest": approval.digest,
            },
        )
    approved = load_plan(store, owner, plan_id, session.session_hash)
    if not approved.approved or approved.revision != approval.revision:
        raise HTTPException(
            409, "The plan changed. Review the latest revision before approving."
        )
    return approved


# Agent tool routes: the API derives the owner from the run token.

ChatOwner = Annotated[str, Depends(run_owner(Operation.CHAT))]
ProgressOwner = Annotated[str, Depends(run_owner(Operation.PROGRESS))]


@router.post(
    "/api/internal/runs/{run_id}/turns/{turn_id}/plans",
    status_code=201,
    response_model=PlanView,
    responses={200: {"model": PlanView, "description": "Saved earlier for this turn"}},
)
def agent_create_plan(
    run_id: UUID,
    turn_id: UUID,
    request: NewPlan,
    owner: ChatOwner,
    store: Store,
    response: Response,
) -> PlanView:
    """Safe to retry: the same run and turn always return the same plan."""
    view, created = create_plan(store, owner, run_id, turn_id, request.plan)
    if not created:
        response.status_code = 200
    return view


@router.post(
    "/api/internal/runs/{run_id}/plans/{plan_id}/revisions",
    status_code=201,
    response_model=PlanView,
)
def agent_revise_plan(
    run_id: UUID, plan_id: UUID, change: NewRevision, owner: ChatOwner, store: Store
) -> PlanView:
    return add_revision(
        store, owner, plan_id, change, "agent", run_session(store, run_id)
    )


@router.get("/api/internal/runs/{run_id}/plans/{plan_id}", response_model=PlanView)
def agent_get_plan(
    run_id: UUID, plan_id: UUID, owner: ProgressOwner, store: Store
) -> PlanView:
    return load_plan(store, owner, plan_id, run_session(store, run_id))
