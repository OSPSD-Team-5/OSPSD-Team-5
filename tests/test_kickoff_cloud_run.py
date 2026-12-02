"""Cloud Run metadata must not select legacy shared-account auth in Kickoff."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import runtime
from app.main import app


def test_cloud_run_kickoff_starts_without_shared_google_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("K_SERVICE", "team5-kickoff-api-verify")
    monkeypatch.setenv("CALENDAR_MODE", "kickoff")
    monkeypatch.delenv("CALENDAR_TOKEN_FILE", raising=False)
    monkeypatch.delenv("CALENDAR_BEARER_FILE", raising=False)
    legacy = Mock(side_effect=AssertionError("Legacy initialization must not run"))
    monkeypatch.setattr(runtime, "validate_hosted_config", legacy)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 204
        response = client.get("/api/auth/session")
        assert response.status_code == 401
        assert response.headers["cache-control"] == "private, no-store"
        assert client.post("/workflows/scheduled-issues", json={}).status_code == 404
        assert client.get("/docs").status_code == 404
    legacy.assert_not_called()


@pytest.mark.parametrize("mode", [None, "hosted"])
def test_legacy_cloud_run_still_requires_shared_configuration(
    monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    monkeypatch.setenv("K_SERVICE", "team5-calendar-verify")
    if mode is None:
        monkeypatch.delenv("CALENDAR_MODE", raising=False)
    else:
        monkeypatch.setenv("CALENDAR_MODE", mode)
    legacy = Mock(side_effect=RuntimeError("Required legacy configuration"))
    monkeypatch.setattr(runtime, "validate_hosted_config", legacy)
    with pytest.raises(RuntimeError, match="Required legacy configuration"):
        with TestClient(app):
            pass
    legacy.assert_called_once()
