"""Offline browser, Agent, and API checks through the real run authorization."""

import asyncio
import json
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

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
from app import kickoff_limits, kickoff_run_access
from app.kickoff_agent_contracts import Turn, TurnResult
from app.kickoff_sessions import SessionStore
from app.main import app
from tests.kickoff_fixtures import ORIGIN, GoogleStub, browser
from tests.kickoff_plan_fixtures import LIST, Agent, Providers, sign_in
from tests.test_kickoff_plans import approve, create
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
    user, headers, path = start(google)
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
    assert result["draft"] is None
    saved = user.get(f"/api/plans/{result['plan_id']}").json()
    assert saved["plan"]["tasks"][0]["title"] == "Write the outline"
    assert agent_client.get(path, headers=headers).json() == result


def test_stop_switch_blocks_new_drafts_and_publishing_but_keeps_reads(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KICKOFF_AGENT_EXECUTION_PAUSED", "false")
    user = sign_in(google, store, providers)
    headers = {
        **user.write(),
        "Cookie": f"__session={user.client.cookies['__session']}",
    }
    path = f"/agent/runs/{user.run}"
    plan = create(agent, user)
    assert approve(user, plan).status_code == 200
    publish_path = f"{path}/plans/{plan['plan_id']}/publish"
    body = {"turn_id": str(uuid4()), "handout": HANDOUT}
    with store.engine.connect() as db:
        tokens = db.scalar(text("SELECT count(*) FROM kickoff_run_tokens"))

    monkeypatch.setenv("KICKOFF_AGENT_EXECUTION_PAUSED", "true")
    for route, payload in (
        (path + "/turns", body),
        (publish_path, {"revision": 1}),
    ):
        response = agent_client.post(route, json=payload, headers=headers)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "execution_paused"
        assert response.headers["cache-control"] == "private, no-store"

    assert agent_client.get(path, headers=headers).json()["status"] == "idle"
    assert user.client.get(f"/api/plans/{plan['plan_id']}").json()["approved"]
    assert providers.writes() == 0
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM kickoff_run_tokens")) == tokens
        assert db.scalar(text("SELECT count(*) FROM kickoff_plan_executions")) == 0

    monkeypatch.setenv("KICKOFF_AGENT_EXECUTION_PAUSED", "false")
    published = agent_client.post(publish_path, headers=headers, json={"revision": 1})
    assert published.json()["status"] == "succeeded"
    assert providers.writes() == 3
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).json()["status"]
        == "awaiting_approval"
    )


