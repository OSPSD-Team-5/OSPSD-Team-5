"""Optional PostgreSQL integration check. Always creates its own socket-only cluster."""

import os
import subprocess
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

import psycopg
import pytest
from sqlalchemy import text

from app.kickoff_grants import get_connection, open_grant
from app.kickoff_providers import Provider, ReconnectRequired
from app.kickoff_sessions import SessionStore, get_session_store
from scripts import migrate_kickoff
from scripts.migrate_kickoff import migrate
from tests.kickoff_fixtures import GoogleStub, browser
from tests.test_kickoff_connections import ProviderTransport, start

pytestmark = pytest.mark.skipif(
    not os.getenv("KICKOFF_TEST_PG_BIN"),
    reason="opt-in: provide PostgreSQL binaries for a disposable local cluster",
)


@pytest.fixture
def cluster(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[], None]]:
    binaries = Path(os.environ["KICKOFF_TEST_PG_BIN"]).resolve()

    def pg(command: str, *args: str) -> None:
        subprocess.run(
            [str(binaries / command), *args],
            check=True,
            timeout=30,
            env={
                key: value
                for key, value in os.environ.items()
                if not key.startswith("PG")
            },
        )

    # Short private directory keeps the Unix socket below platform path limits.
    with TemporaryDirectory(prefix="kickoff-", dir="/tmp") as scratch:
        data = str(Path(scratch) / "data")
        pg(
            "initdb",
            "-D",
            data,
            "-U",
            "test_owner",
            "-A",
            "trust",
            "--encoding=UTF8",
            "--no-locale",
        )
        ctl = ("-D", data, "-l", str(Path(scratch) / "service.log"), "-w")
        pg("pg_ctl", *ctl, "-o", f"-h '' -k {scratch} -p 54501", "start")
        try:
            psql = (
                "-X",
                "-h",
                scratch,
                "-p",
                "54501",
                "-d",
                "postgres",
                "-U",
                "test_owner",
                "-v",
                "ON_ERROR_STOP=1",
            )
            pg("psql", *psql, "-c", "CREATE ROLE kickoff_runtime LOGIN")
            query = urlencode({"host": scratch, "port": "54501"})
            owner_url = "postgresql://test_owner@/postgres?" + query
            applied = migrate(owner_url)
            assert "006_kickoff_plans.sql" in applied
            assert "040_kickoff_agent_progress.sql" in applied
            assert migrate(owner_url) == []

            # Preserve fresh-install coverage, then test the actual deployed shape:
            # six recorded migrations including 040, followed only by 006.
            pg("psql", *psql, "-c", "CREATE DATABASE upgrade_fixture")
            upgrade_url = "postgresql://test_owner@/upgrade_fixture?" + query
            staged = Path(scratch) / "upgrade-migrations"
            staged.mkdir()
            migration_files = list(migrate_kickoff.MIGRATIONS.glob("*.sql"))
            for path in migration_files:
                if not path.name.startswith("006_"):
                    (staged / path.name).write_bytes(path.read_bytes())
            with monkeypatch.context() as source_patch:
                source_patch.setattr(migrate_kickoff, "MIGRATIONS", staged)
                previous = migrate(upgrade_url)
                assert "040_kickoff_agent_progress.sql" in previous
                assert "006_kickoff_plans.sql" not in previous
                for path in migration_files:
                    if path.name.startswith("006_"):
                        (staged / path.name).write_bytes(path.read_bytes())
                assert migrate(upgrade_url) == ["006_kickoff_plans.sql"]
                assert migrate(upgrade_url) == []
            with psycopg.connect(upgrade_url) as upgraded:
                assert upgraded.execute(
                    "SELECT has_table_privilege('kickoff_runtime','kickoff_accounts','DELETE')"
                ).fetchone() == (False,)
                assert upgraded.execute(
                    "SELECT has_column_privilege('kickoff_runtime','kickoff_plan_revisions','approved_session','UPDATE')"
                ).fetchone() == (True,)
            monkeypatch.setenv(
                "DATABASE_URL", "postgresql://kickoff_runtime@/postgres?" + query
            )
            yield lambda: pg("pg_ctl", *ctl, "-m", "fast", "restart")
        finally:
            pg("pg_ctl", *ctl, "-m", "fast", "stop")


@pytest.fixture
def store(cluster: Callable[[], None]) -> Iterator[SessionStore]:
    get_session_store.cache_clear()
    result = get_session_store()
    try:
        yield result
    finally:
        result.engine.dispose()
        get_session_store.cache_clear()


def test_postgres_restart_rotation_and_revocation(
    store: SessionStore,
    cluster: Callable[[], None],
    google: GoogleStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cryptography.fernet import Fernet

    from app import kickoff_providers

    wire = ProviderTransport()
    monkeypatch.setenv("KICKOFF_GRANT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("KICKOFF_PUBLIC_ORIGIN", "https://kickoff.test")
    monkeypatch.setenv("KICKOFF_DROPBOX_CLIENT_ID", "app-key")
    monkeypatch.setenv("KICKOFF_DROPBOX_CLIENT_SECRET", "app-secret")
    monkeypatch.setattr(kickoff_providers, "endpoint", wire)
    with store.engine.connect() as db:
        assert db.scalar(text("SELECT current_user")) == "kickoff_runtime"
        assert not db.scalar(
            text("SELECT has_schema_privilege(current_user,'public','CREATE')")
        )
        assert not db.scalar(
            text("SELECT has_table_privilege(current_user,'kickoff_accounts','DELETE')")
        )
    a, other = browser(), browser()
    csrf = google.login(a)
    google.login(other, "second")
    user = a.get("/api/auth/session").json()["user"]["id"]
    other_user = other.get("/api/auth/session").json()["user"]["id"]
    p = Provider.DROPBOX
    callback = a.get("/api/connections/dropbox/callback", params=start(a, p))
    assert "result=connected" in callback.headers["location"]
    run = a.post("/api/runs", headers={"X-CSRF-Token": csrf}).json()["run_id"]
    store.engine.dispose()
    cluster()
    assert a.get("/api/auth/session").json()["user"]["id"] == user
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: get_connection(store, user, p), range(2)))
    assert wire.renewals == 1 and results[0] == results[1]
    with store.engine.connect() as db:
        sealed = db.scalar(
            text("SELECT sealed_grant FROM kickoff_connections WHERE user_id=:user"),
            {"user": user},
        )
        assert open_grant(user, p, sealed).refresh == "rotated"
    with pytest.raises(ReconnectRequired):
        get_connection(store, other_user, p)
    closed = a.delete("/api/connections/dropbox", headers={"X-CSRF-Token": csrf})
    assert closed.json()["provider_revocation"] == "revoked"
    replay = browser()
    replay.headers["Cookie"] = "__session=" + a.cookies["__session"]
    assert replay.get("/api/auth/session").status_code == 200
    assert a.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert replay.get("/api/auth/session").status_code == 401
    assert other.get("/api/auth/session").status_code == 200
    with store.engine.connect() as db:
        assert not db.scalar(
            text("SELECT count(*) FROM kickoff_run_access WHERE run_id=:run"),
            {"run": run},
        )

    csrf = google.login(a)
    removed = a.post(
        "/api/auth/deletion-request",
        json={"confirm": "delete my account"},
        headers={"X-CSRF-Token": csrf},
    )
    assert removed.status_code == 202
    with store.engine.connect() as db:
        assert db.scalar(
            text("SELECT deletion_requested_at FROM kickoff_accounts WHERE id=:user"),
            {"user": user},
        )
    assert other.get("/api/auth/session").status_code == 200
