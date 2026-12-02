"""Initial migrations refuse existing state and changed release source."""

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import initialize_kickoff_schema as tool


@pytest.mark.parametrize(
    "tables,identity",
    [
        ((1,), (True, True, True)),
        ((0,), (False, True, True)),
        ((0,), (True, False, True)),
        ((0,), (True, True, False)),
    ],
)
def test_existing_tables_or_wrong_authority_cannot_reach_migrations(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    tables: tuple[int],
    identity: tuple[bool, bool, bool],
) -> None:
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    rows = [
        Mock(),
        Mock(),
        Mock(fetchone=Mock(return_value=identity)),
        Mock(fetchone=Mock(return_value=tables)),
    ]
    connection.execute.side_effect = rows

    @contextmanager
    def ca() -> Iterator[Path]:
        yield tmp_path / "public-ca.pem"

    applied = Mock()
    monkeypatch.setattr(tool, "ca_bundle_path", ca)
    monkeypatch.setattr(tool, "protected_url", lambda value, ca: value)
    monkeypatch.setattr("psycopg.connect", Mock(return_value=connection))
    monkeypatch.setattr(tool, "migrate", applied)
    with pytest.raises(ValueError):
        tool.initialize("test-only-owner-url")
    applied.assert_not_called()
    assert connection.execute.call_args_list[0].args == ("SET TRANSACTION READ ONLY",)
    assert not any(
        "CREATE TABLE" in call.args[0] for call in connection.execute.call_args_list
    )


def test_source_bytes_must_match_published_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pairs = {name: "checksum" for name in tool.INITIAL}
    monkeypatch.setattr(
        tool,
        "inspect",
        lambda root: ({"migrations/example.sql": b"reviewed SQL"}, pairs),
    )
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            ["git"], 0, b"changed SQL", b""
        ),
    )
    with pytest.raises(ValueError, match="differs"):
        tool.pinned_source("a" * 40)


def test_changed_migration_set_requires_new_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        tool, "inspect", lambda root: ({}, {"006_new_plans.sql": "hash"})
    )
    with pytest.raises(ValueError, match="changed migration set"):
        tool.pinned_source("a" * 40)


def test_default_mode_is_offline_and_never_prompts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["initialize", "--commit", "a" * 40])
    monkeypatch.setattr(
        tool, "pinned_source", lambda commit: {"001.sql": "safe-checksum"}
    )

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Default mode must not prompt or connect")

    monkeypatch.setattr("getpass.getpass", forbidden)
    monkeypatch.setattr(tool, "initialize", forbidden)
    assert tool.main() == 0
    assert '"database_contacted": false' in capsys.readouterr().out


def test_empty_schema_uses_upstream_runner_after_readonly_preflight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[str] = []
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(
        side_effect=lambda *args: events.append("preflight_closed")
    )
    connection.execute.side_effect = [
        Mock(),
        Mock(),
        Mock(fetchone=Mock(return_value=(True, True, True))),
        Mock(fetchone=Mock(return_value=(0,))),
    ]

    @contextmanager
    def ca() -> Iterator[Path]:
        yield tmp_path / "public-ca.pem"

    def apply(url: str) -> list[str]:
        assert events == ["preflight_closed"]
        assert url == "protected-test-url"
        return ["001_kickoff_auth.sql"]

    monkeypatch.setattr(tool, "ca_bundle_path", ca)
    monkeypatch.setattr(tool, "protected_url", lambda value, ca: "protected-test-url")
    monkeypatch.setattr("psycopg.connect", Mock(return_value=connection))
    monkeypatch.setattr(tool, "migrate", apply)
    assert tool.initialize("test-owner-url") == ["001_kickoff_auth.sql"]


@pytest.mark.parametrize(
    "name,accepted",
    [("scripts/migrate_kickoff.py", True), ("migrations/001.sql", False)],
)
def test_python_crlf_is_portable_but_sql_ledger_bytes_remain_exact(
    monkeypatch: pytest.MonkeyPatch, name: str, accepted: bool
) -> None:
    pairs = {name: "checksum" for name in tool.INITIAL}
    monkeypatch.setattr(tool, "inspect", lambda root: ({name: b"line\r\n"}, pairs))
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(["git"], 0, b"line\n", b""),
    )
    if accepted:
        assert tool.pinned_source("a" * 40) == pairs
    else:
        with pytest.raises(ValueError, match="differs"):
            tool.pinned_source("a" * 40)
