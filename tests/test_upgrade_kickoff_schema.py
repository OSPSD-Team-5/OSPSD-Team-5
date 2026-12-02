"""Existing migration history and source must be valid before 006 can run."""

import json
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

from scripts import upgrade_kickoff_schema as tool

NAMES = (
    "001_kickoff_auth.sql",
    "002_kickoff_connections.sql",
    "003_kickoff_run_access.sql",
    "004_kickoff_rate_limits.sql",
    "005_kickoff_deletion_requests.sql",
    "040_kickoff_agent_progress.sql",
)
PAIRS = {name: str(index) * 64 for index, name in enumerate(NAMES, 1)} | {
    "006_kickoff_plans.sql": "a" * 64
}
RECORDED = {name: PAIRS[name] for name in NAMES}
COMMIT = "b" * 40


def test_006_is_pending_even_when_040_already_applied() -> None:
    assert tool.pending_upgrade(PAIRS, RECORDED) == ["006_kickoff_plans.sql"]
    assert tool.pending_upgrade(PAIRS, PAIRS) == []


@pytest.mark.parametrize(
    "problem",
    ["missing_initial", "changed_checksum", "unknown_version", "unreviewed_source"],
)
def test_drift_or_unreviewed_state_is_rejected(problem: str) -> None:
    pairs, recorded = dict(PAIRS), dict(RECORDED)
    if problem == "missing_initial":
        recorded.pop("040_kickoff_agent_progress.sql")
    elif problem == "changed_checksum":
        recorded["001_kickoff_auth.sql"] = "c" * 64
    elif problem == "unknown_version":
        recorded["007_unknown.sql"] = "d" * 64
    else:
        pairs["007_unknown.sql"] = "d" * 64
    with pytest.raises(ValueError):
        tool.pending_upgrade(pairs, recorded)


