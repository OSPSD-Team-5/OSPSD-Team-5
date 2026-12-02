"""Draft and progress contracts shared by the API and Agent."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from calendar_contract.timestamps import validate_timestamp
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
RunStatus = Literal[
    "idle", "working", "awaiting_input", "awaiting_approval", "interrupted", "cancelled"
]


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    turn_id: UUID
    previous_turn_id: UUID | None = None
    handout: str = Field(min_length=1, max_length=24_000)
    members: list[ShortText] = Field(default_factory=list, max_length=12)
    clarification: str | None = Field(default=None, min_length=1, max_length=2_000)


class DraftTask(BaseModel):
    title: ShortText
    owner: ShortText | None = None
    due_date: date | None = None

    @field_validator("due_date", mode="before")
    @classmethod
    def explicit_date(cls, value: object) -> object:
        if value is None or type(value) is date:
            return value
        if isinstance(value, str):
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return parsed
        raise ValueError("Task due dates must use YYYY-MM-DD.")


class DraftEvent(BaseModel):
    title: ShortText
    start: datetime
    end: datetime

    @field_validator("start", "end", mode="before")
    @classmethod
    def explicit_timestamp(cls, value: object) -> object:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            return validate_timestamp(value)
        raise ValueError("Event times must be offset-aware timestamps.")

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if self.start.utcoffset() is None or self.end.utcoffset() is None:
            raise ValueError("Event times need explicit offsets.")
        if self.start.astimezone(UTC) >= self.end.astimezone(UTC):
            raise ValueError("Event end must follow its start.")
        return self


class Draft(BaseModel):
    assignment_title: ShortText
    tasks: list[DraftTask] = Field(min_length=1, max_length=12)
    events: list[DraftEvent] = Field(default_factory=list, max_length=12)


class DraftReady(BaseModel):
    status: Literal["awaiting_approval"] = "awaiting_approval"
    draft: Draft


class ClarificationNeeded(BaseModel):
    status: Literal["awaiting_input"] = "awaiting_input"
    message: ShortText


class TurnInterrupted(BaseModel):
    status: Literal["interrupted"] = "interrupted"


TurnResult = Annotated[
    DraftReady | ClarificationNeeded | TurnInterrupted, Field(discriminator="status")
]


class PlanReference(BaseModel):
    plan_id: UUID
    revision: int = Field(ge=1)


class ReviewReady(BaseModel):
    status: Literal["awaiting_approval"] = "awaiting_approval"
    draft: Draft | None = None
    plan: PlanReference | None = None

    @model_validator(mode="after")
    def one_review_source(self) -> Self:
        if (self.draft is None) == (self.plan is None):
            raise ValueError("A review result requires either a draft or a saved plan.")
        return self


StoredTurnResult = Annotated[
    ReviewReady | ClarificationNeeded | TurnInterrupted, Field(discriminator="status")
]


class RunProgress(BaseModel):
    run_id: UUID
    turn_id: UUID | None = None
    status: RunStatus
    draft: Draft | None = None
    plan_id: UUID | None = None
    revision: int | None = Field(default=None, ge=1)
    message: str | None = None


class Claim(BaseModel):
    claimed: bool
    progress: RunProgress
