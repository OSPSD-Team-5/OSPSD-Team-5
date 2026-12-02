"""Secret initialization guards; all subprocesses and credential input are mocked."""

import json
import subprocess
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet

from scripts import configure_kickoff_secret as tool

URL = "postgresql://kickoff_runtime:test-password@ep-test-pooler.us-east-2.aws.neon.tech/kickoff"


def test_runtime_url_uses_linux_ca_and_preserves_strong_verification() -> None:
    value = tool.prepare_value(
        "DATABASE_URL", URL + "?sslrootcert=C%3A%2Fnon-ascii-path.pem"
    )
    query = parse_qs(urlsplit(value.decode()).query)
    assert query == {
        "sslrootcert": [tool.LINUX_CA],
        "sslmode": ["verify-full"],
        "channel_binding": ["require"],
    }
    assert "C:" not in value.decode()
    assert urlsplit(value.decode()).password == "test-password"


@pytest.mark.parametrize(
    "url",
    [
        URL.replace("kickoff_runtime", "neondb_owner"),
        URL.replace("-pooler", ""),
        URL.replace("/kickoff", "/neondb"),
        URL.replace(".neon.tech", ".example.com"),
        URL + "?sslmode=require",
        URL + "?channel_binding=prefer",
        URL + "?user=neondb_owner",
        URL + "?sslmode=verify-full&sslmode=verify-full",
        URL + "?connect_timeout=0",
        URL + "#fragment",
    ],
)
def test_owner_weak_tls_or_unsupported_url_is_rejected(url: str) -> None:
    with pytest.raises(ValueError):
        tool.prepare_value("DATABASE_URL", url)


@pytest.mark.parametrize(
    "name,value",
    [
        ("KICKOFF_GRANT_KEY", "invalid-key"),
        ("DATABASE_MIGRATION_URL", URL),
        ("KICKOFF_GOOGLE_CLIENT_SECRET", "token\nvalue"),
        ("KICKOFF_GOOGLE_CLIENT_SECRET", '"quoted"'),
        ("KICKOFF_GOOGLE_CLIENT_SECRET", " leading-space"),
    ],
)
def test_invalid_secret_is_rejected_before_upload(name: str, value: str) -> None:
    with pytest.raises(ValueError):
        tool.prepare_value(name, value)


def test_valid_existing_grant_key_is_preserved_exactly() -> None:
    value = Fernet.generate_key()
    assert tool.prepare_value("KICKOFF_GRANT_KEY", value.decode()) == value


def test_existing_version_history_blocks_prompt_and_rotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def metadata(args: list[str], *, value: bytes | None = None) -> object:
        assert args[:3] == ["secrets", "versions", "list"] and value is None
        return [{"state": "DESTROYED"}]

    def no_prompt(prompt: str) -> str:
        pytest.fail("An existing secret must not prompt for new material")

    monkeypatch.setattr(tool, "call_gcloud", metadata)
    monkeypatch.setattr("getpass.getpass", no_prompt)
    with pytest.raises(ValueError, match="version history"):
        tool.initialize("KICKOFF_GRANT_KEY", upload=True)


def test_preflight_never_prompts_or_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def metadata(args: list[str], *, value: bytes | None = None) -> object:
        calls.append(args)
        assert value is None
        return []

    def no_prompt(prompt: str) -> str:
        pytest.fail("Preflight must not read credentials")

    monkeypatch.setattr(tool, "call_gcloud", metadata)
    monkeypatch.setattr("getpass.getpass", no_prompt)
    report = tool.initialize("DATABASE_URL", upload=False)
    assert report["writes_performed"] is False and len(calls) == 1


def test_upload_uses_stdin_and_reports_only_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], bytes | None]] = []
    target = tool.secret_id("KICKOFF_GOOGLE_CLIENT_SECRET")

    def invoke(args: list[str], *, value: bytes | None = None) -> object:
        calls.append((args, value))
        return (
            []
            if len(calls) == 1
            else {
                "state": "ENABLED",
                "name": f"projects/443712114053/secrets/{target}/versions/1",
            }
        )

    monkeypatch.setattr(tool, "call_gcloud", invoke)
    monkeypatch.setattr("getpass.getpass", lambda prompt: "test-only-secret")
    report = tool.initialize("KICKOFF_GOOGLE_CLIENT_SECRET", upload=True)
    assert calls[1][1] == b"test-only-secret"
    assert "--data-file=-" in calls[1][0]
    assert "test-only-secret" not in json.dumps(calls[1][0])
    assert "test-only-secret" not in json.dumps(report)
    assert report["version"] == "1"


def test_gcloud_errors_are_withheld(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "gcloud")

    def failed(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert kwargs["input"] == b"secret-data"
        return subprocess.CompletedProcess(["gcloud"], 1, b"", b"secret-data")

    monkeypatch.setattr("subprocess.run", failed)
    with pytest.raises(ValueError) as error:
        tool.call_gcloud(["secrets", "versions", "add"], value=b"secret-data")
    assert "secret-data" not in str(error.value)


@pytest.mark.parametrize(
    "query,failed_check",
    [
        ("?sslmode=require", "verify_full"),
        ("?channel_binding=prefer", "channel_binding_required"),
        ("?connect_timeout=10", "connect_timeout_supported"),
        ("?options=private-query-value", "supported_options"),
    ],
)
def test_diagnostics_explain_rejection_without_values(
    query: str, failed_check: str
) -> None:
    report = tool.diagnose_value("DATABASE_URL", URL + query)
    assert report["result"] == "failed"
    checks = report["checks"]
    assert isinstance(checks, dict) and checks[failed_check] is False
    assert report["writes_performed"] is False and report["cloud_contacted"] is False
    assert "test-password" not in json.dumps(report)
    assert "private-query-value" not in json.dumps(report)


def test_diagnostics_do_not_reject_replaced_windows_ca() -> None:
    report = tool.diagnose_value(
        "DATABASE_URL", URL + "?sslrootcert=C%3A%2Fexample.pem"
    )
    assert report["result"] == "passed"
