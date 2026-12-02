from pathlib import Path

import pytest

from scripts import check_kickoff_images as images
from scripts.prepare_kickoff_migrations import prepare


def test_no_execution_flag_never_contacts_docker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.argv", ["check-images"])

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("Docker must not run")

    monkeypatch.setattr(images, "check_images", forbidden)
    assert images.main() == 1


@pytest.mark.parametrize("agent", [False, True])
def test_scoped_smoke_has_no_publish_migration_or_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent: bool
) -> None:
    if agent:
        (tmp_path / "agent").mkdir()
        (tmp_path / "agent/main.py").write_text("fixture")
    monkeypatch.setattr(
        images, "inspect", lambda _: ({"scripts/fixture.py": b"fixture"}, {})
    )
    calls: list[tuple[str, ...]] = []

    def fake_docker(root: Path, *args: str, expected: int = 0) -> str:
        calls.append(args)
        return "explicit --execute is required" if expected == 1 else ""

    monkeypatch.setattr(images, "docker", fake_docker)
    report = images.check_images(tmp_path)
    assert report["api"] == report["migration"] == "passed"
    assert report["agent"] == (
        "passed" if agent else "pending: source not in this checkout"
    )
    for call in calls:
        assert call[0] in {"build", "run"}
        assert "--execute" not in call
        if call[0] == "run":
            assert call[call.index("--network") + 1] == "none"
    assert not any("DATABASE_" in argument for call in calls for argument in call)


def test_production_preparation_still_rejects_ci_tag(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="immutable"):
        prepare(tmp_path, tmp_path / "output", "kickoff-api-ci:local")
