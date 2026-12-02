# /// script
# requires-python = ">=3.14"
# dependencies = ["psycopg[binary]==3.3.9", "certifi==2026.7.22"]
# ///
"""Opt-in Neon setup/probe; credentials are prompted, never logged or saved."""

import argparse
import getpass
import importlib
import json
import os
import re
import ssl
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import uuid4

RUNTIME_ROLE = "kickoff_runtime"
PROBE_TABLE = "track5_ops.persistence_probe"
Connect = Callable[..., Any]


class IdentityCheckError(ValueError):
    def __init__(self, checks: dict[str, bool]) -> None:
        super().__init__("Database, TLS or limited-runtime-role check failed.")
        self.checks = checks


def identity_checks(row: Any, *, client_tls: bool) -> dict[str, bool]:
    if not row or len(row) != 11:
        return {"identity_row_available": False}
    names = (
        "not_superuser",
        "cannot_create_database",
        "cannot_create_role",
        "cannot_replicate",
        "cannot_bypass_rls",
        "not_neon_superuser_member",
        "cannot_create_public_objects",
        "cannot_create_schemas",
    )
    return {
        "database_matches": row[0] == "kickoff",
        "runtime_role_matches": row[1] == RUNTIME_ROLE,
        # pg_stat_ssl describes the backend hop, not client-to-Neon-proxy TLS.
        "client_tls_enabled": client_tls is True,
        **{name: value is False for name, value in zip(names, row[3:], strict=True)},
    }


def safe_sqlstate(error: Exception) -> str | None:
    code = getattr(error, "sqlstate", None)
    if code in {
        "28P01",
        "28000",
        "42501",
        "42P01",
        "42703",
        "42601",
        "57014",
        "08000",
        "08001",
        "08003",
        "08004",
        "08006",
        "08007",
        "08P01",
    }:
        return str(code)
    return None


