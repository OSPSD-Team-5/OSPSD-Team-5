"""Offline preparation checks; these do not prove Firebase or browser behavior."""

import json
from pathlib import Path

import pytest

from scripts.prepare_hosting import inspect_assets, prepare


@pytest.fixture
def built(tmp_path: Path) -> Path:
    public = tmp_path / "web" / "dist"
    public.mkdir(parents=True)
    (public / "index.html").write_text("<html>UI fixture</html>", encoding="utf-8")
    return tmp_path


def test_missing_build_is_blocked(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Build web/dist"):
        inspect_assets(tmp_path)


@pytest.mark.parametrize(
    "asset",
    [
        "api",
        "api/data.json",
        "agent/index.html",
        "__/auth",
        ".env",
        "assets/.env.local",
        "token.json",
        "credentials.json",
        "assets/private.key",
    ],
)
def test_unsafe_artifact_is_rejected(built: Path, asset: str) -> None:
    path = built / "web" / "dist" / asset
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("fixture", encoding="utf-8")
    with pytest.raises(ValueError):
        prepare(
            built,
            "kickoff-api",
            "kickoff-agent",
            contract_confirmed=True,
            hosting_site="kickoff-test-site",
        )
    assert not (built / "firebase.kickoff.local.json").exists()


def test_confirmation_required(built: Path) -> None:
    with pytest.raises(ValueError, match="Confirm cookie"):
        prepare(built, "kickoff-api", "kickoff-agent", contract_confirmed=False)
    assert not (built / "firebase.kickoff.local.json").exists()


@pytest.mark.parametrize(
    "api,agent",
    [
        ("", "agent"),
        ("UPPER", "agent"),
        ("https://api.example", "agent"),
        ("same", "same"),
    ],
)
def test_invalid_backends_rejected(built: Path, api: str, agent: str) -> None:
    with pytest.raises(ValueError):
        prepare(
            built, api, agent, contract_confirmed=True, hosting_site="kickoff-test-site"
        )


def test_routes_precede_spa_and_overwrite_is_refused(built: Path) -> None:
    output = prepare(
        built,
        "kickoff-api",
        "kickoff-agent",
        contract_confirmed=True,
        hosting_site="kickoff-test-site",
    )
    config = json.loads(output.read_text(encoding="utf-8"))["hosting"]
    assert config["public"] == "web/dist"
    assert config["site"] == "kickoff-test-site"
    assert [rule["source"] for rule in config["rewrites"]] == [
        "/api{,/**}",
        "/agent{,/**}",
        "**",
    ]
    assert config["rewrites"][0]["run"]["pinTag"] is True
    assert config["rewrites"][1]["run"]["serviceId"] == "kickoff-agent"
    before = output.read_bytes()
    with pytest.raises(FileExistsError):
        prepare(
            built,
            "other-api",
            "other-agent",
            contract_confirmed=True,
            hosting_site="kickoff-test-site",
        )
    assert output.read_bytes() == before


@pytest.mark.parametrize("site", [None, "../other", "UPPER", "https://site.web.app"])
def test_missing_or_invalid_site_is_rejected(built: Path, site: str | None) -> None:
    with pytest.raises(ValueError, match="site ID"):
        prepare(
            built,
            "kickoff-api",
            "kickoff-agent",
            contract_confirmed=True,
            hosting_site=site,
        )
    assert not (built / "firebase.kickoff.local.json").exists()
