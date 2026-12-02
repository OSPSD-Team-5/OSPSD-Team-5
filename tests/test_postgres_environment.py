"""Offline checks for operator safety, scoped probes and secret redaction."""

import json
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from scripts.postgres_environment import (
    RUNTIME_ROLE,
    audit_access,
    bootstrap,
    check,
    check_identity,
    diagnose,
    identity_checks,
    main,
    validate_url,
)

ADMIN = "postgresql://owner:PRIVATE@ep-example.us-east-2.aws.neon.tech/kickoff"
RUNTIME = ADMIN.replace("owner:", RUNTIME_ROLE + ":")
IDENTITY = ("kickoff", RUNTIME_ROLE, True, *([False] * 8))


@pytest.fixture(autouse=True)
def offline_ca() -> Iterator[None]:
    # Driver fakes do not need a real certificate or Windows filesystem changes.
    with patch(
        "scripts.postgres_environment.ca_bundle_path",
        side_effect=lambda: nullcontext(Path("offline-ca.pem")),
    ):
        yield


def connection_factory() -> tuple[Mock, list[MagicMock]]:
    connections = [MagicMock() for _ in range(3)]
    for connection in connections:
        connection.__enter__.return_value = connection
        connection.pgconn.ssl_in_use = True
    return Mock(side_effect=connections), connections


@pytest.mark.parametrize(
    "url,admin",
    [
        (ADMIN, True),
        (RUNTIME, False),
        (RUNTIME.replace("ep-example.", "ep-example-pooler."), False),
    ],
)
def test_supported_connection_modes(url: str, admin: bool) -> None:
    validate_url(url, bootstrap=admin)


@pytest.mark.parametrize(
    "url,admin",
    [
        (ADMIN.replace("kickoff", "production"), True),
        (ADMIN.replace("ep-example.", "ep-example-pooler."), True),
        (ADMIN, False),
        (RUNTIME.replace(".neon.tech", ".neon.tech.attacker.test"), False),
        (RUNTIME.replace("postgresql:", "http:"), False),
        (RUNTIME.replace(":PRIVATE", ""), False),
        (RUNTIME + "#fragment", False),
    ],
)
def test_reject_wrong_target_before_connect(url: str, admin: bool) -> None:
    with pytest.raises(ValueError):
        validate_url(url, bootstrap=admin)


@pytest.mark.parametrize("column", range(3, 11))
def test_require_unprivileged_runtime(column: int) -> None:
    connection = MagicMock()
    connection.pgconn.ssl_in_use = True
    row = list(IDENTITY)
    row[column] = not row[column]
    connection.execute.return_value.fetchone.return_value = tuple(row)
    with pytest.raises(ValueError):
        check_identity(connection)


def test_read_only_probe_overrides_weak_tls_without_writes() -> None:
    connect, connections = connection_factory()
    connections[0].execute.return_value.fetchone.return_value = IDENTITY
    result = check(connect, RUNTIME + "?sslmode=disable", persistence=False)
    assert result["tls"] == "verified"
    assert connect.call_args.kwargs["sslmode"] == "verify-full"
    assert connect.call_args.kwargs["channel_binding"] == "require"
    assert connect.call_args.kwargs["connect_timeout"] == 15
    assert connect.call_args.kwargs["prepare_threshold"] is None
    assert connect.call_count == 1
    assert all(
        not call.args[0].startswith(("INSERT", "DELETE", "CREATE"))
        for call in connections[0].execute.call_args_list
    )


def test_persistence_reconnect_and_cleanup_use_only_the_same_marker() -> None:
    connect, connections = connection_factory()
    connections[0].execute.return_value.fetchone.return_value = IDENTITY
    connections[1].execute.return_value.fetchone.side_effect = [IDENTITY, ("marker",)]
    connections[2].execute.return_value.fetchone.side_effect = [IDENTITY, None]
    with patch("scripts.postgres_environment.uuid4", return_value=Mock(hex="marker")):
        result = check(connect, RUNTIME, persistence=True)
    assert connect.call_count == 3
    assert result["cleanup"] == "confirmed absent"
    insert = connections[0].execute.call_args
    delete = connections[1].execute.call_args
    assert insert.args[1] == delete.args[1] == ("marker",)
    assert "WHERE marker = %s" in delete.args[0]
    assert "service restart" not in result["persistence"]


def test_uncertain_commit_reports_locator_and_does_not_retry(
    capsys: pytest.CaptureFixture[str],
) -> None:
    connect, connections = connection_factory()
    connections[0].execute.return_value.fetchone.return_value = IDENTITY
    connections[0].__exit__.side_effect = RuntimeError("PRIVATE URL")
    with pytest.raises(RuntimeError):
        check(connect, RUNTIME, persistence=True)
    output = json.loads(capsys.readouterr().out)
    assert output["cleanup"] == "inspect before retrying"
    assert len(output["probe_marker"]) == 32
    assert connect.call_count == 1


def test_existing_role_blocks_all_bootstrap_writes() -> None:
    connect, connections = connection_factory()
    connections[0].execute.return_value.fetchone.return_value = (1,)
    with pytest.raises(ValueError, match="already exists"):
        bootstrap(connect, ADMIN, "x" * 40, Mock())
    assert connections[0].execute.call_count == 2