def create_private_windows_directory(path: Path) -> None:
    """Atomically create a directory with a protected, inheritable owner/SYSTEM ACL."""
    if sys.platform != "win32":
        raise OSError("Windows ACL staging is only available on Windows.")
    import ctypes
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", wintypes.LPVOID),
            ("bInheritHandle", wintypes.BOOL),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.DWORD),
    ]
    convert.restype = wintypes.BOOL
    create = kernel.CreateDirectoryW
    create.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SecurityAttributes)]
    create.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.LPVOID]
    kernel.LocalFree.restype = wintypes.LPVOID
    volume = kernel.GetVolumeInformationW
    volume.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    volume.restype = wintypes.BOOL
    flags = wintypes.DWORD()
    if not volume(path.anchor, None, 0, None, None, ctypes.byref(flags), None, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    if not flags.value & 0x8:  # FS_PERSISTENT_ACLS
        raise OSError("CA staging requires a filesystem supporting Windows ACLs.")
    descriptor = wintypes.LPVOID()
    # OW means the object's owner; P prevents inherited access from ProgramData.
    if not convert(
        "D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)", 1, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = SecurityAttributes(
            ctypes.sizeof(SecurityAttributes), descriptor, False
        )
        if not create(str(path), ctypes.byref(attributes)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)


def windows_ca_base() -> Path:
    base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")).resolve(strict=True)
    if not base.is_dir() or not str(base).isascii():
        raise ValueError(
            "An existing ASCII ProgramData path is required for CA staging."
        )
    return base


@contextmanager
def ca_bundle_path() -> Iterator[Path]:
    """Stage non-ASCII Windows paths without weakening TLS or copying credentials."""
    certifi = importlib.import_module("certifi")
    source = Path(certifi.where()).resolve(strict=True)
    if sys.platform != "win32" or str(source).isascii():
        yield source
        return
    directory = windows_ca_base() / ("team5-kickoff-ca-" + uuid4().hex)
    create_private_windows_directory(directory)
    target = directory / "cacert.pem"
    created = False
    try:
        # Exclusive creation; the file inherits the directory's owner/SYSTEM ACL.
        with target.open("xb") as output:
            created = True
            output.write(source.read_bytes())
        yield target
    finally:
        # Remove only this invocation's known file/directory; never recurse.
        if created:
            target.unlink(missing_ok=True)
        if not any(directory.iterdir()):
            directory.rmdir()


def check_ca() -> dict[str, str | bool]:
    """Load the selected CA locally; no connection URL or database is involved."""
    with ca_bundle_path() as path:
        ssl.create_default_context(cafile=str(path))
        return {
            "result": "passed",
            "operation": "ca-check",
            "ca_file_exists": path.is_file(),
            "ca_path_ascii": str(path).isascii(),
            "ca_bundle_loadable": True,
            "sslmode": "verify-full",
            "channel_binding": "require",
            "database_contacted": False,
        }


def validate_url(url: str, *, bootstrap: bool) -> None:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not host.endswith(".neon.tech")
        or not parsed.username
        or not parsed.password
        or unquote(parsed.path) != "/kickoff"
        or parsed.fragment
    ):
        raise ValueError(
            "Use a Neon PostgreSQL URL for the dedicated kickoff database."
        )
    if bootstrap and "-pooler." in host:
        raise ValueError("Bootstrap requires the direct, non-pooled connection.")
    if not bootstrap and unquote(parsed.username) != RUNTIME_ROLE:
        raise ValueError("Checks require the kickoff_runtime role, not the owner.")


def connect_database(connect: Connect, url: str) -> Any:
    with ca_bundle_path() as path:
        # Keep the CA until the synchronous TLS handshake finishes, then clean up.
        return connect(
            url,
            sslmode="verify-full",
            sslrootcert=str(path),
            channel_binding="require",
            connect_timeout=15,
            prepare_threshold=None,
        )


def bootstrap(connect: Connect, url: str, password: str, sql: Any) -> dict[str, str]:
    """Create a new limited role and operational probe table, transactionally."""
    validate_url(url, bootstrap=True)
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", password):
        raise ValueError(
            "Use a unique runtime password of at least 32 URL-safe characters."
        )
    with connect_database(connect, url) as connection:
        connection.execute("SET LOCAL statement_timeout = '10s'")
        exists = connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (RUNTIME_ROLE,)
        ).fetchone()
        if exists:
            raise ValueError("Runtime role already exists; inspect before changing it.")
        connection.execute(
            sql.SQL(
                "CREATE ROLE kickoff_runtime LOGIN PASSWORD {} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
            ).format(sql.Literal(password))
        )
        for statement in (
            "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
            "GRANT CONNECT ON DATABASE kickoff TO kickoff_runtime",
            "GRANT USAGE ON SCHEMA public TO kickoff_runtime",
            "CREATE SCHEMA track5_ops",
            "CREATE TABLE track5_ops.persistence_probe (marker text PRIMARY KEY)",
            "GRANT USAGE ON SCHEMA track5_ops TO kickoff_runtime",
            "GRANT SELECT, INSERT, DELETE ON track5_ops.persistence_probe "
            "TO kickoff_runtime",
        ):
            connection.execute(statement)
    return {"result": "passed", "operation": "bootstrap", "runtime_role": "created"}


def check_identity(connection: Any) -> dict[str, bool]:
    connection.execute("SET LOCAL statement_timeout = '10s'")
    row = connection.execute(
        "SELECT current_database(), current_user, s.ssl, "
        "r.rolsuper, r.rolcreatedb, r.rolcreaterole, r.rolreplication, r.rolbypassrls, "
        "pg_has_role(current_user, 'neon_superuser', 'MEMBER'), "
        "has_schema_privilege(current_user, 'public', 'CREATE'), "
        "has_database_privilege(current_user, current_database(), 'CREATE') "
        "FROM pg_roles r JOIN pg_stat_ssl s ON s.pid = pg_backend_pid() "
        "WHERE r.rolname = current_user"
    ).fetchone()
    checks = identity_checks(row, client_tls=connection.pgconn.ssl_in_use is True)
    if not all(checks.values()):
        raise IdentityCheckError(checks)
    return checks


