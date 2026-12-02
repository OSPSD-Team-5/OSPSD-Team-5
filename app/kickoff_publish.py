"""Track 2: publish an approved plan with the user's own provider connections.

Order: Trello cards, then Calendar events, then one Dropbox summary. Before the
first write the API checks the approval, every required connection, the
approved accounts and the approved Trello list, then claims execution once. Only
a run started by the approving session may claim. Before each write it rechecks
the initiating session and that the connection is still the approved account. On the first failure
publishing stops and the record lists what was created or may exist. Nothing is
retried or undone automatically; an uncertain write must be reconciled first.
"""

import time
from typing import Annotated, NoReturn
from uuid import UUID

from calendar_contract import CalendarError, CreateEvent
from fastapi import APIRouter, Depends
from issue_tracker_contract import ServiceError as IssueServiceError
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from app.kickoff_auth import Store
from app.kickoff_grants import get_connection
from app.kickoff_plans import (
    LABELS,
    PLAN_ERRORS,
    STEPS,
    ExecutionFailure,
    ExecutionItem,
    PlanError,
    PlanExecution,
    PlanView,
    card_title,
    load_plan,
    run_session,
)
from app.kickoff_providers import Provider, ProviderUnavailable, ReconnectRequired
from app.kickoff_run_access import Operation, run_owner
from app.kickoff_sessions import SessionStore
from app.kickoff_user_providers import (
    calendar_service,
    issue_provider,
    resolve_trello_list,
    summary_store,
)
from app.summary_storage import SummaryStorageError
from app.workflow import (
    Leftover,
    Step,
    SummaryDocument,
    _calendar_failure,
    _issue_failure,
    _storage_failure,
    escape_markdown,
)

router = APIRouter()


class PublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


def required_providers(view: PlanView) -> list[Provider]:
    needed = [Provider.TRELLO] if view.plan.tasks else []
    if view.plan.events:
        needed.append(Provider.CALENDAR)
    return [*needed, Provider.DROPBOX]


def connection_error(provider: Provider, error: Exception) -> PlanError:
    if isinstance(error, ReconnectRequired):
        return PlanError(
            409,
            "reconnect_required",
            f"Reconnect {LABELS[provider]} to publish.",
            step=STEPS[provider],
        )
    return PlanError(
        503,
        "provider_unavailable",
        f"{LABELS[provider]} is temporarily unavailable. Try again shortly.",
        step=STEPS[provider],
        retryable=True,
    )


def check_connections(
    store: SessionStore, owner: str, providers: list[Provider]
) -> None:
    """Raise the agreed 409 or 503 for the first unusable connection."""
    for provider in providers:
        try:
            get_connection(store, owner, provider)
        except (ReconnectRequired, ProviderUnavailable) as error:
            raise connection_error(provider, error) from None


def account_changed(provider: Provider) -> PlanError:
    return PlanError(
        409,
        "destination_unavailable",
        f"The connected {LABELS[provider]} account changed since approval. "
        "Review the plan and approve it again.",
        step=STEPS[provider],
    )


def approved_account(view: PlanView, provider: Provider) -> str | None:
    return next(
        (item.account_id for item in view.destinations if item.provider == provider),
        None,
    )


def check_account(
    store: SessionStore, owner: str, view: PlanView, provider: Provider
) -> None:
    """Raise unless the provider is still connected to the approved account."""
    try:
        access = get_connection(store, owner, provider)
    except (ReconnectRequired, ProviderUnavailable) as error:
        raise connection_error(provider, error) from None
    if access.account_id != approved_account(view, provider):
        raise account_changed(provider)


def preflight(store: SessionStore, owner: str, view: PlanView) -> None:
    """Check every connection, account and the approved list before the first write."""
    for provider in required_providers(view):
        check_account(store, owner, view, provider)
    list_id = view.plan.trello_list_id
    if view.plan.tasks and list_id:
        try:
            resolve_trello_list(store, owner, list_id)
        except LookupError:
            raise PlanError(
                409,
                "destination_unavailable",
                "The approved Trello list is no longer available. "
                "Choose a list and approve the plan again.",
                step="issue",
            ) from None
        except (ReconnectRequired, ProviderUnavailable) as error:
            raise connection_error(Provider.TRELLO, error) from None


def initial_items(view: PlanView) -> list[ExecutionItem]:
    return [
        *(
            ExecutionItem(
                ref=f"task:{task.id}",
                kind="issue",
                title=card_title(task),
                status="pending",
            )
            for task in view.plan.tasks
        ),
        *(
            ExecutionItem(
                ref=f"event:{event.id}",
                kind="event",
                title=event.title,
                status="pending",
            )
            for event in view.plan.events
        ),
        ExecutionItem(
            ref="summary", kind="summary", title="Plan summary", status="pending"
        ),
    ]


