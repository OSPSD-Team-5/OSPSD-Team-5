"""Model boundary and deterministic hosting probe."""

from datetime import datetime
from typing import Protocol

from pydantic import ValidationError

from app.kickoff_agent_contracts import (
    ClarificationNeeded,
    Draft,
    DraftEvent,
    DraftReady,
    DraftTask,
    Turn,
    TurnResult,
)


class Model(Protocol):
    async def draft(self, turn: Turn) -> TurnResult: ...


class ScriptedModel:
    async def draft(self, turn: Turn) -> TurnResult:
        heading, _, details = turn.handout.partition("\n")
        text = details + "\n" + (turn.clarification or "")
        tasks: list[DraftTask] = []
        events: list[DraftEvent] = []
        for line in text.splitlines():
            kind, _, value = line.strip().partition(":")
            if kind.casefold() == "task":
                parts = [part.strip() for part in value.split("|", 2)]
                title, owner, due = (parts + ["", ""])[:3]
                try:
                    tasks.append(
                        DraftTask.model_validate(
                            {
                                "title": title,
                                "owner": owner or None,
                                "due_date": due or None,
                            }
                        )
                    )
                except ValidationError:
                    return ClarificationNeeded(
                        message="Use Task: title, or Task: title | owner | YYYY-MM-DD."
                    )
            if kind.casefold() == "event":
                parts = value.split("|")
                try:
                    title, start, end = parts
                    events.append(
                        DraftEvent.model_validate(
                            {
                                "title": title,
                                "start": datetime.fromisoformat(start.strip()),
                                "end": datetime.fromisoformat(end.strip()),
                            }
                        )
                    )
                except ValueError:
                    return ClarificationNeeded(
                        message="Use Event: title | start | end with timezone offsets."
                    )
        try:
            return DraftReady(
                draft=Draft(assignment_title=heading, tasks=tasks, events=events)
            )
        except ValidationError:
            return ClarificationNeeded(
                message="Provide a title and 1–12 short Task: lines for the scripted probe."
            )
