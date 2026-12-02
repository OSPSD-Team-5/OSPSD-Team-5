"""Offline browser, Agent, and API checks through the real run authorization."""

import asyncio
import json
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text

from agent import main
from agent.api import KickoffAPI, get_api
from agent.gemini_model import GeminiDraftModel
from agent.model import ScriptedModel
from agent.plan_adapter import CreatePlan, get_plan_writer
from app import kickoff_limits, kickoff_run_access
from app.kickoff_agent_contracts import PlanReference, Turn, TurnResult
from app.kickoff_sessions import SessionStore
from app.main import app
from tests.kickoff_fixtures import ORIGIN, GoogleStub, browser
from tests.test_kickoff_run_access import service_token

HANDOUT = "Kickoff fixture\nTask: Read the rubric\nEvent: Review | 2030-01-04T15:00:00Z | 2030-01-04T15:30:00Z"


@pytest.fixture
def agent_client(
    google: GoogleStub, signing_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    monkeypatch.setenv("KICKOFF_AGENT_AUDIENCE", "api")
    monkeypatch.setenv("KICKOFF_AGENT_SUBJECT", "agent")
    monkeypatch.setenv("KICKOFF_API_BASE_URL", "https://api.test")
    monkeypatch.setenv("KICKOFF_API_AUDIENCE", "api")
    monkeypatch.setenv("KICKOFF_MODEL_BACKEND", "scripted")
    public = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    certs = SimpleNamespace(
        status=200, data=json.dumps({"test": public.decode()}).encode()
    )
    monkeypatch.setattr(
        kickoff_run_access, "GoogleRequest", Mock(return_value=Mock(return_value=certs))
    )

    async def api() -> AsyncIterator[KickoffAPI]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
            yield KickoffAPI(client, service_token(signing_key).removeprefix("Bearer "))

    monkeypatch.setitem(main.app.dependency_overrides, get_api, api)
    return TestClient(main.app, base_url=ORIGIN)


def start(
    google: GoogleStub, subject: str = "student-a"
) -> tuple[TestClient, dict[str, str], str]:
    user = browser()
    csrf = google.login(user, subject)
    headers = {"X-CSRF-Token": csrf, "Cookie": "__session=" + user.cookies["__session"]}
    response = user.post("/api/runs", headers=headers)
    assert response.status_code == 201
    return user, headers, f"/agent/runs/{response.json()['run_id']}"


@pytest.mark.parametrize("origin", ["https://api.test:bad", "http://api.test"])
def test_ready_rejects_unusable_api_origins(
    agent_client: TestClient, monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setenv("KICKOFF_API_BASE_URL", origin)
    assert agent_client.get("/health").status_code == 200
    assert agent_client.get("/ready").status_code == 503


def test_gemini_draft_uses_existing_progress_store(
    agent_client: TestClient, google: GoogleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KICKOFF_MODEL_BACKEND", "gemini")
    monkeypatch.delenv("KICKOFF_MODEL_NAME", raising=False)
    monkeypatch.delenv("KICKOFF_MODEL_API_KEY", raising=False)
    assert agent_client.get("/ready").status_code == 503
    monkeypatch.setenv("KICKOFF_MODEL_API_KEY", "synthetic-key")
    monkeypatch.setenv("KICKOFF_MODEL_NAME", "../test-model")
    assert agent_client.get("/ready").status_code == 503
    monkeypatch.setenv("KICKOFF_MODEL_NAME", "test-model")

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/test-model:generateContent")
        answer = {
            "draft": {
                "assignment_title": "Homework",
                "tasks": [
                    {"title": "Write the outline", "owner": None, "due_date": None}
                ],
                "events": [],
            },
            "question": None,
        }
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "role": "model",
                            "parts": [{"text": json.dumps(answer)}],
                        },
                    }
                ],
            },
        )

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(
        main,
        "GeminiDraftModel",
        lambda name, key: GeminiDraftModel(name, key, transport=transport),
    )
    assert agent_client.get("/ready").status_code == 204
    _, headers, path = start(google)
    response = agent_client.post(
        path + "/turns",
        json={
            "turn_id": str(uuid4()),
            "handout": "We need to write an outline for homework.",
        },
        headers=headers,
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "awaiting_approval"
    assert result["draft"]["tasks"][0]["title"] == "Write the outline"
    assert agent_client.get(path, headers=headers).json() == result


def test_draft_progress_is_durable_and_polling_does_not_mint_tokens(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(kickoff_limits, "time", lambda: 1_800_000_000)
    _, headers, path = start(google)
    assert agent_client.get("/health").status_code == 200
    assert agent_client.get("/ready").status_code == 204
    assert agent_client.get(path, headers=headers).json()["status"] == "idle"
    body = {"turn_id": str(uuid4()), "handout": HANDOUT}
    draft = agent_client.post(path + "/turns", json=body, headers=headers)
    assert draft.status_code == 200
    assert draft.headers["cache-control"] == "private, no-store"
    result = draft.json()
    assert result["status"] == "awaiting_approval"
    assert result["draft"]["tasks"] == [
        {"title": "Read the rubric", "owner": None, "due_date": None}
    ]
    assert result["draft"]["events"][0]["title"] == "Review"
    assert "run_token" not in result

    with store.engine.connect() as db:
        before = db.scalar(text("SELECT count(*) FROM kickoff_run_tokens"))
        charges = db.scalar(
            text("SELECT hits FROM kickoff_rate_limits WHERE bucket='user'")
        )
    store.engine.dispose()
    with TestClient(main.app, base_url=ORIGIN) as restarted:
        for _ in range(3):
            assert restarted.get(path, headers=headers).json() == result
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM kickoff_run_tokens")) == before
        assert (
            db.scalar(text("SELECT hits FROM kickoff_rate_limits WHERE bucket='user'"))
            == charges + 3
        )
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).json() == result
    )