def claim(
    store: SessionStore, owner: str, view: PlanView, run_id: UUID
) -> PlanExecution | None:
    """Start at most one execution per plan, only for its approved current revision.

    The approval must come from the session that started this run.
    """
    record = PlanExecution(
        plan_id=view.plan_id,
        revision=view.revision,
        status="running",
        items=initial_items(view),
    )
    now = int(time.time())
    keys = {"plan": str(view.plan_id), "owner": owner, "revision": view.revision}
    with store.engine.begin() as db:
        claimed = db.scalar(
            text("""
            UPDATE kickoff_plans SET published_revision=:revision, updated_at=:now
            WHERE plan_id=:plan AND user_id=:owner AND current_revision=:revision
              AND published_revision IS NULL AND EXISTS (
                SELECT 1 FROM kickoff_plan_revisions v
                JOIN kickoff_run_access a ON a.session_hash=v.approved_session
                WHERE v.plan_id=:plan AND v.revision=:revision
                  AND v.approved_at IS NOT NULL AND a.run_id=:run)
            RETURNING plan_id
        """),
            {**keys, "now": now, "run": str(run_id)},
        )
        if claimed is None:
            return None
        db.execute(
            text("""
            INSERT INTO kickoff_plan_executions(plan_id,revision,run_id,status,result,
                                                claimed_at,updated_at)
            VALUES (:plan,:revision,:run,'running',:result,:now,:now)
        """),
            {
                **keys,
                "run": str(run_id),
                "result": record.model_dump_json(),
                "now": now,
            },
        )
    return record


class _Stop(Exception):
    def __init__(self, failure: ExecutionFailure) -> None:
        super().__init__(failure.message)
        self.failure = failure


def _code_span(value: str) -> str:
    return " ".join(value.split()).replace("`", "'").replace("|", "\\|")


def render_plan_summary(view: PlanView, items: list[ExecutionItem]) -> str:
    created = {item.ref: item.external_id or "" for item in items}
    lines = [f"# {escape_markdown(view.plan.assignment_title)}", ""]
    if view.plan.tasks:
        lines += [
            "## Tasks",
            "",
            "| Task | Owner | Due | Trello card |",
            "| --- | --- | --- | --- |",
        ]
        lines += [
            f"| {escape_markdown(task.title)} | {escape_markdown(task.owner) or '-'} "
            f"| {task.due_date.isoformat() if task.due_date else '-'} "
            f"| `{_code_span(created[f'task:{task.id}'])}` |"
            for task in view.plan.tasks
        ]
        lines.append("")
    if view.plan.events:
        lines += [
            "## Events",
            "",
            "| Event | Start | End | Calendar event |",
            "| --- | --- | --- | --- |",
        ]
        lines += [
            f"| {escape_markdown(event.title)} | {escape_markdown(event.start)} "
            f"| {escape_markdown(event.end)} | "
            f"`{_code_span(created[f'event:{event.id}'])}` |"
            for event in view.plan.events
        ]
        lines.append("")
    return "\n".join(lines)


