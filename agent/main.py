"""Kickoff Agent HTTP entry point."""

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from agent.api import KickoffAPI, PublishRejected, get_api, settings
from agent.chat import (
    ProgressAnswer,
    ProgressModelUnavailable,
    ProgressQuestion,
    ProgressToolModel,
    answer,
    cutoff_from_message,
    model_cutoff,
)
from agent.gemini_model import GeminiDraftModel
from agent.model import Model, ScriptedModel
from agent.plan_adapter import to_plan
from app.kickoff_agent_contracts import (
    ClarificationNeeded,
    DraftReady,
    ReviewReady,
    RunProgress,
    StoredTurnResult,
    Turn,
    TurnInterrupted,
    TurnResult,
)
from app.kickoff_plans import PLAN_ERRORS, PlanError, PlanExecution, plan_error_handler
from app.kickoff_progress import check_cutoff, parse_zone
from app.kickoff_publish import PublishRequest

REQUEST_SECONDS = 52
MODEL_SECONDS = 32
SAVE_SECONDS = 9
logger = logging.getLogger(__name__)
app = FastAPI(title="Kickoff Agent")
app.add_exception_handler(PlanError, plan_error_handler)


def get_model() -> Model:
    backend = os.getenv("KICKOFF_MODEL_BACKEND")
    if backend == "scripted":
        return ScriptedModel()
    if backend == "gemini":
        name = os.getenv("KICKOFF_MODEL_NAME", "").strip()
        key = os.getenv("KICKOFF_MODEL_API_KEY", "").strip()
        if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name) and key:
            return GeminiDraftModel(name, key)
        raise HTTPException(503, "Configure the Agent model name and API key.")
    raise HTTPException(503, "Configure the Agent model backend.")


API = Annotated[KickoffAPI, Depends(get_api)]
DraftModel = Annotated[Model, Depends(get_model)]


def get_progress_model() -> ProgressToolModel | None:
    model = get_model()
    return model.progress_tool if isinstance(model, GeminiDraftModel) else None


ProgressModel = Annotated[ProgressToolModel | None, Depends(get_progress_model)]


def require_execution() -> None:
    if os.getenv("KICKOFF_AGENT_EXECUTION_PAUSED") == "true":
        raise PlanError(
            503,
            "execution_paused",
            "Drafting and publishing are temporarily paused.",
            step="validate",
        )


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


@app.post("/agent/runs/{run_id}/chat")
async def chat(
    run_id: UUID,
    body: ProgressQuestion,
    request: Request,
    api: API,
    model: ProgressModel,
) -> ProgressAnswer | ClarificationNeeded:
    zone = parse_zone(body.timezone)
    if model is None:
        cutoff = cutoff_from_message(body.message)
    else:
        await api.progress(request, run_id)
        try:
            async with asyncio.timeout(MODEL_SECONDS):
                cutoff = await model_cutoff(body.message, model)
        except TimeoutError, ProgressModelUnavailable:
            raise HTTPException(
                503, "The progress model is unavailable. Try again shortly."
            ) from None
    if cutoff is None:
        if model is None:
            await api.progress(request, run_id)
        return ClarificationNeeded(
            message="Which date should I check through? Use YYYY-MM-DD."
        )
    result = await api.whats_left(request, run_id, check_cutoff(cutoff, zone), zone.key)
    return answer(result)


@app.post("/agent/runs/{run_id}/turns", dependencies=[Depends(require_execution)])
async def turn(
    run_id: UUID,
    body: Turn,
    request: Request,
    api: API,
    model: DraftModel,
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
    review: StoredTurnResult
    if not isinstance(result, DraftReady):
        review = result
    else:
        try:
            async with asyncio.timeout_at(deadline - SAVE_SECONDS):
                current = await api.progress(request, run_id)
                if current.status != "working" or current.turn_id != body.turn_id:
                    return current
                reference = await api.create_plan(
                    run_id, body.turn_id, to_plan(result.draft), grant
                )
                review = ReviewReady(plan=reference)
        except TimeoutError:
            review = TurnInterrupted()
        except HTTPException as error:
            if error.status_code not in (422, 503):
                raise
            review = TurnInterrupted()
    return await api.finish(run_id, body.turn_id, review, grant)


@app.post("/agent/runs/{run_id}/cancel")
async def cancel(run_id: UUID, request: Request, api: API) -> RunProgress:
    return await api.cancel(request, run_id)


@app.post(
    "/agent/runs/{run_id}/plans/{plan_id}/publish",
    response_model=PlanExecution,
    responses=PLAN_ERRORS,
    dependencies=[Depends(require_execution)],
)
async def publish(
    run_id: UUID, plan_id: UUID, body: PublishRequest, request: Request, api: API
) -> PlanExecution | JSONResponse:
    try:
        return await api.publish(request, run_id, plan_id, body)
    except PublishRejected as error:
        return JSONResponse(
            status_code=error.status, content=error.body.model_dump(mode="json")
        )