@pytest.fixture
def preflight(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> MagicMock:
    db = MagicMock()
    db.__enter__.return_value = db
    db.execute.side_effect = [
        Mock(),
        Mock(),
        Mock(fetchone=Mock(return_value=(True, True, True))),
        Mock(fetchone=Mock(return_value=(True,))),
        Mock(fetchall=Mock(return_value=list(RECORDED.items()))),
    ]

    @contextmanager
    def ca() -> Iterator[Path]:
        yield tmp_path / "public-ca.pem"

    monkeypatch.setattr(tool, "ca_bundle_path", ca)
    monkeypatch.setattr(
        tool, "protected_url", lambda value, ca: "protected-test-only-owner"
    )
    monkeypatch.setattr("psycopg.connect", Mock(return_value=db))
    monkeypatch.setattr(tool, "source_manifest", lambda commit: dict(PAIRS))
    return db


def test_readonly_check_does_not_invoke_runner(
    preflight: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = Mock()
    monkeypatch.setattr(tool, "migrate", runner)
    report = tool.operate("test-owner", pairs=dict(PAIRS), commit=COMMIT, execute=False)
    runner.assert_not_called()
    assert report["pending_before_execution"] == ["006_kickoff_plans.sql"]
    assert report["writes_performed"] is False
    assert preflight.execute.call_args_list[0].args == ("SET TRANSACTION READ ONLY",)
    assert not any(
        "CREATE TABLE" in call.args[0] for call in preflight.execute.call_args_list
    )


def test_execute_calls_upstream_once_after_preflight(
    preflight: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def apply(connection: str) -> list[str]:
        preflight.__exit__.assert_called_once()
        assert connection == "protected-test-only-owner"
        return ["006_kickoff_plans.sql"]

    runner = Mock(side_effect=apply)
    monkeypatch.setattr(tool, "migrate", runner)
    report = tool.operate("test-owner", pairs=dict(PAIRS), commit=COMMIT, execute=True)
    runner.assert_called_once()
    assert (
        report["applied"] == ["006_kickoff_plans.sql"]
        and report["writes_performed"] is True
    )
    assert "test-owner" not in json.dumps(report)


def test_history_drift_cannot_reach_runner(
    preflight: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    preflight.execute.side_effect = [
        Mock(),
        Mock(),
        Mock(fetchone=Mock(return_value=(True, True, True))),
        Mock(fetchone=Mock(return_value=(True,))),
        Mock(fetchall=Mock(return_value=[("007_unknown.sql", "hash")])),
    ]
    runner = Mock()
    monkeypatch.setattr(tool, "migrate", runner)
    with pytest.raises(ValueError):
        tool.operate("test-owner", pairs=dict(PAIRS), commit=COMMIT, execute=True)
    runner.assert_not_called()


def test_changed_source_after_prompt_is_blocked(
    preflight: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool, "source_manifest", lambda commit: {})
    runner = Mock()
    monkeypatch.setattr(tool, "migrate", runner)
    with pytest.raises(ValueError, match="Source changed"):
        tool.operate("test-owner", pairs=dict(PAIRS), commit=COMMIT, execute=True)
    runner.assert_not_called()


@pytest.mark.parametrize("execute", [False, True])
def test_missing_commit_never_prompts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], execute: bool
) -> None:
    monkeypatch.setattr(sys, "argv", ["upgrade", "--execute" if execute else "--check"])

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Unpinned execution cannot prompt or inspect DB")

    monkeypatch.setattr("getpass.getpass", forbidden)
    assert tool.main() == 1
    assert "failed" in capsys.readouterr().out


def test_default_mode_inspects_only_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["upgrade"])
    monkeypatch.setattr(tool, "source_manifest", lambda commit: dict(PAIRS))

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Default inspection must not read credentials")

    monkeypatch.setattr("getpass.getpass", forbidden)
    assert tool.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert (
        report["database_contacted"] is False and report["provenance_verified"] is False
    )


@pytest.mark.parametrize(
    "name,accepted",
    [("migrations/006_kickoff_plans.sql", False), ("scripts/migrate_kickoff.py", True)],
)
def test_pinned_sql_bytes_are_exact_python_line_endings_portable(
    monkeypatch: pytest.MonkeyPatch, name: str, accepted: bool
) -> None:
    monkeypatch.setattr(
        tool, "inspect", lambda root: ({name: b"source\r\n"}, dict(PAIRS))
    )
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            ["git"], 0, b"source\n", b""
        ),
    )
    if accepted:
        assert tool.source_manifest(COMMIT) == PAIRS
    else:
        with pytest.raises(ValueError):
            tool.source_manifest(COMMIT)


def test_applied_006_is_a_noop_even_with_execute(
    preflight: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    preflight.execute.side_effect = [
        Mock(),
        Mock(),
        Mock(fetchone=Mock(return_value=(True, True, True))),
        Mock(fetchone=Mock(return_value=(True,))),
        Mock(fetchall=Mock(return_value=list(PAIRS.items()))),
    ]
    runner = Mock()
    monkeypatch.setattr(tool, "migrate", runner)
    report = tool.operate("test-owner", pairs=dict(PAIRS), commit=COMMIT, execute=True)
    runner.assert_not_called()
    assert report["writes_performed"] is False and report["applied"] == []


@pytest.mark.parametrize("problem", ["identity", "busy_lock"])
def test_wrong_owner_or_active_migration_blocks_execution(
    preflight: MagicMock, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    identity = (False, True, True) if problem == "identity" else (True, True, True)
    preflight.execute.side_effect = [
        Mock(),
        Mock(),
        Mock(fetchone=Mock(return_value=identity)),
        Mock(fetchone=Mock(return_value=(False,))),
    ]
    runner = Mock()
    monkeypatch.setattr(tool, "migrate", runner)
    with pytest.raises(ValueError):
        tool.operate("test-owner", pairs=dict(PAIRS), commit=COMMIT, execute=True)
    runner.assert_not_called()
