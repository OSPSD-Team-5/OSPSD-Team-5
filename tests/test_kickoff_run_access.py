"""Agent identity, run scope and current browser session are all required."""

import json
import time
from types import SimpleNamespace
from typing import Annotated
from unittest.mock import Mock
from uuid import UUID

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import kickoff_run_access
from app.kickoff_run_access import Operation, run_owner
from app.kickoff_sessions import SessionStore, get_session_store
from tests.kickoff_fixtures import GoogleStub, b64, browser


def service_token(
    key: rsa.RSAPrivateKey, subject: str = "agent", aud: str = "api"
) -> str:
    now = int(time.time())
    claims = {
        "sub": subject,
        "iss": "https://accounts.google.com",
        "aud": aud,
        "iat": now,
        "exp": now + 300,
    }
    msg = b64(b'{"alg":"RS256","kid":"test"}') + "." + b64(json.dumps(claims).encode())
    signature = key.sign(msg.encode(), padding.PKCS1v15(), hashes.SHA256())
    return "Bearer " + msg + "." + b64(signature)


def test_agent_checks_caller_scope_and_live_session(
    google: GoogleStub,
    store: SessionStore,
    signing_key: rsa.RSAPrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KICKOFF_AGENT_AUDIENCE", "api")
    monkeypatch.setenv("KICKOFF_AGENT_SUBJECT", "agent")
    key = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    certs = SimpleNamespace(
        status=200, data=json.dumps({"test": key.decode()}).encode()
    )
    monkeypatch.setattr(
        kickoff_run_access, "GoogleRequest", Mock(return_value=Mock(return_value=certs))
    )
    a, b = browser(), browser()
    acsrf = google.login(a)
    bcsrf = google.login(b, "student-b")
    assert a.post("/api/runs").status_code == 403
    created = a.post("/api/runs", headers={"X-CSRF-Token": acsrf})
    assert created.status_code == 201 and list(created.json()) == ["run_id"]
    run = created.json()["run_id"]
    other = b.post("/api/runs", headers={"X-CSRF-Token": bcsrf}).json()["run_id"]
    base = f"/api/internal/runs/{run}/authorize/"
    service = {"Authorization": service_token(signing_key)}
    assert a.post(base + "progress").status_code == 401
    for token in (
        service_token(signing_key, "other"),
        service_token(signing_key, aud="elsewhere"),
    ):
        assert a.post(
            base + "progress", headers={"Authorization": token}
        ).status_code in (401, 403)
    assert b.post(base + "progress", headers=service).status_code == 404
    assert a.post(base + "publish", headers=service).status_code == 403
    response = a.post(base + "progress", headers=service)
    token = response.json()["run_token"]
    assert response.headers["cache-control"] == "private, no-store"

    # Track 2 installs the same dependencies on its actual business handlers.
    tools = FastAPI()
    tools.dependency_overrides[get_session_store] = lambda: store

    @tools.get("/{run_id}/progress")
    def progress(
        run_id: UUID, owner: Annotated[str, Depends(run_owner(Operation.PROGRESS))]
    ) -> str:
        return owner

    @tools.post("/{run_id}/publish")
    def publish(
        run_id: UUID, owner: Annotated[str, Depends(run_owner(Operation.PUBLISH))]
    ) -> str:
        return owner

    agent = TestClient(tools)
    headers = {**service, "X-Kickoff-Run-Token": token}
    path = f"/{run}/progress"
    assert agent.get(path, headers=service).status_code == 401
    assert agent.get(path, headers={"X-Kickoff-Run-Token": token}).status_code == 401
    assert (
        agent.get(path, headers=headers).json()
        == a.get("/api/auth/session").json()["user"]["id"]
    )
    assert agent.get(f"/{other}/progress", headers=headers).status_code == 403
    assert agent.post(f"/{run}/publish", headers=headers).status_code == 403
    with store.engine.begin() as db:
        db.execute(text("UPDATE kickoff_run_tokens SET expires_at=0"))
    assert agent.get(path, headers=headers).status_code == 403
    issued = a.post(base + "publish", headers={**service, "X-CSRF-Token": acsrf})
    headers["X-Kickoff-Run-Token"] = issued.json()["run_token"]
    assert agent.post(f"/{run}/publish", headers=headers).status_code == 200
    a.post("/api/auth/logout", headers={"X-CSRF-Token": acsrf})
    assert agent.post(f"/{run}/publish", headers=headers).status_code == 403
    assert (
        a.post(base + "publish", headers={**service, "X-CSRF-Token": acsrf}).status_code
        == 401
    )