def test_saved_plan_reference_is_the_only_draft_source(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, headers, path = start(google)
    run_id = UUID(path.rsplit("/", 1)[-1])
    turn_id = uuid4()
    saved = PlanReference(plan_id=uuid4(), revision=1)
    writes: list[tuple[UUID, UUID, CreatePlan]] = []

    class FakePlanAPI:
        async def create(
            self,
            run_id: UUID,
            turn_id: UUID,
            request: CreatePlan,
            *,
            grant: dict[str, str],
        ) -> PlanReference:
            assert "X-Kickoff-Run-Token" in grant
            writes.append((run_id, turn_id, request))
            return saved

    monkeypatch.setitem(main.app.dependency_overrides, get_plan_writer, FakePlanAPI)
    body = {"turn_id": str(turn_id), "handout": HANDOUT}
    response = agent_client.post(path + "/turns", json=body, headers=headers)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "awaiting_approval"
    assert result["plan_id"] == str(saved.plan_id) and result["revision"] == 1
    assert result["draft"] is None

    store.engine.dispose()
    with TestClient(main.app, base_url=ORIGIN) as restarted:
        assert restarted.get(path, headers=headers).json() == result
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).json() == result
    )

    [(saved_run, saved_turn, request)] = writes
    assert (saved_run, saved_turn) == (run_id, turn_id)
    assert request.model_dump(mode="json", exclude_none=True) == {
        "plan": {
            "assignment_title": "Kickoff fixture",
            "tasks": [{"id": "t1", "title": "Read the rubric", "owner": ""}],
            "events": [
                {
                    "id": "e1",
                    "title": "Review",
                    "start": "2030-01-04T15:00:00Z",
                    "end": "2030-01-04T15:30:00Z",
                }
            ],
        }
    }
    with store.engine.connect() as db:
        stored = db.scalar(text("SELECT result_json FROM kickoff_agent_progress"))
    assert json.loads(stored) == {
        "status": "awaiting_approval",
        "plan": saved.model_dump(mode="json"),
    }


