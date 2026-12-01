"""Kickoff Agent HTTP entry point."""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from agent.api import KickoffAPI, get_api, settings
from agent.model import Model, ScriptedModel
from app.kickoff_agent_contracts import RunProgress, Turn, TurnInterrupted, TurnResult

REQUEST_SECONDS = 52
MODEL_SECONDS = 32
SAVE_SECONDS = 9
logger = logging.getLogger(__name__)
app = FastAPI(title="Kickoff Agent")


def get_model() -> Model:
    if os.getenv("KICKOFF_MODEL_BACKEND") != "scripted":
        raise HTTPException(503, "Configure the Agent model backend.")
    return ScriptedModel()


API = Annotated[KickoffAPI, Depends(get_api)]
DraftModel = Annotated[Model, Depends(get_model)]


@app.middleware("http")
async def bound_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    try:
        deadline = asyncio.get_running_loop().time() + REQUEST_SECONDS
        request.state.deadline = deadline
        async with asyncio.timeout_at(deadline):
            response = await call_next(request)
    except TimeoutError:
        response = JSONResponse(
            {
                "detail": "The Agent reached its request limit. Check progress before retrying."
            },
            504,
        )
    except Exception:
        logger.error("Agent request failed.")
        response = JSONResponse(
            {"detail": "The Agent could not complete the request."}, 500
        )
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(
    request: Request, error: RequestValidationError
) -> JSONResponse:
    return JSONResponse({"detail": "Invalid Agent request."}, 422)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", status_code=204)
async def ready() -> Response:
    settings()
    get_model()
    return Response(status_code=204)


@app.get("/agent/runs/{run_id}")
async def progress(run_id: UUID, request: Request, api: API) -> RunProgress:
    return await api.progress(request, run_id)


@app.post("/agent/runs/{run_id}/turns")
async def turn(
    run_id: UUID, body: Turn, request: Request, api: API, model: DraftModel
) -> RunProgress:
    claim, grant = await api.claim(request, run_id, body)
    if not claim.claimed:
        return claim.progress
    result: TurnResult
    deadline: float = request.state.deadline
    model_seconds = min(
        MODEL_SECONDS, deadline - asyncio.get_running_loop().time() - SAVE_SECONDS
    )
    result = TurnInterrupted()
    if model_seconds > 0:
        try:
            async with asyncio.timeout(model_seconds):
                result = await model.draft(body)
        except TimeoutError:
            pass
    return await api.finish(run_id, body.turn_id, result, grant)


@app.post("/agent/runs/{run_id}/cancel")
async def cancel(run_id: UUID, request: Request, api: API) -> RunProgress:
    return await api.cancel(request, run_id)
