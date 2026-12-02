"""Opt-in ACL regression on a disposable local DB; no Neon or TLS acceptance."""

import os
import secrets
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from scripts import migrate_kickoff
from scripts import postgres_environment as ops

pytestmark = pytest.mark.skipif(
    os.getenv("KICKOFF_TEST_DOCKER_POSTGRES") != "1",
    reason="opt-in: starts/removes a disposable localhost PostgreSQL container",
)


def test_bootstrap_repair_and_migrations_preserve_account_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name = "kickoff-acl-test-" + uuid4().hex[:12]
    password = secrets.token_urlsafe(32)
    env = {**os.environ, "POSTGRES_PASSWORD": password}

    def docker(*args: str) -> str:
        return subprocess.check_output(
            ["docker", *args], env=env, text=True, stderr=subprocess.STDOUT, timeout=60
        ).strip()

    real_connect = psycopg.connect
    try:
        docker(
            "run",
            "--detach",
            "--name",
            name,
            "--publish",
            "127.0.0.1::5432",
            "--env",
            "POSTGRES_PASSWORD",
            "--env",
            "POSTGRES_USER=owner",
            "--env",
            "POSTGRES_DB=kickoff",
            "postgres:16-alpine",
        )
        binding = docker("port", name, "5432/tcp")
        assert binding.startswith("127.0.0.1:")
        port = int(binding.rsplit(":", 1)[1])
        local = f"postgresql://owner:{password}@127.0.0.1:{port}/kickoff"
        for attempt in range(60):
            try:
                with real_connect(local, connect_timeout=1):
                    break
            except psycopg.OperationalError:
                if attempt == 59:
                    raise
                time.sleep(0.25)

        # Only this private test server bypasses Neon/TLS connection setup.
        monkeypatch.setattr(ops, "connect_database", lambda *_: real_connect(local))
        owner = "postgresql://owner:fixture@ep-test.neon.tech/kickoff"
        runtime_password = secrets.token_urlsafe(32)
        ops.bootstrap(real_connect, owner, runtime_password, psycopg.sql)
        clean = ops.audit_access(real_connect, owner)
        assert clean["default_grants"] == []

        # Reproduce the historical bootstrap and prove the narrow repair works.
        with real_connect(local) as db:
            db.execute(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO kickoff_runtime"
            )
            db.execute(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO kickoff_runtime"
            )
        assert len(ops.audit_access(real_connect, owner)["default_grants"]) == 6
        assert ops.revoke_bootstrap_defaults(real_connect, owner)["result"] == "passed"
        assert ops.audit_access(real_connect, owner)["default_grants"] == []

        def local_migration(url: str, **kwargs: object) -> psycopg.Connection:
            # PostgreSQL in this fixture is loopback-only and intentionally has no TLS.
            return real_connect(url, sslmode="disable")

        monkeypatch.setattr("scripts.migrate_kickoff.psycopg.connect", local_migration)
        applied = migrate_kickoff.migrate(local)
        expected = [
            p
            for p in (Path(__file__).resolve().parents[1] / "migrations").glob("*.sql")
            if not p.stem.endswith("_grants")
        ]
        assert len(applied) == len(expected) > 0
        assert migrate_kickoff.migrate(local) == []
        with real_connect(local) as db:
            assert db.execute(
                "SELECT has_table_privilege('kickoff_runtime', 'kickoff_accounts', 'DELETE')"
            ).fetchone() == (False,)
            assert db.execute(
                "SELECT has_column_privilege('kickoff_runtime', 'kickoff_accounts', 'deletion_requested_at', 'UPDATE')"
            ).fetchone() == (True,)
            db.execute("CREATE TABLE public.future_acl_probe(id int)")
            assert db.execute(
                "SELECT has_table_privilege('kickoff_runtime', 'public.future_acl_probe', 'SELECT')"
            ).fetchone() == (False,)
        runtime = local.replace(
            f"owner:{password}", f"kickoff_runtime:{runtime_password}"
        )
        with real_connect(runtime) as db:
            db.execute("INSERT INTO track5_ops.persistence_probe VALUES ('fixture')")
            db.execute(
                "DELETE FROM track5_ops.persistence_probe WHERE marker='fixture'"
            )
        with (
            real_connect(runtime) as db,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            db.execute("DELETE FROM public.kickoff_accounts")
        with pytest.raises(ValueError, match="Public objects exist"):
            ops.revoke_bootstrap_defaults(real_connect, owner)
    finally:
        # Only the UUID-named test container created by this invocation is removed.
        subprocess.run(
            ["docker", "rm", "--force", "--volumes", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
