"""Quick schedule for Kickoff: the M1 composed workflow with the user's own accounts.

``POST /api/workflows/scheduled-issues`` creates one Trello card in a list the
user chose, one event on their primary Google Calendar and one Markdown summary
in their Dropbox folder. It keeps M1's order, compensation and error shape
(``step`` and ``leftovers``). It never uses the shared M1 account.
"""

from contextlib import ExitStack
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import field_validator

from app.kickoff_auth import Store, active_session, check_csrf
from app.kickoff_plans import PLAN_ERRORS, PlanError
from app.kickoff_providers import Provider, ProviderUnavailable, ReconnectRequired
from app.kickoff_publish import check_connections, connection_error
from app.kickoff_sessions import Session
from app.kickoff_user_providers import (
    TRELLO_LIST_ID,
    calendar_service,
    issue_provider,
    resolve_trello_list,
    summary_store,
)
from app.storage_paths import storage_path
from app.workflow import (
    ScheduledIssue,
    ScheduledIssueRequest,
    ScheduledIssueWorkflow,
    WorkflowErrorResponse,
    WorkflowRoute,
)


class QuickScheduleRequest(ScheduledIssueRequest):
    """M1's title, start and end, plus the destinations the user picked."""

    trello_list_id: str
    summary_folder: str

    @field_validator("trello_list_id")
    @classmethod
    def list_id(cls, value: str) -> str:
        if not TRELLO_LIST_ID.fullmatch(value):
            raise ValueError("trello_list_id must be a Trello list ID.")
        return value

    @field_validator("summary_folder")
    @classmethod
    def folder(cls, value: str) -> str:
        try:
            return storage_path(value)
        except Exception:
            raise ValueError("summary_folder must be a Dropbox folder path.") from None


class QuickScheduleRoute(WorkflowRoute):
    request_model = QuickScheduleRequest


router = APIRouter(route_class=QuickScheduleRoute)
RESPONSES: dict[int | str, dict[str, object]] = {
    **{status: {"model": WorkflowErrorResponse} for status in (400, 422, 502)},
    **PLAN_ERRORS,
}


@router.post(
    "/api/workflows/scheduled-issues",
    response_model=ScheduledIssue,
    responses=RESPONSES,
    dependencies=[Depends(check_csrf)],
)
def quick_schedule(
    request: QuickScheduleRequest,
    session: Annotated[Session, Depends(active_session)],
    store: Store,
) -> ScheduledIssue:
    owner = session.user_id
    # Check all three connections and the chosen list before the first write.
    check_connections(store, owner, list(Provider))
    try:
        resolve_trello_list(store, owner, request.trello_list_id)
        issues = issue_provider(store, owner, request.trello_list_id)
    except LookupError:
        raise PlanError(
            409,
            "destination_unavailable",
            "Choose a Trello list you can add cards to.",
            step="issue",
        ) from None
    except (ReconnectRequired, ProviderUnavailable) as error:
        raise connection_error(Provider.TRELLO, error) from None
    with ExitStack() as stack:
        stack.callback(issues.close)
        try:
            calendar = calendar_service(store, owner)
        except (ReconnectRequired, ProviderUnavailable) as error:
            raise connection_error(Provider.CALENDAR, error) from None
        try:
            summaries = stack.enter_context(
                summary_store(store, owner, request.summary_folder)
            )
        except (ReconnectRequired, ProviderUnavailable) as error:
            raise connection_error(Provider.DROPBOX, error) from None
        workflow = ScheduledIssueWorkflow(
            issues=issues, calendar=calendar, summaries=summaries
        )
        return workflow.run(
            ScheduledIssueRequest(
                title=request.title, start=request.start, end=request.end
            )
        )
