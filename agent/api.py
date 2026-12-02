"""Use the API's browser and scoped tool authorization over HTTPS."""

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date
from typing import Literal
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, ValidationError

from agent.plan_adapter import CreatePlan
from app.kickoff_agent_contracts import (
    Claim,
    PlanReference,
    RunProgress,
    StoredTurnResult,
    Turn,
)
from app.kickoff_plans import PlanErrorResponse, PlanExecution
from app.kickoff_progress import WhatsLeft
from app.kickoff_publish import PublishRequest

CREDENTIAL_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
MESSAGE = {
    401: "Sign in required.",
    403: "Run authorization denied.",
    404: "Run unavailable.",
    409: "The run changed. Refresh progress before starting another turn.",
    422: "The Kickoff API rejected the request.",
    429: "Too many requests. Try again later.",
}


@dataclass(frozen=True)
class Settings:
    base_url: str
    audience: str


def settings() -> Settings:
    base = os.getenv("KICKOFF_API_BASE_URL", "").rstrip("/")
    audience = os.getenv("KICKOFF_API_AUDIENCE", "").strip()
    try:
        parsed = urlsplit(base)
        allowed = parsed.port != 0 and (
            parsed.scheme == "https"
            or (
                parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        )
    except ValueError:
        raise HTTPException(503, "Agent API configuration is unavailable.") from None
    if (
        not allowed
        or not parsed.hostname
        or parsed.username is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
        or not audience
    ):
        raise HTTPException(503, "Agent API configuration is unavailable.")
    return Settings(base, audience)


class RunToken(BaseModel):
    run_token: str


class APITransportError(HTTPException):
    def __init__(self) -> None:
        super().__init__(503, "The Kickoff API is unavailable.")


class PublishRejected(Exception):
    def __init__(self, status: int, body: PlanErrorResponse) -> None:
        self.status = status
        self.body = body


class KickoffAPI:
    def __init__(self, client: httpx.AsyncClient, identity: str) -> None:
        self.client = client
        self.service = {"Authorization": f"Bearer {identity}"}

    @staticmethod
    def _path(run_id: UUID) -> str:
        return f"/api/internal/runs/{run_id}/agent-progress"

    def _browser(self, request: Request, *, write: bool) -> dict[str, str]:
        cookie = request.cookies.get("__session")
        if not cookie:
            raise HTTPException(401, "Sign in required.")
        headers = {**self.service, "Cookie": f"__session={cookie}"}
        if write:
            values = request.headers.getlist("x-csrf-token")
            if len(values) != 1 or not values[0]:
                raise HTTPException(403, "A valid CSRF token is required.")
            headers["X-CSRF-Token"] = values[0]
        return headers

    async def _send(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        payload: str | None = None,
        *,
        timeout: httpx.Timeout | None = None,
    ) -> httpx.Response:
        if payload is not None:
            headers = {**headers, "Content-Type": "application/json"}
        try:
            return await self.client.request(
                method,
                path,
                headers=headers,
                content=payload,
                timeout=self.client.timeout if timeout is None else timeout,
            )
        except httpx.HTTPError:
            raise APITransportError from None

    @staticmethod
    def _decode[T: BaseModel](result: httpx.Response, schema: type[T]) -> T:
        if result.status_code in MESSAGE:
            wait = result.headers.get("Retry-After", "")
            retry = (
                {"Retry-After": wait}
                if result.status_code == 429 and wait.isascii() and wait.isdigit()
                else None
            )
            raise HTTPException(
                result.status_code, MESSAGE[result.status_code], headers=retry
            )
        try:
            result.raise_for_status()
            return schema.model_validate_json(result.content)
        except httpx.HTTPError, ValidationError:
            raise HTTPException(503, "The Kickoff API is unavailable.") from None

    async def _call[T: BaseModel](
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        schema: type[T],
        payload: str | None = None,
    ) -> T:
        result = await self._send(method, path, headers, payload)
        return self._decode(result, schema)

    async def _authorize(
        self,
        request: Request,
        run_id: UUID,
        operation: Literal["chat", "cancel", "progress", "publish"],
    ) -> dict[str, str]:
        token = await self._call(
            "POST",
            f"/api/internal/runs/{run_id}/authorize/{operation}",
            self._browser(request, write=operation != "progress"),
            RunToken,
        )
        return {**self.service, "X-Kickoff-Run-Token": token.run_token}

    async def progress(self, request: Request, run_id: UUID) -> RunProgress:
        return await self._call(
            "GET", self._path(run_id), self._browser(request, write=False), RunProgress
        )

    async def whats_left(
        self, request: Request, run_id: UUID, cutoff: date, timezone: str
    ) -> WhatsLeft:
        grant = await self._authorize(request, run_id, "progress")
        query = urlencode({"cutoff_date": cutoff.isoformat(), "timezone": timezone})
        return await self._call(
            "GET",
            f"/api/internal/runs/{run_id}/progress/whats-left?{query}",
            grant,
            WhatsLeft,
        )

    async def claim(
        self, request: Request, run_id: UUID, turn: Turn
    ) -> tuple[Claim, dict[str, str]]:
        headers = await self._authorize(request, run_id, "chat")
        claim = await self._call(
            "POST",
            self._path(run_id) + "/claim",
            headers,
            Claim,
            turn.model_dump_json(),
        )
        return claim, headers

    async def create_plan(
        self,
        run_id: UUID,
        turn_id: UUID,
        plan: CreatePlan,
        grant: dict[str, str],
    ) -> PlanReference:
        path = f"/api/internal/runs/{run_id}/turns/{turn_id}/plans"
        payload = plan.model_dump_json(exclude_none=True)
        try:
            response = await self._send("POST", path, grant, payload)
        except APITransportError:
            # The API uses the run and turn as the draft's idempotency key.
            response = await self._send("POST", path, grant, payload)
        return self._decode(response, PlanReference)

    async def publish(
        self,
        request: Request,
        run_id: UUID,
        plan_id: UUID,
        body: PublishRequest,
    ) -> PlanExecution:
        grant = await self._authorize(request, run_id, "publish")
        response = await self._send(
            "POST",
            f"/api/internal/runs/{run_id}/plans/{plan_id}/publish",
            grant,
            body.model_dump_json(),
            timeout=httpx.Timeout(50, connect=5),
        )
        if response.status_code in (409, 503):
            try:
                problem = PlanErrorResponse.model_validate_json(response.content)
            except ValidationError:
                pass
            else:
                raise PublishRejected(response.status_code, problem)
        return self._decode(response, PlanExecution)

    async def finish(
        self,
        run_id: UUID,
        turn_id: UUID,
        result: StoredTurnResult,
        headers: dict[str, str],
    ) -> RunProgress:
        return await self._call(
            "PUT",
            f"{self._path(run_id)}/turns/{turn_id}",
            headers,
            RunProgress,
            result.model_dump_json(exclude_none=True),
        )

    async def cancel(self, request: Request, run_id: UUID) -> RunProgress:
        headers = await self._authorize(request, run_id, "cancel")
        return await self._call(
            "POST", self._path(run_id) + "/cancel", headers, RunProgress
        )


async def get_api(request: Request) -> AsyncIterator[KickoffAPI]:
    if not request.cookies.get("__session"):
        raise HTTPException(401, "Sign in required.")
    config = settings()
    async with httpx.AsyncClient(
        base_url=config.base_url, timeout=8.0, trust_env=False
    ) as client:
        try:
            response = await client.get(
                CREDENTIAL_URL,
                params={"audience": config.audience, "format": "full"},
                headers={"Metadata-Flavor": "Google"},
            )
            response.raise_for_status()
            identity = response.text.strip()
            if not identity:
                raise ValueError
        except httpx.HTTPError, ValueError:
            raise HTTPException(503, "Agent service identity is unavailable.") from None
        client.cookies.clear()
        yield KickoffAPI(client, identity)
