"""Offline transport checks for bounded authenticated workload collection."""

import getpass
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from scripts import verify_kickoff_workload as command
from scripts.verify_kickoff_workload import User, validate, workload

ORIGIN = "https://kickoff.example.test"
COMMIT = "a" * 40
A = User(UUID(int=1), "private-session-a")
B = User(UUID(int=2), "private-session-b")
CACHE = {"Cache-Control": "private, no-store"}


def transport(requests: list[httpx.Request]) -> httpx.MockTransport:
    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        run_id = request.url.path.rsplit("/", 1)[1]
        cookie = request.headers.get("cookie", "")
        owner = A if run_id == str(A.run_id) else B
        if not cookie:
            return httpx.Response(
                401, json={"detail": "Sign in required"}, headers=CACHE
            )
        if cookie != "__session=" + owner.session:
            return httpx.Response(404, json={"detail": "Unavailable"}, headers=CACHE)
        return httpx.Response(
            200,
            json={"run_id": run_id, "status": "idle"},
            headers={**CACHE, "Set-Cookie": "unrelated=do-not-forward"},
        )

    return httpx.MockTransport(respond)


def test_two_user_reads_are_bounded_and_evidence_has_no_credentials() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    with httpx.Client(
        transport=transport(requests),
        headers={"Authorization": "ambient-secret"},
        cookies={"__session": "ambient-cookie"},
    ) as client:
        report = workload(
            client,
            origin=ORIGIN,
            commit=COMMIT,
            users=(A, B),
            rounds=3,
            sleep=sleeps.append,
        )
    assert report["result"] == "passed" and report["requests"] == 10
    assert sleeps == [5, 5]
    assert all(request.method == "GET" for request in requests)
    assert all("authorization" not in request.headers for request in requests)
    assert all(
        "unrelated" not in request.headers.get("cookie", "") for request in requests
    )
    assert [r.headers.get("cookie") for r in requests[:4]] == [
        "__session=" + B.session,
        "__session=" + A.session,
        None,
        None,
    ]
    evidence = json.dumps(report)
    assert all(
        value not in evidence
        for value in (
            A.session,
            B.session,
            str(A.run_id),
            str(B.run_id),
            "ambient-secret",
        )
    )


@pytest.mark.parametrize("status", [200, 302, 403, 429, 500])
def test_isolation_failure_stops_without_retry_or_following_redirect(
    status: int,
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status,
            json={"detail": "sensitive-error"},
            headers={**CACHE, "Location": "https://other.example.test"},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        report = workload(client, origin=ORIGIN, commit=COMMIT, users=(A, B))
    assert report["result"] == "failed" and len(calls) == 1
    assert "sensitive-error" not in json.dumps(report)


@pytest.mark.parametrize(
    "problem", ["wrong_run", "invalid_json", "public_cache", "transport"]
)
def test_own_progress_failure_stops_and_never_records_response(problem: str) -> None:
    requests: list[httpx.Request] = []
    normal = transport(requests)

    def respond(request: httpx.Request) -> httpx.Response:
        if len(requests) < 4:
            return normal.handle_request(request)
        requests.append(request)
        if problem == "transport":
            raise httpx.ReadTimeout("private-session-a", request=request)
        if problem == "invalid_json":
            return httpx.Response(200, content=b"sensitive-response", headers=CACHE)
        return httpx.Response(
            200,
            json={
                "run_id": str(B.run_id) if problem == "wrong_run" else str(A.run_id),
                "status": "idle",
            },
            headers={} if problem == "public_cache" else CACHE,
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        report = workload(client, origin=ORIGIN, commit=COMMIT, users=(A, B))
    assert report["result"] == "failed" and len(requests) == 5
    assert report["requests"] == 5
    assert "sensitive-response" not in json.dumps(report)
    assert A.session not in json.dumps(report)


@pytest.mark.parametrize(
    "origin,commit,rounds,interval",
    [
        ("http://example.test", COMMIT, 2, 5),
        ("https://user:secret@example.test", COMMIT, 2, 5),
        (ORIGIN, "main", 2, 5),
        (ORIGIN, COMMIT, 25, 5),
        (ORIGIN, COMMIT, 0, 5),
        (ORIGIN, COMMIT, 2, 4),
        (ORIGIN, COMMIT, 2, float("nan")),
    ],
)
def test_invalid_budget_or_provenance_is_rejected(
    origin: str, commit: str, rounds: int, interval: float
) -> None:
    with pytest.raises(ValueError):
        validate(origin, commit, rounds, interval)


@pytest.mark.parametrize(
    "other",
    [
        User(A.run_id, B.session),
        User(B.run_id, A.session),
        User(B.run_id, "bad;cookie"),
        User(B.run_id, "bad\nvalue"),
    ],
)
def test_invalid_user_context_is_rejected_before_network(other: User) -> None:
    requests: list[httpx.Request] = []
    with (
        httpx.Client(transport=transport(requests)) as client,
        pytest.raises(ValueError),
    ):
        workload(client, origin=ORIGIN, commit=COMMIT, users=(A, other))
    assert not requests


def test_deadline_stops_before_next_request() -> None:
    requests: list[httpx.Request] = []
    times: Iterator[float] = iter([0, 600, 600])
    with httpx.Client(transport=transport(requests)) as client:
        report = workload(
            client,
            origin=ORIGIN,
            commit=COMMIT,
            users=(A, B),
            clock=lambda: next(times),
        )
    assert report["result"] == "failed" and not requests


def test_default_cli_is_offline_without_reading_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Preparation must not read credentials or create an HTTP client")

    monkeypatch.setattr(sys, "argv", ["probe", "--origin", ORIGIN, "--commit", COMMIT])
    monkeypatch.setattr(getpass, "getpass", forbidden)
    monkeypatch.setattr(httpx, "Client", forbidden)
    assert command.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["network_contacted"] is False and result["result"] == "prepared"
    assert result["maximum_requests"] == 8


def test_existing_evidence_is_preserved_before_prompt_or_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    destination = tmp_path / "evidence.json"
    destination.write_text("previous evidence", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "--origin",
            ORIGIN,
            "--commit",
            COMMIT,
            "--run-a",
            str(A.run_id),
            "--run-b",
            str(B.run_id),
            "--execute",
            "--output",
            str(destination),
        ],
    )

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Existing evidence must be checked before reading credentials")

    monkeypatch.setattr(getpass, "getpass", forbidden)
    assert command.main() == 1
    assert json.loads(capsys.readouterr().out)["result"] == "failed"
    assert destination.read_text(encoding="utf-8") == "previous evidence"
