"""Validate M2 artifact references offline; never deploy or mark a release verified."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SHA = r"^[0-9a-f]{64}$"
COMMIT = r"^[0-9a-f]{40}$"
IMAGE = r"^[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9-]+/[a-z0-9/_-]+@sha256:[0-9a-f]{64}$"
SECRET = r"^projects/[a-z0-9-]+/secrets/[A-Za-z0-9_-]+/versions/[1-9][0-9]*$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Service(StrictModel):
    image: str | None = Field(default=None, pattern=IMAGE)
    config_sha256: str | None = Field(default=None, pattern=SHA)
    # References only: never populate this map from decrypted environment values.
    secrets: dict[str, str] = Field(default_factory=dict)


class Web(StrictModel):
    artifact_sha256: str | None = Field(default=None, pattern=SHA)
    routing_sha256: str | None = Field(default=None, pattern=SHA)


class Migration(StrictModel):
    revision: str | None = None
    compatibility: Literal["pending", "reviewed"] = "pending"
    recovery_notes: str | None = None


class Model(StrictModel):
    backend: Literal["scripted", "provider"]
    name: str | None = None
    prompt_sha256: str | None = Field(default=None, pattern=SHA)


class Manifest(StrictModel):
    schema_version: Literal[1]
    milestone: Literal["hw3-milestone-2"]
    status: Literal["draft", "candidate"]
    commit: str | None = Field(default=None, pattern=COMMIT)
    api: Service
    agent: Service
    web: Web
    migration: Migration
    model: Model


def check(document: object, *, require_resolved: bool = False) -> list[str]:
    manifest = Manifest.model_validate(document)
    for service in (manifest.api, manifest.agent):
        if any(
            not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or not re.fullmatch(SECRET, value)
            for key, value in service.secrets.items()
        ):
            raise ValueError(
                "Secret mappings must contain names and numeric version references"
            )
    missing: list[str] = []
    required = {
        "commit": manifest.commit,
        "api.image": manifest.api.image,
        "api.config_sha256": manifest.api.config_sha256,
        "agent.image": manifest.agent.image,
        "agent.config_sha256": manifest.agent.config_sha256,
        "web.artifact_sha256": manifest.web.artifact_sha256,
        "web.routing_sha256": manifest.web.routing_sha256,
        "migration.revision": manifest.migration.revision,
        "migration.recovery_notes": manifest.migration.recovery_notes,
        "model.prompt_sha256": manifest.model.prompt_sha256,
    }
    missing.extend(
        key for key, value in required.items() if not value or not value.strip()
    )
    if manifest.model.backend == "provider" and not (
        manifest.model.name and manifest.model.name.strip()
    ):
        missing.append("model.name")
    if manifest.migration.compatibility != "reviewed":
        missing.append("migration.compatibility")
    if (require_resolved or manifest.status == "candidate") and missing:
        raise ValueError("Unresolved references: " + ", ".join(missing))
    return missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--require-resolved", action="store_true")
    args = parser.parse_args()
    try:
        unresolved = check(
            json.loads(args.manifest.read_text(encoding="utf-8")),
            require_resolved=args.require_resolved,
        )
    except ValueError, ValidationError, OSError:
        # Do not echo invalid input: it may contain an accidentally pasted secret.
        print(
            json.dumps(
                {"result": "failed", "details": "Invalid or unresolved manifest"}
            )
        )
        return 1
    print(
        json.dumps(
            {
                "result": "passed",
                "unresolved": unresolved,
                "scope": "offline references only",
                "verified": False,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
