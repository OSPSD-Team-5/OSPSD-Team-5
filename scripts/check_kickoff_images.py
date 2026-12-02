"""Opt-in local image smoke for an isolated CI runner; never publish or migrate."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.prepare_kickoff_migrations import inspect, migration_dockerfile

ROOT = Path(__file__).resolve().parents[1]
API = "kickoff-api-ci:local"
MIGRATION = "kickoff-migration-ci:local"
AGENT = "kickoff-agent-ci:local"
API_SMOKE = """
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as client:
    assert client.get('/health').status_code == 200
    assert client.get('/ready').status_code == 204
    response = client.get('/api/auth/session')
    assert response.status_code == 401
    assert response.headers['cache-control'] == 'private, no-store'
    assert client.post('/workflows/scheduled-issues', json={}).status_code == 404
    assert client.get('/docs').status_code == 404
"""
AGENT_SMOKE = """
from fastapi.testclient import TestClient
from agent.main import app
with TestClient(app) as client:
    assert client.get('/health').status_code == 200
    assert client.get('/ready').status_code == 204
    response = client.get('/agent/runs/00000000-0000-0000-0000-000000000001')
    assert response.status_code == 401
    assert response.headers['cache-control'] == 'private, no-store'
"""


def docker(root: Path, *args: str, expected: int = 0) -> str:
    result = subprocess.run(
        ["docker", *args], cwd=root, text=True, capture_output=True, timeout=900
    )
    print(result.stdout, end="")
    print(result.stderr, end="")
    if result.returncode != expected:
        raise ValueError("Image check failed")
    return result.stdout


def check_images(root: Path) -> dict[str, object]:
    payload, pairs = inspect(root)
    has_agent = (root / "agent/main.py").is_file()
    target = ["--target", "api"] if has_agent else []
    docker(root, "build", *target, "--tag", API, ".")
    docker(
        root,
        "run",
        "--rm",
        "--network",
        "none",
        "--env",
        "CALENDAR_MODE=kickoff",
        "--env",
        "K_SERVICE=team5-kickoff-api-verify",
        "--entrypoint",
        "python",
        API,
        "-c",
        API_SMOKE,
    )
    with TemporaryDirectory(prefix="kickoff-migration-ci-") as scratch:
        context = Path(scratch)
        for name, content in payload.items():
            path = context / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
        (context / "Dockerfile").write_text(migration_dockerfile(API), encoding="utf-8")
        docker(root, "build", "--tag", MIGRATION, str(context))
    docker(
        root,
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "python",
        MIGRATION,
        "-c",
        "import psycopg, certifi; from pathlib import Path; "
        "assert Path('/service/scripts/migrate_kickoff.py').is_file(); "
        "assert list(Path('/service/migrations').glob('*.sql'))",
    )
    blocked = docker(root, "run", "--rm", "--network", "none", MIGRATION, expected=1)
    if "explicit --execute is required" not in blocked:
        raise ValueError("Migration did not stop at the expected guard")
    report: dict[str, object] = {
        "api": "passed",
        "migration": "passed",
        "migration_pairs": pairs,
        "agent": "pending: source not in this checkout",
        "scope": "isolated local images only; not deployed or release-verified",
    }
    if has_agent:
        docker(root, "build", "--target", "agent", "--tag", AGENT, ".")
        docker(
            root,
            "run",
            "--rm",
            "--network",
            "none",
            "--env",
            "KICKOFF_MODEL_BACKEND=scripted",
            "--env",
            "KICKOFF_API_BASE_URL=https://api.example.invalid",
            "--env",
            "KICKOFF_API_AUDIENCE=https://api.example.invalid",
            "--entrypoint",
            "python",
            AGENT,
            "-c",
            AGENT_SMOKE,
        )
        report["agent"] = "passed"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.execute:
        print("Image checks blocked: explicit --execute is required.")
        return 1
    try:
        report = check_images(ROOT)
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
        return 0
    except ValueError, OSError, subprocess.SubprocessError:
        print("Image checks failed; no release verification is claimed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
