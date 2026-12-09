"""Build Track 2's providers from one verified user's own connections.

Every builder takes the API-verified owner and calls get_connection immediately
before use, so a disconnect or expiry is seen before the next provider call.
Nothing here falls back to the shared M1 account or its environment settings.
"""

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal

import httpx
from google.oauth2.credentials import Credentials
from pydantic import BaseModel
from team5_calendar import UpcomingCalendarService, create_calendar_service
from team_4_issue_tracker_trello import TrelloIssueProvider

from app.kickoff_grants import ProviderAccess, get_connection, report_revoked
from app.kickoff_providers import Provider, ProviderUnavailable, ReconnectRequired
from app.kickoff_sessions import SessionStore
from app.storage_package import storage_for_client, summary_store_with
from app.storage_paths import storage_path
from app.summary_storage import SummaryStore

TRELLO_LIST_ID = re.compile(r"[0-9a-f]{24}")
# Trello card IDs use the same format.
TRELLO_CARD_ID = TRELLO_LIST_ID
TRELLO_BOARDS = (
    "https://api.trello.com/1/members/me/boards"
    "?filter=open&fields=name,memberships&lists=open&list_fields=name"
)
# Trello board members who are observers can read but cannot add cards.
WRITABLE_MEMBERS = {"admin", "normal"}
MAX_LISTS = 200


class TrelloList(BaseModel):
    id: str
    label: str


def trello_key() -> str:
    key = os.getenv("KICKOFF_TRELLO_CLIENT_ID", "")
    if not key or any(char.isspace() for char in key):
        raise ProviderUnavailable
    return key


def trello_authorization(access: ProviderAccess) -> str:
    return f'OAuth oauth_consumer_key="{trello_key()}", oauth_token="{access.access}"'


def writable_trello_lists(store: SessionStore, owner: str) -> list[TrelloList]:
    """Open lists on open boards where this user may add cards."""
    access = get_connection(store, owner, Provider.TRELLO)
    try:
        response = httpx.get(
            TRELLO_BOARDS,
            headers={
                "Accept": "application/json",
                "Authorization": trello_authorization(access),
            },
            timeout=10,
            follow_redirects=False,
        )
    except httpx.HTTPError:
        raise ProviderUnavailable from None
    if response.status_code == 401:
        if revoked_token(response):
            report_revoked(store, owner, Provider.TRELLO, access)
            raise ReconnectRequired
        # Other 401s (e.g. an app key problem) keep the user's credential.
        raise ProviderUnavailable
    if response.status_code != 200:
        raise ProviderUnavailable
    try:
        boards = response.json()
    except ValueError:
        raise ProviderUnavailable from None
    if not isinstance(boards, list):
        raise ProviderUnavailable
    found: list[TrelloList] = []
    for board in boards:
        if not isinstance(board, dict) or not _may_write(board, access.account_id):
            continue
        name = board.get("name")
        for item in board.get("lists") or []:
            if (
                isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and TRELLO_LIST_ID.fullmatch(item["id"])
                and isinstance(item.get("name"), str)
                and isinstance(name, str)
            ):
                found.append(
                    TrelloList(id=item["id"], label=f"{name} / {item['name']}")
                )
    return found[:MAX_LISTS]


CardState = Literal["open", "moved", "closed", "gone"]


def trello_card_state(
    store: SessionStore, owner: str, card_id: str, list_id: str
) -> CardState:
    """Whether a card is open in list_id, open elsewhere, archived, or deleted.

    The issue-tracker contract has no card status, so this reads Trello directly.
    """
    if not TRELLO_CARD_ID.fullmatch(card_id):
        raise ProviderUnavailable
    access = get_connection(store, owner, Provider.TRELLO)
    try:
        response = httpx.get(
            f"https://api.trello.com/1/cards/{card_id}?fields=closed,idList",
            headers={
                "Accept": "application/json",
                "Authorization": trello_authorization(access),
            },
            timeout=10,
            follow_redirects=False,
        )
    except httpx.HTTPError:
        raise ProviderUnavailable from None
    if response.status_code == 404:
        return "gone"
    if response.status_code == 401:
        if revoked_token(response):
            report_revoked(store, owner, Provider.TRELLO, access)
            raise ReconnectRequired
        raise ProviderUnavailable
    if response.status_code != 200:
        raise ProviderUnavailable
    try:
        card = response.json()
        closed, current = card.get("closed"), card.get("idList")
    except ValueError, AttributeError:
        raise ProviderUnavailable from None
    if not isinstance(closed, bool) or not isinstance(current, str):
        raise ProviderUnavailable
    if closed:
        return "closed"
    return "open" if current == list_id else "moved"


def revoked_token(response: httpx.Response) -> bool:
    """Trello's plain-text body for a revoked or expired user token."""
    return response.text.strip().lower() == "invalid token"


def _may_write(board: dict[str, object], member: str) -> bool:
    memberships = board.get("memberships")
    if not isinstance(memberships, list):
        return False
    return any(
        isinstance(entry, dict)
        and entry.get("idMember") == member
        and entry.get("memberType") in WRITABLE_MEMBERS
        for entry in memberships
    )


def resolve_trello_list(store: SessionStore, owner: str, list_id: str) -> TrelloList:
    """Raise LookupError when the list is not one this user can write to."""
    for item in writable_trello_lists(store, owner):
        if item.id == list_id:
            return item
    raise LookupError(list_id)


def issue_provider(
    store: SessionStore, owner: str, list_id: str
) -> TrelloIssueProvider:
    if not TRELLO_LIST_ID.fullmatch(list_id):
        raise ValueError("Invalid Trello list ID.")
    access = get_connection(store, owner, Provider.TRELLO)
    # All three arguments are non-empty, so the package never reads TRELLO_* settings.
    return TrelloIssueProvider(
        api_key=trello_key(), token=access.access, list_id=list_id
    )


def calendar_service(store: SessionStore, owner: str) -> UpcomingCalendarService:
    access = get_connection(store, owner, Provider.CALENDAR)
    credentials = Credentials(
        token=access.access,
        scopes=access.scopes.split(),
        # google-auth compares naive UTC expiry values.
        expiry=datetime.fromtimestamp(access.expires, UTC).replace(tzinfo=None),
    )
    return create_calendar_service(credentials=credentials)


@contextmanager
def summary_store(
    store: SessionStore, owner: str, folder: str
) -> Iterator[SummaryStore]:
    """Write summaries below the approved folder in the user's own Dropbox."""
    root = storage_path(folder)
    implementation = os.getenv("STORAGE_IMPLEMENTATION", "team3_dropbox")
    # Team 3 calls load_dotenv on import; require the explicit opt-out first.
    if (
        implementation not in {"team3_dropbox", "team1_dropbox"}
        or os.getenv("PYTHON_DOTENV_DISABLED") != "1"
    ):
        raise ProviderUnavailable
    access = get_connection(store, owner, Provider.DROPBOX)
    import dropbox  # type: ignore[import-untyped]

    sdk = dropbox.Dropbox(
        oauth2_access_token=access.access,
        timeout=30,
        max_retries_on_error=0,
        max_retries_on_rate_limit=0,
    )
    try:
        yield summary_store_with(
            storage_for_client(sdk, implementation), implementation, root
        )
    finally:
        sdk.close()
