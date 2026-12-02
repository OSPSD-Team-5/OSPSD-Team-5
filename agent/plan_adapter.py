"""Translate Agent-generated content into a Track 2 plan draft."""

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel

from app.kickoff_agent_contracts import (
    Draft,
    DraftEvent,
    DraftTask,
    PlanReference,
)


class PlanTask(DraftTask):
    id: str
    owner: str = ""


class PlanEvent(DraftEvent):
    id: str


class PlanDraft(BaseModel):
    assignment_title: str
    tasks: list[PlanTask]
    events: list[PlanEvent]


class CreatePlan(BaseModel):
    plan: PlanDraft


class PlanWriter(Protocol):
    """Create once for a run and turn, returning the same reference on retry."""

    async def create(
        self, run_id: UUID, turn_id: UUID, request: CreatePlan, *, grant: dict[str, str]
    ) -> PlanReference: ...


def to_plan(draft: Draft) -> CreatePlan:
    return CreatePlan(
        plan=PlanDraft(
            assignment_title=draft.assignment_title,
            tasks=[
                PlanTask(
                    id=f"t{index}",
                    title=task.title,
                    owner=task.owner or "",
                    due_date=task.due_date,
                )
                for index, task in enumerate(draft.tasks, 1)
            ],
            events=[
                PlanEvent(
                    id=f"e{index}", title=event.title, start=event.start, end=event.end
                )
                for index, event in enumerate(draft.events, 1)
            ],
        )
    )


def get_plan_writer() -> PlanWriter | None:
    # The live writer depends on Track 2's final creation contract.
    return None