def audit_access(connect: Connect, url: str) -> dict[str, Any]:
    """Inventory existing runtime/default ACLs without changing any privileges."""
    validate_url(url, bootstrap=True)
    with connect_database(connect, url) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        connection.execute("SET LOCAL statement_timeout = '10s'")
        identity = connection.execute(
            "SELECT current_database(), current_user"
        ).fetchone()
        if not identity or identity[0] != "kickoff" or identity[1] == RUNTIME_ROLE:
            raise ValueError("Inspect the intended kickoff database as the owner")
        if not connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (RUNTIME_ROLE,)
        ).fetchone():
            raise ValueError("The runtime role is absent")
        defaults = connection.execute(
            "SELECT COALESCE(n.nspname, 'global'), d.defaclobjtype, "
            "x.privilege_type, d.defaclrole = (SELECT oid FROM pg_roles "
            "WHERE rolname = current_user) "
            "FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace "
            "CROSS JOIN LATERAL aclexplode(d.defaclacl) x "
            "JOIN pg_roles r ON r.oid = x.grantee "
            "WHERE r.rolname = %s AND (d.defaclnamespace = 0 OR n.nspname = 'public') "
            "ORDER BY 1, 2, 3",
            (RUNTIME_ROLE,),
        ).fetchall()
        tables = connection.execute(
            "SELECT c.relname, has_table_privilege(%s,c.oid,'SELECT'), "
            "has_table_privilege(%s,c.oid,'INSERT'), "
            "has_table_privilege(%s,c.oid,'UPDATE'), "
            "has_table_privilege(%s,c.oid,'DELETE'), "
            "has_table_privilege(%s,c.oid,'TRUNCATE') "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND c.relkind IN ('r','p') ORDER BY c.relname",
            (RUNTIME_ROLE,) * 5,
        ).fetchall()
    return {
        "result": "passed",
        "operation": "audit-access",
        "writes_performed": False,
        "scope": "ACL inventory only; not a privilege acceptance result",
        "default_grants": [
            {
                "schema": row[0],
                "object_type": row[1],
                "privilege": row[2],
                "grantor_is_current_owner": row[3],
            }
            for row in defaults
        ],
        "public_tables": [
            {
                "table": row[0],
                **dict(
                    zip(
                        ("select", "insert", "update", "delete", "truncate"),
                        row[1:],
                        strict=True,
                    )
                ),
            }
            for row in tables
        ],
    }


def revoke_bootstrap_defaults(connect: Connect, url: str) -> dict[str, Any]:
    """Remove the historical defaults only before any public app objects exist."""
    validate_url(url, bootstrap=True)
    with connect_database(connect, url) as connection:
        connection.execute("SET LOCAL statement_timeout = '10s'")
        # Serialize with #69 migrations; never race their first table creation.
        connection.execute("SELECT pg_advisory_xact_lock(3943, 3001)")
        identity = connection.execute(
            "SELECT current_database(), current_user"
        ).fetchone()
        if not identity or identity[0] != "kickoff" or identity[1] == RUNTIME_ROLE:
            raise ValueError("Use the kickoff migration owner")
        occupied = connection.execute(
            "SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S') LIMIT 1"
        ).fetchone()
        if occupied:
            raise ValueError(
                "Public objects exist; review per-object ACLs before repair"
            )
        unsupported = connection.execute(
            "SELECT 1 FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) x "
            "JOIN pg_roles r ON r.oid=x.grantee "
            "LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace "
            "WHERE r.rolname=%s AND (d.defaclnamespace=0 OR n.nspname='public') "
            "AND (d.defaclnamespace=0 OR d.defaclrole <> "
            "(SELECT oid FROM pg_roles WHERE rolname=current_user)) LIMIT 1",
            (RUNTIME_ROLE,),
        ).fetchone()
        if unsupported:
            raise ValueError("Another grantor/global default needs separate review")
        connection.execute(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM kickoff_runtime"
        )
        connection.execute(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "REVOKE USAGE, SELECT ON SEQUENCES FROM kickoff_runtime"
        )
    return {
        "result": "passed",
        "operation": "revoke-bootstrap-defaults",
        "writes_performed": True,
        "scope": "current owner legacy defaults only",
    }


def diagnose(connect: Connect, url: str, markers: list[str]) -> dict[str, Any]:
    """Read-only diagnosis; no new probe rows, privilege changes or cleanup."""
    validate_url(url, bootstrap=False)
    if any(not re.fullmatch(r"[0-9a-f]{32}", marker) for marker in markers):
        raise ValueError("Inspection markers must be 32 lowercase hex characters.")
    stage = "connect"
    try:
        with connect_database(connect, url) as connection:
            stage = "identity_query"
            connection.execute("SET TRANSACTION READ ONLY")
            checks: dict[str, bool]
            try:
                checks = check_identity(connection)
            except IdentityCheckError as error:
                checks = error.checks
            stage = "inspect_probe_markers"
            found = {}
            for marker in markers:
                row = connection.execute(
                    f"SELECT marker FROM {PROBE_TABLE} WHERE marker = %s", (marker,)
                ).fetchone()
                found[marker] = "present" if row else "absent"
        return {
            "result": "passed" if all(checks.values()) else "failed",
            "operation": "diagnose",
            "checks": checks,
            "probe_markers": found,
            "writes_performed": False,
        }
    except Exception as error:
        return {
            "result": "failed",
            "operation": "diagnose",
            "stage": stage,
            "sqlstate": safe_sqlstate(error),
            "writes_performed": False,
            "details": "withheld to protect credentials",
        }


