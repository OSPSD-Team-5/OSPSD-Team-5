"""Database-backed fixed-window limits shared by the API instances."""

from enum import StrEnum
from time import time

from fastapi import HTTPException
from sqlalchemy import text

from app.kickoff_sessions import SessionStore, digest


class Limit(StrEnum):
    LOGIN = "login"
    USER = "user"


PER_MINUTE = {Limit.LOGIN: 12, Limit.USER: 120}


def check_limit(store: SessionStore, bucket: Limit, actor: str) -> None:
    now = int(time())
    resets = now - now % 60 + 60
    with store.engine.begin() as db:
        db.execute(
            text("DELETE FROM kickoff_rate_limits WHERE resets_at<=:now"), {"now": now}
        )
        hits = db.scalar(
            text("""
            INSERT INTO kickoff_rate_limits(bucket,actor,resets_at,hits) VALUES(:bucket,:actor,:resets,1)
            ON CONFLICT (bucket,actor) DO UPDATE SET hits=kickoff_rate_limits.hits+1
            WHERE kickoff_rate_limits.hits<:limit
            RETURNING hits
        """),
            {
                "bucket": bucket,
                "actor": digest(actor),
                "resets": resets,
                "limit": PER_MINUTE[bucket],
            },
        )
    if hits is None:
        raise HTTPException(
            429,
            "Too many requests. Try again shortly.",
            headers={"Retry-After": str(resets - now)},
        )
