import json
import subprocess
import sys
from pathlib import Path

import pytest

CONFIG = Path(__file__).resolve().parents[1] / "cloudbuild/kickoff-images.json"


@pytest.mark.parametrize(
    "commit,accepted",
    [("a" * 40, True), ("main", False), ("a" * 7, False), ("--upload-pack=bad", False)],
)
def test_remote_build_rejects_unpinned_source_before_git(
    commit: str, accepted: bool
) -> None:
    config = json.loads(CONFIG.read_text())
    step = config["steps"][0]
    assert step["id"] == "validate-commit"
    result = subprocess.run(
        [sys.executable, "-c", step["args"][1], commit], capture_output=True, timeout=10
    )
    assert (result.returncode == 0) is accepted


def test_remote_build_cannot_access_runtime_secrets_or_deploy() -> None:
    config = json.loads(CONFIG.read_text())
    assert config["serviceAccount"].endswith(
        "/team5-build-verify@ospsd-team5.iam.gserviceaccount.com"
    )
    assert "availableSecrets" not in config and "secrets" not in config
    assert config["options"]["logging"] == "CLOUD_LOGGING_ONLY"
    assert len(config["images"]) == 3
    assert all("${_COMMIT_SHA}" in image for image in config["images"])
    commands = [step.get("args", []) for step in config["steps"]]
    assert not any(
        "--execute" in command or "deploy" in command for command in commands
    )
    targets = [
        command[command.index("--target") + 1]
        for command in commands
        if "--target" in command
    ]
    assert targets == ["api", "agent"]