class Executor:
    def __init__(
        self,
        store: SessionStore,
        owner: str,
        run_id: UUID,
        view: PlanView,
        record: PlanExecution,
    ) -> None:
        self.store = store
        self.owner = owner
        self.run_id = run_id
        self.view = view
        self.record = record
        self.uncertain_path: str | None = None

    def run(self) -> PlanExecution:
        try:
            self._publish()
            self.record.status = "succeeded"
        except _Stop as stop:
            self.record.status = "failed"
            self.record.failure = stop.failure
            self.record.leftovers = self._leftovers()
        self._save()
        return self.record

    def _item(self, ref: str) -> ExecutionItem:
        return next(item for item in self.record.items if item.ref == ref)

    def _publish(self) -> None:
        plan = self.view.plan
        for task in plan.tasks:
            item = self._item(f"task:{task.id}")
            self._guard("issue", Provider.TRELLO)
            assert plan.trello_list_id is not None
            try:
                provider = issue_provider(self.store, self.owner, plan.trello_list_id)
            except (ReconnectRequired, ProviderUnavailable) as error:
                self._stop_on_connection(Provider.TRELLO, error)
            try:
                issue = provider.create_issue(item.title)
            except IssueServiceError as error:
                failure = _issue_failure(error)
                self._fail(item, "issue", failure.uncertain, failure.message)
            except Exception:
                self._fail(item, "issue", True, "Trello card creation failed.")
            finally:
                provider.close()
            self._created(item, issue.id)

        for event in plan.events:
            item = self._item(f"event:{event.id}")
            self._guard("event", Provider.CALENDAR)
            try:
                calendar = calendar_service(self.store, self.owner)
            except (ReconnectRequired, ProviderUnavailable) as error:
                self._stop_on_connection(Provider.CALENDAR, error)
            try:
                created = calendar.create(
                    CreateEvent(title=event.title, start=event.start, end=event.end)
                )
            except CalendarError as error:
                failure = _calendar_failure(error)
                self._fail(item, "event", failure.uncertain, failure.message)
            except Exception:
                self._fail(item, "event", True, "Calendar event creation failed.")
            self._created(item, created.id)

        item = self._item("summary")
        self._guard("summary", Provider.DROPBOX)
        markdown = render_plan_summary(self.view, self.record.items)
        name = f"kickoff-plan-{self.view.plan_id}.md"
        # Approval requires a chosen folder.
        assert plan.summary_folder is not None
        try:
            with summary_store(self.store, self.owner, plan.summary_folder) as store:
                try:
                    stored = store.save_summary(name, markdown)
                except SummaryStorageError as error:
                    failure = _storage_failure(error)
                    if failure.uncertain:
                        self.uncertain_path = error.path
                    self._fail(item, "summary", failure.uncertain, failure.message)
        except (ReconnectRequired, ProviderUnavailable) as error:
            self._stop_on_connection(Provider.DROPBOX, error)
        except _Stop:
            raise
        except Exception:
            self.uncertain_path = f"{plan.summary_folder}/{name}"
            self._fail(item, "summary", True, "Summary storage failed.")
        self._created(item, stored.id)
        self.record.summary = SummaryDocument(id=stored.id, markdown=markdown)

    def _guard(self, step: Step, provider: Provider) -> None:
        """Stop before the next write if the session ended or the account changed."""
        with self.store.engine.connect() as db:
            live = db.scalar(
                text("""
                SELECT 1 FROM kickoff_run_access r
                JOIN kickoff_sessions s ON s.session_hash=r.session_hash
                WHERE r.run_id=:run AND s.user_id=:owner AND s.expires_at>:now
            """),
                {"run": str(self.run_id), "owner": self.owner, "now": int(time.time())},
            )
        if live is None:
            raise _Stop(
                ExecutionFailure(
                    code="session_ended",
                    message="Your session ended before publishing finished. "
                    "Sign in again to review what was created.",
                    step=step,
                )
            )
        try:
            check_account(self.store, self.owner, self.view, provider)
        except PlanError as error:
            raise _Stop(
                ExecutionFailure(code=error.code, message=error.message, step=step)
            ) from None

    def _stop_on_connection(self, provider: Provider, error: Exception) -> NoReturn:
        mapped = connection_error(provider, error)
        raise _Stop(
            ExecutionFailure(code=mapped.code, message=mapped.message, step=mapped.step)
        )

    def _fail(
        self, item: ExecutionItem, step: Step, uncertain: bool, message: str
    ) -> NoReturn:
        item.status = "uncertain" if uncertain else "failed"
        code = "provider_uncertain" if uncertain else "provider_error"
        raise _Stop(ExecutionFailure(code=code, message=message, step=step))

    def _created(self, item: ExecutionItem, external_id: str) -> None:
        item.status = "created"
        item.external_id = external_id
        self._save()

    def _leftovers(self) -> list[Leftover]:
        leftovers: list[Leftover] = []
        for item in self.record.items:
            if item.status == "created":
                leftovers.append(
                    Leftover(kind=item.kind, id=item.external_id, state="created")
                )
            elif item.status == "uncertain":
                path = self.uncertain_path if item.kind == "summary" else None
                leftovers.append(
                    Leftover(kind=item.kind, id=None, state="uncertain", path=path)
                )
        return leftovers

    def _save(self) -> None:
        with self.store.engine.begin() as db:
            db.execute(
                text("""
                UPDATE kickoff_plan_executions SET status=:status, result=:result,
                       updated_at=:now WHERE plan_id=:plan
            """),
                {
                    "status": self.record.status,
                    "result": self.record.model_dump_json(),
                    "now": int(time.time()),
                    "plan": str(self.view.plan_id),
                },
            )


PublishOwner = Annotated[str, Depends(run_owner(Operation.PUBLISH))]


@router.post(
    "/api/internal/runs/{run_id}/plans/{plan_id}/publish",
    response_model=PlanExecution,
    responses=PLAN_ERRORS,
)
def publish_plan(
    run_id: UUID,
    plan_id: UUID,
    request: PublishRequest,
    owner: PublishOwner,
    store: Store,
) -> PlanExecution:
    """Repeated requests return the recorded execution and never write twice."""
    view = load_plan(store, owner, plan_id, run_session(store, run_id))
    if view.execution is not None:
        return view.execution
    if view.revision != request.revision or not view.approved:
        raise PlanError(
            409,
            "approval_required",
            "Approve the current plan revision before publishing.",
            step="validate",
        )
    preflight(store, owner, view)
    record = claim(store, owner, view, run_id)
    if record is None:
        current = load_plan(store, owner, plan_id, run_session(store, run_id))
        if current.execution is not None:
            return current.execution
        raise PlanError(
            409,
            "approval_required",
            "Approve the current plan revision before publishing.",
            step="validate",
        )
    return Executor(store, owner, run_id, view, record).run()
