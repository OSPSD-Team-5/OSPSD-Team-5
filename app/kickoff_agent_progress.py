"""Durable run state for the Agent's authenticated draft flow."""

import json
import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Connection, RowMapping, text

from app.kickoff_agent_contracts import Claim, RunProgress, StoredTurnResult, Turn
from app.kickoff_auth import Browser, Store, active_session
from app.kickoff_run_access import Operation, agent_identity, run_owner
from app.kickoff_sessions import Session, digest

router = APIRouter(
    prefix="/api/internal/runs/{run_id}/agent-progress", include_in_schema=False
)
LEASE_SECONDS = 55
ChatOwner = Annotated[str, Depends(run_owner(Operation.CHAT))]
CancelOwner = Annotated[str, Depends(run_owner(Operation.CANCEL))]


def _progress(run_id: UUID, row: RowMapping | None, now: int) -> RunProgress:
    if row is None or row["status"] is None:
        return RunProgress(run_id=run_id, status="idle")
    status = row["status"]
    if status == "working" and row["lease_until"] <= now:
        status = "interrupted"
    result = json.loads(row["result_json"]) if row["result_json"] else {}
    plan = result.get("plan") if status == "awaiting_approval" else None
    return RunProgress.model_validate(
        {
            "run_id": run_id,
            "turn_id": row["turn_id"],
            "status": status,
            "draft": result.get("draft") if status == "awaiting_approval" else None,
            "plan_id": plan["plan_id"] if plan else None,
            "revision": plan["revision"] if plan else None,
            "message": result.get("message") if status == "awaiting_input" else None,
        }
    )


def _read(db: Connection, run_id: UUID, owner: str) -> RowMapping | None:
    return (
        db.execute(
            text("""
        SELECT turn_id, status, lease_until, result_json FROM kickoff_agent_progress
        WHERE run_id=:run_id AND owner_id=:owner
    """),
            {"run_id": str(run_id), "owner": owner},
        )
        .mappings()
        .first()
    )


@router.get("", dependencies=[Depends(agent_identity)])
def progress(
    run_id: UUID,
    cookie: Browser,
    session: Annotated[Session, Depends(active_session)],
    store: Store,
) -> RunProgress:
    now = int(time.time())
    with store.engine.connect() as db:
        row = (
            db.execute(
                text("""
            SELECT p.turn_id, p.status, p.lease_until, p.result_json
            FROM kickoff_run_access r
            JOIN kickoff_sessions s ON s.session_hash=r.session_hash
            LEFT JOIN kickoff_agent_progress p ON p.run_id=r.run_id AND p.owner_id=s.user_id
            WHERE r.run_id=:run AND s.session_hash=:session
                AND s.user_id=:owner AND s.expires_at>:now
        """),
                {
                    "run": str(run_id),
                    "session": digest(cookie),
                    "owner": session.user_id,
                    "now": now,
                },
            )
            .mappings()
            .first()
        )
    if row is None:
        raise HTTPException(404, "Run unavailable.")
    return _progress(run_id, row, now)


@router.post("/claim")
def claim(run_id: UUID, turn: Turn, owner: ChatOwner, store: Store) -> Claim:
    now = int(time.time())
    with store.engine.begin() as db:
        # Seed first, then claim only the expected predecessor.
        db.execute(
            text("""
            INSERT INTO kickoff_agent_progress(run_id, owner_id, status)
            SELECT :run_id, :owner, 'interrupted' WHERE :previous = ''
            ON CONFLICT(run_id) DO NOTHING
        """),
            {
                "run_id": str(run_id),
                "owner": owner,
                "previous": str(turn.previous_turn_id or ""),
            },
        )
        started = db.execute(
            text("""
            UPDATE kickoff_agent_progress
            SET turn_id=:new_turn, status='working', lease_until=:lease,
                result_json=NULL
            WHERE run_id=:run_id AND owner_id=:owner AND status <> 'cancelled'
                AND COALESCE(turn_id, '')=:previous
                AND COALESCE(turn_id, '')<>:new_turn
                AND (status <> 'working' OR lease_until<=:now)
        """),
            {
                "run_id": str(run_id),
                "owner": owner,
                "new_turn": str(turn.turn_id),
                "previous": str(turn.previous_turn_id or ""),
                "lease": now + LEASE_SECONDS,
                "now": now,
            },
        ).rowcount
        current = _progress(run_id, _read(db, run_id, owner), now)
    if not started and current.turn_id != turn.turn_id:
        raise HTTPException(
            409, "The run changed. Refresh progress before starting another turn."
        )
    return Claim(claimed=bool(started), progress=current)


@router.put("/turns/{turn_id}")
def finish(
    run_id: UUID,
    turn_id: UUID,
    result: StoredTurnResult,
    owner: ChatOwner,
    store: Store,
) -> RunProgress:
    now = int(time.time())
    with store.engine.begin() as db:
        db.execute(
            text("""
            UPDATE kickoff_agent_progress
            SET status=:status, lease_until=NULL, result_json=:result
            WHERE run_id=:run_id AND owner_id=:owner AND turn_id=:turn
                AND status='working' AND lease_until>:now
        """),
            {
                "run_id": str(run_id),
                "owner": owner,
                "turn": str(turn_id),
                "status": result.status,
                "result": result.model_dump_json(exclude_none=True),
                "now": now,
            },
        )
        return _progress(run_id, _read(db, run_id, owner), now)


@router.post("/cancel")
def cancel(run_id: UUID, owner: CancelOwner, store: Store) -> RunProgress:
    with store.engine.begin() as db:
        db.execute(
            text("""
            INSERT INTO kickoff_agent_progress(run_id, owner_id, status)
            VALUES (:run_id, :owner, 'cancelled')
            ON CONFLICT(run_id) DO UPDATE SET status='cancelled', lease_until=NULL
            WHERE kickoff_agent_progress.owner_id=excluded.owner_id
        """),
            {"run_id": str(run_id), "owner": owner},
        )
        return _progress(run_id, _read(db, run_id, owner), int(time.time()))