def check(connect: Connect, url: str, *, persistence: bool) -> dict[str, str]:
    validate_url(url, bootstrap=False)
    marker = uuid4().hex
    try:
        with connect_database(connect, url) as connection:
            check_identity(connection)
            if persistence:
                connection.execute(
                    f"INSERT INTO {PROBE_TABLE} (marker) VALUES (%s)", (marker,)
                )
    except Exception:
        if persistence:
            print(
                json.dumps(
                    {"probe_marker": marker, "cleanup": "inspect before retrying"}
                )
            )
        raise
    result = {"result": "passed", "tls": "verified", "runtime_privileges": "limited"}
    if not persistence:
        return result
    # A second connection sees the committed row; this is not a service restart.
    try:
        with connect_database(connect, url) as connection:
            check_identity(connection)
            row = connection.execute(
                f"SELECT marker FROM {PROBE_TABLE} WHERE marker = %s", (marker,)
            ).fetchone()
            if row != (marker,):
                raise ValueError("Committed probe row was not visible after reconnect.")
            connection.execute(
                f"DELETE FROM {PROBE_TABLE} WHERE marker = %s", (marker,)
            )
        with connect_database(connect, url) as connection:
            check_identity(connection)
            if connection.execute(
                f"SELECT marker FROM {PROBE_TABLE} WHERE marker = %s", (marker,)
            ).fetchone():
                raise ValueError("Probe cleanup could not be confirmed.")
    except Exception:
        print(
            json.dumps({"probe_marker": marker, "cleanup": "inspect before retrying"})
        )
        raise
    result.update(persistence="passed after reconnect", cleanup="confirmed absent")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        choices=(
            "bootstrap",
            "check",
            "ca-check",
            "diagnose",
            "audit-access",
            "revoke-bootstrap-defaults",
        ),
    )
    parser.add_argument("--persistence", action="store_true")
    parser.add_argument("--inspect-marker", action="append", default=[])
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if args.apply != (args.operation == "revoke-bootstrap-defaults"):
        parser.error(
            "revoke-bootstrap-defaults requires --apply; other operations forbid it"
        )
    if args.operation != "check" and args.persistence:
        parser.error("--persistence is only valid with check")
    if args.inspect_marker and args.operation != "diagnose":
        parser.error("--inspect-marker is only valid with diagnose")
    try:
        if args.operation == "ca-check":
            print(json.dumps(check_ca()))
            return 0
        url = getpass.getpass("Paste connection URL (hidden): ")
        validate_url(
            url,
            bootstrap=args.operation
            in {"bootstrap", "audit-access", "revoke-bootstrap-defaults"},
        )
        driver = importlib.import_module("psycopg")
        if args.operation == "bootstrap":
            password = getpass.getpass(
                "New runtime password (32+ URL-safe characters): "
            )
            if password != getpass.getpass("Repeat runtime password: "):
                raise ValueError("Passwords do not match.")
            result = bootstrap(driver.connect, url, password, driver.sql)
        elif args.operation == "audit-access":
            result = audit_access(driver.connect, url)
        elif args.operation == "revoke-bootstrap-defaults":
            result = revoke_bootstrap_defaults(driver.connect, url)
        elif args.operation == "diagnose":
            result = diagnose(driver.connect, url, args.inspect_marker)
        else:
            result = check(driver.connect, url, persistence=args.persistence)
        print(json.dumps(result))
        return 0 if result["result"] == "passed" else 1
    except Exception, KeyboardInterrupt:
        # Driver errors can contain URLs, SQL password literals and credentials.
        print(
            json.dumps(
                {"result": "failed", "details": "withheld to protect credentials"}
            )
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
