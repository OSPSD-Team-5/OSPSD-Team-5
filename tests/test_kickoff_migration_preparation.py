import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts.prepare_kickoff_migrations import inspect, prepare
from scripts.run_kickoff_migrations import main, protected_url

IMAGE = "us-central1-docker.pkg.dev/test-project/kickoff/api@sha256:" + "a" * 64


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    (root / "migrations").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "migrations/001_auth.sql").write_bytes(b"CREATE TABLE fixture(id int);\n")
    (root / "migrations/001_auth_grants.sql").write_bytes(
        b"GRANT SELECT ON fixture TO kickoff_runtime;\n"
    )
    (root / "scripts/migrate_kickoff.py").write_text("# runner fixture\n")
    (root / "credentials.json").write_text("must never enter context")
    return root


def test_preparation_is_allowlisted_and_checksums_match(
    source: Path, tmp_path: Path
) -> None:
    output = tmp_path / "context"
    document = prepare(source, output, IMAGE)
    ddl = (source / "migrations/001_auth.sql").read_bytes()
    grant = (source / "migrations/001_auth_grants.sql").read_bytes()
    assert document["migration_pairs"] == {
        "001_auth.sql": hashlib.sha256(ddl + b"\x00" + grant).hexdigest()
    }
    assert not (output / "credentials.json").exists()
    dockerfile = (output / "Dockerfile").read_text()
    assert dockerfile.startswith(f"FROM {IMAGE}\n")
    assert "USER 10001:10001" in dockerfile
    assert "--execute" not in dockerfile
    with pytest.raises(FileExistsError):
        prepare(source, output, IMAGE)


@pytest.mark.parametrize(
    "failure", ["missing-grants", "orphan", "empty", "duplicate-version"]
)
def test_invalid_pairs_fail_before_output(
    source: Path, tmp_path: Path, failure: str
) -> None:
    if failure == "missing-grants":
        (source / "migrations/001_auth_grants.sql").unlink()
    elif failure == "orphan":
        (source / "migrations/002_orphan_grants.sql").write_text("fixture")
    elif failure == "empty":
        (source / "migrations/001_auth.sql").write_text("")
    else:
        (source / "migrations/001_other.sql").write_text("fixture")
        (source / "migrations/001_other_grants.sql").write_text("fixture")
    output = tmp_path / "context"
    with pytest.raises(ValueError):
        prepare(source, output, IMAGE)
    assert not output.exists()


def test_mutable_image_and_missing_source_rejected(
    source: Path, tmp_path: Path
) -> None:
    with pytest.raises(ValueError):
        prepare(source, tmp_path / "context", "image:latest")
    with pytest.raises(ValueError):
        inspect(tmp_path / "missing")


@pytest.fixture
def ca(monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(
        "scripts.run_kickoff_migrations.ssl.create_default_context",
        lambda **kwargs: None,
    )
    return Path("C:/migration-test/ca.pem")


def test_strict_tls_and_container_ca_replace_local_path(ca: Path) -> None:
    value = protected_url(
        "postgresql://owner:fixture@db.neon.tech/kickoff?sslrootcert=old.pem", ca
    )
    query = parse_qs(urlsplit(value).query)
    assert query["sslmode"] == ["verify-full"]
    assert query["channel_binding"] == ["require"]
    assert query["sslrootcert"] == [str(ca)]


@pytest.mark.parametrize(
    "value",
    [
        "postgresql://kickoff_runtime:fixture@db.neon.tech/kickoff",
        "postgresql://owner:fixture@db.neon.tech/production",
        "postgresql://owner:fixture@db.neon.tech/kickoff/other",
        "postgresql://owner:fixture@db-pooler.neon.tech/kickoff",
        "postgresql://owner:fixture@db.neon.tech/kickoff?sslmode=require",
        "postgresql://owner:fixture@db.neon.tech/kickoff?channel_binding=prefer",
        "postgresql://owner:fixture@db.neon.tech/kickoff?user=kickoff_runtime",
        "postgresql://owner:fixture@db.neon.tech/kickoff?sslmode=verify-full&sslmode=require",
    ],
)
def test_unsafe_connections_rejected(value: str, ca: Path) -> None:
    with pytest.raises(ValueError):
        protected_url(value, ca)


def test_invalid_ca_rejected(ca: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def invalid(**kwargs: object) -> None:
        raise OSError("invalid certificate fixture")

    monkeypatch.setattr(
        "scripts.run_kickoff_migrations.ssl.create_default_context", invalid
    )
    with pytest.raises(OSError):
        protected_url("postgresql://owner:fixture@db.neon.tech/kickoff", ca)


def test_no_execute_never_reads_secret_or_runs_migration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["migration"])
    monkeypatch.delenv("DATABASE_MIGRATION_URL", raising=False)
    assert main() == 1
    assert "--execute" in capsys.readouterr().out


def test_failed_guard_does_not_echo_secret(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], ca: Path
) -> None:
    monkeypatch.setattr("sys.argv", ["migration", "--execute"])
    monkeypatch.setenv("KICKOFF_DB_CA_FILE", str(ca))
    monkeypatch.setenv(
        "DATABASE_MIGRATION_URL",
        "postgresql://kickoff_runtime:secret-fixture@db.neon.tech/kickoff",
    )
    assert main() == 1
    assert "secret-fixture" not in capsys.readouterr().out


def test_guard_delegates_only_after_protecting_connection(
    monkeypatch: pytest.MonkeyPatch, ca: Path
) -> None:
    calls: list[str] = []
    monkeypatch.setattr("sys.argv", ["migration", "--execute"])
    monkeypatch.setenv("KICKOFF_DB_CA_FILE", str(ca))
    monkeypatch.setenv(
        "DATABASE_MIGRATION_URL", "postgresql://owner:fixture@db.neon.tech/kickoff"
    )

    def fake_runner(path: str, *, run_name: str) -> None:
        import os

        assert run_name == "__main__"
        query = parse_qs(urlsplit(os.environ["DATABASE_MIGRATION_URL"]).query)
        assert query["sslmode"] == ["verify-full"]
        assert query["channel_binding"] == ["require"]
        calls.append(path)

    monkeypatch.setattr("scripts.run_kickoff_migrations.runpy.run_path", fake_runner)
    assert main() == 0
    assert len(calls) == 1


def test_release_sql_bytes_do_not_depend_on_checkout_platform() -> None:
    root = Path(__file__).resolve().parents[1]
    assert "/migrations/*.sql text eol=lf" in (root / ".gitattributes").read_text()
    for migration in (root / "migrations").glob("*.sql"):
        assert b"\r" not in migration.read_bytes(), migration.name