def test_agent_denies_wrong_owner_missing_csrf_and_revoked_session(
    agent_client: TestClient, google: GoogleStub
) -> None:
    user, headers, path = start(google)
    _, other, _ = start(google, "student-b")
    assert agent_client.get(path, headers=other).status_code == 404
    body = {"turn_id": str(uuid4()), "handout": HANDOUT}
    for response in (
        agent_client.post(path + "/turns", json=body, headers=other),
        agent_client.post(
            path + "/turns", json=body, headers={"Cookie": headers["Cookie"]}
        ),
    ):
        assert response.status_code in {403, 404}
        assert response.headers["cache-control"] == "private, no-store"
    assert agent_client.get(path, headers=headers).json()["status"] == "idle"
    user.post("/api/auth/logout", headers=headers)
    assert agent_client.get(path, headers=headers).status_code == 401
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).status_code
        == 401
    )


def test_cancelled_run_discards_an_in_flight_draft(
    agent_client: TestClient, google: GoogleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = Event()
    release = Event()

    class PausedModel:
        async def draft(self, turn: Turn) -> TurnResult:
            entered.set()
            await asyncio.to_thread(release.wait, 5)
            return await ScriptedModel().draft(turn)

    class CancelledPlanAPI:
        async def create(
            self,
            run_id: UUID,
            turn_id: UUID,
            request: CreatePlan,
            *,
            grant: dict[str, str],
        ) -> PlanReference:
            pytest.fail("Cancelled turns must not start a plan save.")

    monkeypatch.setitem(main.app.dependency_overrides, main.get_model, PausedModel)
    monkeypatch.setitem(
        main.app.dependency_overrides, get_plan_writer, CancelledPlanAPI
    )
    _, headers, path = start(google)
    body = {"turn_id": str(uuid4()), "handout": HANDOUT}
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(
            agent_client.post, path + "/turns", json=body, headers=headers
        )
        try:
            assert entered.wait(5)
            assert agent_client.get(path, headers=headers).json()["status"] == "working"
            assert (
                agent_client.post(path + "/cancel", headers=headers).json()["status"]
                == "cancelled"
            )
        finally:
            release.set()
        assert running.result(timeout=5).json()["status"] == "cancelled"
    assert agent_client.get(path, headers=headers).json()["draft"] is None


def test_timeout_saves_interrupted_and_requires_a_new_turn(
    agent_client: TestClient, google: GoogleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    class SlowModel:
        async def draft(self, turn: Turn) -> TurnResult:
            await asyncio.sleep(1)
            return await ScriptedModel().draft(turn)

    monkeypatch.setitem(main.app.dependency_overrides, main.get_model, SlowModel)
    monkeypatch.setattr(main, "MODEL_SECONDS", 0.01)
    _, headers, path = start(google)
    turn_id = str(uuid4())
    body = {"turn_id": turn_id, "handout": HANDOUT}
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).json()["status"]
        == "interrupted"
    )
    assert agent_client.get(path, headers=headers).json()["status"] == "interrupted"
    monkeypatch.setitem(main.app.dependency_overrides, main.get_model, ScriptedModel)
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).json()["status"]
        == "interrupted"
    )
    retry = {**body, "turn_id": str(uuid4()), "previous_turn_id": turn_id}
    assert (
        agent_client.post(path + "/turns", json=retry, headers=headers).json()["status"]
        == "awaiting_approval"
    )


def test_expired_claim_is_visible_without_polling_writes(
    agent_client: TestClient, google: GoogleStub, store: SessionStore
) -> None:
    _, headers, path = start(google)
    turn_id = str(uuid4())
    agent_client.post(
        path + "/turns", json={"turn_id": turn_id, "handout": HANDOUT}, headers=headers
    )
    with store.engine.begin() as db:
        db.execute(
            text("UPDATE kickoff_agent_progress SET status='working', lease_until=0")
        )
    result = agent_client.get(path, headers=headers).json()
    assert result["status"] == "interrupted" and result["draft"] is None
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT status FROM kickoff_agent_progress")) == "working"
