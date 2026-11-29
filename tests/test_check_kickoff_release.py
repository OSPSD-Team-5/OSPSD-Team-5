import json
from pathlib import Path
from typing import Any

import pytest

from scripts.check_kickoff_release import check, main
from scripts.deploy_release import TRUSTED_BRANCHES

ROOT = Path(__file__).resolve().parents[1]


def draft() -> dict[str, Any]:
    return json.loads((ROOT / "infra/kickoff-release.example.json").read_text())  # type: ignore[no-any-return]


def resolved() -> dict[str, Any]:
    value = draft()
    value.update(status="candidate", commit="a" * 40)
    for service in ("api", "agent"):
        value[service].update(
            image=f"us-central1-docker.pkg.dev/test-project/kickoff/{service}@sha256:"
            + "b" * 64,
            config_sha256="c" * 64,
        )
    value["web"].update(artifact_sha256="d" * 64, routing_sha256="e" * 64)
    value["migration"].update(
        revision="001",
        compatibility="reviewed",
        recovery_notes="docs/recovery-for-001.md",
    )
    value["model"]["prompt_sha256"] = "f" * 64
    return value


def test_draft_is_valid_but_not_resolved() -> None:
    assert "api.image" in check(draft())
    with pytest.raises(ValueError):
        check(draft(), require_resolved=True)


def test_resolved_candidate_references() -> None:
    assert check(resolved(), require_resolved=True) == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("image", "image:latest"),
        ("config_sha256", "short"),
        ("secrets", {"DB_URL": "postgres://password"}),
        ("secrets", {"DB_URL": "projects/test/secrets/db/versions/latest"}),
    ],
)
def test_mutable_or_secret_values_rejected(field: str, value: object) -> None:
    document = resolved()
    document["api"][field] = value
    with pytest.raises(ValueError):
        check(document)


def test_numeric_secret_reference_allowed() -> None:
    document = resolved()
    document["api"]["secrets"] = {
        "DATABASE_URL": "projects/test-project/secrets/db/versions/2"
    }
    assert check(document) == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("verified", True),
        ("password", "fixture"),
        ("status", "verified"),
        ("milestone", "hw3-milestone-1"),
    ],
)
def test_cannot_claim_verification_or_use_m1(field: str, value: object) -> None:
    document = resolved()
    document[field] = value
    with pytest.raises(ValueError):
        check(document)


def test_candidate_requires_reviewed_migration_and_model_name() -> None:
    document = resolved()
    document["migration"]["compatibility"] = "pending"
    with pytest.raises(ValueError, match="migration.compatibility"):
        check(document)
    document = resolved()
    document["model"].update(backend="provider", name=None)
    with pytest.raises(ValueError, match="model.name"):
        check(document)


def test_m2_is_not_admitted_to_legacy_deployer() -> None:
    assert "hw3/milestone-1" in TRUSTED_BRANCHES
    assert "hw3/milestone-2" not in TRUSTED_BRANCHES


def test_cli_does_not_echo_invalid_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    document = resolved()
    document["api"]["secrets"] = {"DATABASE_URL": "postgres://private-fixture-value"}
    source = tmp_path / "manifest.json"
    source.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["check", str(source)])
    assert main() == 1
    output = capsys.readouterr().out
    assert "private-fixture-value" not in output
    assert json.loads(output)["result"] == "failed"