def test_bootstrap_grants_only_runtime_data_access() -> None:
    connect, connections = connection_factory()
    connections[0].execute.return_value.fetchone.return_value = None
    sql = Mock()
    bootstrap(connect, ADMIN, "x" * 40, sql)
    sql.Literal.assert_called_once_with("x" * 40)
    role_sql = sql.SQL.call_args.args[0]
    assert "NOBYPASSRLS" in role_sql and "NOCREATEROLE" in role_sql
    statements = [
        call.args[0]
        for call in connections[0].execute.call_args_list
        if isinstance(call.args[0], str)
    ]
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in statements
    assert not any("GRANT ALL" in statement for statement in statements)
    assert not any("ALTER DEFAULT PRIVILEGES" in statement for statement in statements)
    assert not any(
        "ON ALL TABLES" in statement or "ON ALL SEQUENCES" in statement
        for statement in statements
    )
    assert not any(
        "public." in statement and statement.startswith("GRANT")
        for statement in statements
    )


def test_cli_never_prints_driver_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    driver = Mock()
    driver.connect.side_effect = RuntimeError(ADMIN + " PRIVATE SQL PASSWORD")
    with (
        patch("scripts.postgres_environment.getpass.getpass", return_value=RUNTIME),
        patch(
            "scripts.postgres_environment.importlib.import_module", return_value=driver
        ),
    ):
        assert main(["check"]) == 1
    output = capsys.readouterr().out
    driver.connect.assert_called_once()
    assert json.loads(output)["result"] == "failed"
    assert "PRIVATE" not in output and "postgresql" not in output


def test_diagnose_is_read_only_and_inspects_only_supplied_markers() -> None:
    connect, connections = connection_factory()
    first, second = "a" * 32, "b" * 32
    connections[0].execute.return_value.fetchone.side_effect = [
        IDENTITY,
        (first,),
        None,
    ]
    result = diagnose(connect, RUNTIME, [first, second])
    assert result["writes_performed"] is False
    assert result["probe_markers"] == {first: "present", second: "absent"}
    statements = [call.args[0] for call in connections[0].execute.call_args_list]
    assert statements[0] == "SET TRANSACTION READ ONLY"
    assert all(statement.startswith(("SET", "SELECT")) for statement in statements)
    connect.assert_called_once()


def test_diagnose_reports_failed_privilege_without_account_values() -> None:
    connect, connections = connection_factory()
    row = list(IDENTITY)
    row[-1] = True
    connections[0].execute.return_value.fetchone.return_value = tuple(row)
    result = diagnose(connect, RUNTIME, [])
    assert result["result"] == "failed"
    assert result["checks"]["cannot_create_schemas"] is False
    assert "PRIVATE" not in json.dumps(result)
    assert "kickoff_runtime" not in json.dumps(result)


def test_diagnose_reports_connection_stage_and_allowlisted_code_only() -> None:
    error = RuntimeError("PRIVATE PASSWORD URL")
    error.sqlstate = "28P01"  # type: ignore[attr-defined]
    connect = Mock(side_effect=error)
    result = diagnose(connect, RUNTIME, [])
    assert result["stage"] == "connect" and result["sqlstate"] == "28P01"
    assert "PRIVATE" not in json.dumps(result)


def test_missing_identity_row_is_explicitly_failed() -> None:
    assert identity_checks(None, client_tls=True) == {"identity_row_available": False}


def test_proxy_backend_non_tls_does_not_reject_verified_client_tls() -> None:
    connect, connections = connection_factory()
    row = list(IDENTITY)
    row[2] = False
    connections[0].execute.return_value.fetchone.return_value = tuple(row)
    result = diagnose(connect, RUNTIME, [])
    assert result["result"] == "passed"
    assert result["checks"]["client_tls_enabled"] is True
    assert connect.call_args.kwargs["sslmode"] == "verify-full"
    assert connect.call_args.kwargs["channel_binding"] == "require"


def test_server_tls_cannot_mask_unencrypted_client_connection() -> None:
    connect, connections = connection_factory()
    connections[0].pgconn.ssl_in_use = False
    connections[0].execute.return_value.fetchone.return_value = IDENTITY
    result = diagnose(connect, RUNTIME, [])
    assert result["result"] == "failed"
    assert result["checks"]["client_tls_enabled"] is False


def test_acl_inventory_is_read_only_and_exposes_no_credentials() -> None:
    connect, connections = connection_factory()
    connections[0].execute.return_value.fetchone.side_effect = [
        ("kickoff", "owner"),
        (1,),
    ]
    connections[0].execute.return_value.fetchall.side_effect = [
        [("public", "r", "DELETE", True)],
        [("kickoff_accounts", True, True, False, True, False)],
    ]
    result = audit_access(connect, ADMIN)
    assert result["writes_performed"] is False
    assert result["default_grants"][0]["privilege"] == "DELETE"
    assert result["public_tables"][0]["delete"] is True
    assert "PRIVATE" not in json.dumps(result)
    assert all(
        call.args[0].startswith(("SET", "SELECT"))
        for call in connections[0].execute.call_args_list
    )