def test_draft_progress_is_durable_and_polling_does_not_mint_tokens(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(kickoff_limits, "time", lambda: 1_800_000_000)
    user, headers, path = start(google)
    assert agent_client.get("/health").status_code == 200
    assert agent_client.get("/ready").status_code == 204
    assert agent_client.get(path, headers=headers).json()["status"] == "idle"
    body = {"turn_id": str(uuid4()), "handout": HANDOUT}
    draft = agent_client.post(path + "/turns", json=body, headers=headers)
    assert draft.status_code == 200
    assert draft.headers["cache-control"] == "private, no-store"
    result = draft.json()
    assert result["status"] == "awaiting_approval"
    assert result["draft"] is None
    saved = user.get(f"/api/plans/{result['plan_id']}").json()
    assert saved["plan"]["tasks"] == [
        {"id": "t1", "title": "Read the rubric", "owner": "", "due_date": None}
    ]
    assert saved["plan"]["events"][0]["title"] == "Review"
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


def test_draft_save_recovers_a_lost_response_without_creating_another_plan(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, headers, path = start(google)
    turn_id = uuid4()
    save_path = f"/api/internal/runs/{path.rsplit('/', 1)[-1]}/turns/{turn_id}/plans"
    attempts: list[int] = []
    original = httpx.ASGITransport.handle_async_request

    async def lose_first_save_response(
        transport: httpx.ASGITransport, request: httpx.Request
    ) -> httpx.Response:
        response = await original(transport, request)
        if request.url.path == save_path:
            assert "X-Kickoff-Run-Token" in request.headers
            assert "Cookie" not in request.headers
            attempts.append(response.status_code)
            if len(attempts) == 1:
                await response.aclose()
                raise httpx.ReadError("Lost response", request=request)
        return response

    monkeypatch.setattr(
        httpx.ASGITransport, "handle_async_request", lose_first_save_response
    )
    body = {"turn_id": str(turn_id), "handout": HANDOUT}
    response = agent_client.post(path + "/turns", json=body, headers=headers)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "awaiting_approval"
    assert result["plan_id"] and result["revision"] == 1
    assert result["draft"] is None

    store.engine.dispose()
    with TestClient(main.app, base_url=ORIGIN) as restarted:
        assert restarted.get(path, headers=headers).json() == result
    assert (
        agent_client.post(path + "/turns", json=body, headers=headers).json() == result
    )

    assert attempts == [201, 200]
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM kickoff_plans")) == 1
        stored = db.scalar(text("SELECT result_json FROM kickoff_agent_progress"))
    assert json.loads(stored) == {
        "status": "awaiting_approval",
        "plan": {"plan_id": result["plan_id"], "revision": 1},
    }


def test_scripted_draft_edit_approve_and_publish(
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    providers: Providers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = sign_in(google, store, providers)
    headers = {
        **user.write(),
        "Cookie": f"__session={user.client.cookies['__session']}",
    }
    run_path = f"/agent/runs/{user.run}"
    draft = agent_client.post(
        run_path + "/turns",
        json={"turn_id": str(uuid4()), "handout": HANDOUT},
        headers=headers,
    )
    assert draft.status_code == 200, draft.text
    progress = draft.json()
    assert progress["status"] == "awaiting_approval" and progress["draft"] is None
    plan_id = progress["plan_id"]
    plan_path = f"/api/plans/{plan_id}"
    publish_path = f"{run_path}/plans/{plan_id}/publish"
    saved = user.client.get(plan_path).json()
    assert saved["revision"] == progress["revision"] == 1

    edited = user.client.post(
        plan_path + "/revisions",
        headers=user.write(),
        json={
            "base_revision": saved["revision"],
            "plan": {
                **saved["plan"],
                "assignment_title": "Edited kickoff",
                "trello_list_id": LIST,
                "summary_folder": "/Kickoff/Review",
            },
        },
    )
    assert edited.status_code == 201, edited.text
    revision = edited.json()
    assert providers.writes() == 0
    denied = agent_client.post(publish_path, headers=headers, json={"revision": 2})
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "approval_required"
    assert providers.writes() == 0

    approved = user.client.post(
        plan_path + "/approval",
        headers=user.write(),
        json={"revision": revision["revision"], "digest": revision["digest"]},
    )
    assert approved.status_code == 200 and approved.json()["approved"]
    stale = agent_client.post(publish_path, headers=headers, json={"revision": 1})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "approval_required"
    invalid_csrf = agent_client.post(
        publish_path,
        headers={**headers, "X-CSRF-Token": "invalid"},
        json={"revision": 2},
    )
    assert invalid_csrf.status_code == 403
    assert providers.writes() == 0

    original = httpx.ASGITransport.handle_async_request
    attempts = 0

    async def lose_publish_response(
        transport: httpx.ASGITransport, request: httpx.Request
    ) -> httpx.Response:
        nonlocal attempts
        response = await original(transport, request)
        if request.url.path == f"/api/internal/runs/{user.run}/plans/{plan_id}/publish":
            assert "Cookie" not in request.headers
            attempts += 1
            if attempts == 1:
                assert response.status_code == 200
                await response.aclose()
                raise httpx.ReadError("Lost response", request=request)
        return response

    monkeypatch.setattr(
        httpx.ASGITransport, "handle_async_request", lose_publish_response
    )
    lost = agent_client.post(publish_path, headers=headers, json={"revision": 2})
    assert lost.status_code == 503
    assert lost.headers["cache-control"] == "private, no-store"
    assert attempts == 1

    execution = user.client.get(plan_path).json()["execution"]
    assert execution["status"] == "succeeded"
    assert execution["revision"] == 2
    assert [item["status"] for item in execution["items"]] == ["created"] * 3
    assert providers.cards == ["Read the rubric"]
    assert providers.events == ["Review"]
    folder, _, markdown = providers.summaries[0]
    assert folder == "/Kickoff/Review" and "Edited kickoff" in markdown
    repeated = agent_client.post(publish_path, headers=headers, json={"revision": 2})
    assert repeated.status_code == 200
    assert repeated.json() == execution
    assert attempts == 2 and providers.writes() == 3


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
    agent_client: TestClient,
    google: GoogleStub,
    store: SessionStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = Event()
    release = Event()

    class PausedModel:
        async def draft(self, turn: Turn) -> TurnResult:
            entered.set()
            await asyncio.to_thread(release.wait, 5)
            return await ScriptedModel().draft(turn)

    monkeypatch.setitem(main.app.dependency_overrides, main.get_model, PausedModel)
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
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM kickoff_plans")) == 0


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
