"""CA path regressions without PostgreSQL, real credentials or network access."""

import getpass
import importlib
import json
import ssl
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import postgres_environment as tool


@pytest.fixture
def staged_ca(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Mock]:
    source = tmp_path / "한글" / "cacert.pem"
    source.parent.mkdir()
    source.write_bytes(b"synthetic CA bytes")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    original_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: (
            SimpleNamespace(where=lambda: str(source))
            if name == "certifi"
            else original_import(name)
        ),
    )
    # Relative ASCII paths keep the fake OS branch portable even in Unicode temp dirs.
    monkeypatch.setattr(tool, "windows_ca_base", lambda: Path("."))
    create = Mock(side_effect=lambda path: path.mkdir())
    monkeypatch.setattr(tool, "create_private_windows_directory", create)
    return source, create


def test_unicode_ca_is_copied_before_use_and_removed_after(
    staged_ca: tuple[Path, Mock],
) -> None:
    source, create = staged_ca
    with tool.ca_bundle_path() as target:
        create.assert_called_once_with(target.parent)
        assert str(target).isascii()
        assert target.read_bytes() == source.read_bytes()
        assert source.exists()
    assert not target.exists() and not target.parent.exists()
    assert source.exists()


def test_ca_lives_through_handshake_and_strict_tls_is_preserved(
    staged_ca: tuple[Path, Mock],
) -> None:
    seen: list[Path] = []

    def connect(url: str, **kwargs: object) -> object:
        assert url == "PRIVATE URL"
        assert kwargs["sslmode"] == "verify-full"
        assert kwargs["channel_binding"] == "require"
        path = Path(str(kwargs["sslrootcert"]))
        assert path.is_file() and str(path).isascii()
        seen.append(path)
        return object()

    tool.connect_database(connect, "PRIVATE URL")
    assert len(seen) == 1 and not seen[0].exists()


def test_failed_handshake_cleans_ca_without_retry(staged_ca: tuple[Path, Mock]) -> None:
    connect = Mock(side_effect=RuntimeError("synthetic handshake failure"))
    with pytest.raises(RuntimeError):
        tool.connect_database(connect, "PRIVATE URL")
    connect.assert_called_once()
    path = Path(connect.call_args.kwargs["sslrootcert"])
    assert not path.exists() and not path.parent.exists()


def test_acl_creation_failure_never_connects_or_uses_weaker_tls(
    staged_ca: tuple[Path, Mock],
) -> None:
    staged_ca[1].side_effect = PermissionError("cannot protect directory")
    connect = Mock()
    with pytest.raises(PermissionError):
        tool.connect_database(connect, "PRIVATE URL")
    connect.assert_not_called()


def test_existing_ca_target_is_not_overwritten(
    staged_ca: tuple[Path, Mock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def create_with_existing_file(path: Path) -> None:
        path.mkdir()
        (path / "cacert.pem").write_bytes(b"unexpected file")

    staged_ca[1].side_effect = create_with_existing_file
    with pytest.raises(FileExistsError):
        with tool.ca_bundle_path():
            pytest.fail("Unexpected target was accepted")
    remaining = list(Path(".").glob("team5-kickoff-ca-*/cacert.pem"))
    assert len(remaining) == 1
    assert remaining[0].read_bytes() == b"unexpected file"


def test_non_windows_keeps_unicode_source(
    staged_ca: tuple[Path, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, create = staged_ca
    monkeypatch.setattr(sys, "platform", "linux")
    with tool.ca_bundle_path() as path:
        assert path == source
    create.assert_not_called()
    assert source.exists()


def test_ca_check_never_requests_credentials_or_imports_driver(
    staged_ca: tuple[Path, Mock],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prompt = Mock(side_effect=AssertionError("No credentials needed"))
    monkeypatch.setattr(getpass, "getpass", prompt)
    load = Mock()
    monkeypatch.setattr(ssl, "create_default_context", load)
    assert tool.main(["ca-check"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ca_path_ascii"] and result["ca_bundle_loadable"]
    assert result["database_contacted"] is False
    prompt.assert_not_called()
    load.assert_called_once()


def test_non_ascii_programdata_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "한글"
    base.mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(base))
    with pytest.raises(ValueError, match="ASCII ProgramData"):
        tool.windows_ca_base()
