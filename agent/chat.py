"""Read-only conversation for the progress scenario."""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.kickoff_progress import ProgressProvider, RemainingItem, WhatsLeft

QUESTION_PREFIX = r"(?:what(?:['’]s| is) left|what remains) (?:before|through|by) "
DATE_QUESTION = re.compile(
    rf"(?:{QUESTION_PREFIX})?([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})\??", re.IGNORECASE
)
PROVIDER_NAMES: dict[ProgressProvider, str] = {
    "calendar": "Calendar",
    "trello": "Trello",
}


class ProgressQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=500)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)


class ProgressAnswer(BaseModel):
    status: Literal["answered"] = "answered"
    message: str
    cutoff_date: date
    items: list[RemainingItem]
    unconfirmed: list[RemainingItem]
    missing_providers: list[ProgressProvider]
    unavailable_providers: list[ProgressProvider]


def cutoff_from_message(message: str) -> date | None:
    match = DATE_QUESTION.fullmatch(" ".join(message.split()))
    if not match:
        return None
    try:
        return date.fromisoformat(match[1])
    except ValueError:
        return None


def answer(result: WhatsLeft) -> ProgressAnswer:
    messages = []
    if result.items:
        messages.append(
            f"Confirmed items due through {result.cutoff_date.isoformat()}: {len(result.items)}."
        )
    else:
        messages.append(
            f"No confirmed items due through {result.cutoff_date.isoformat()}."
        )
    if result.unconfirmed:
        messages.append(f"Trello tasks I couldn't confirm: {len(result.unconfirmed)}.")
    if result.missing_providers:
        names = " and ".join(
            PROVIDER_NAMES[provider] for provider in result.missing_providers
        )
        messages.append(f"Reconnect {names} to include those results.")
    if result.unavailable_providers:
        names = " and ".join(
            PROVIDER_NAMES[provider] for provider in result.unavailable_providers
        )
        messages.append(f"Couldn't read {names} right now. Try again shortly.")
    return ProgressAnswer(
        message=" ".join(messages),
        cutoff_date=result.cutoff_date,
        items=result.items,
        unconfirmed=result.unconfirmed,
        missing_providers=result.missing_providers,
        unavailable_providers=result.unavailable_providers,
    )
