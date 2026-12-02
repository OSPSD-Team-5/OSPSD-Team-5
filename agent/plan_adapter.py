"""Translate Agent-generated content into a Track 2 plan draft."""

from pydantic import BaseModel

from app.kickoff_agent_contracts import (
    Draft,
    DraftEvent,
    DraftTask,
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
