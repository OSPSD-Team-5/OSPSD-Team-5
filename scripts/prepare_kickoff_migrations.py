"""Inspect migration pairs or prepare an allowlisted build context, fully offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = r"[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9-]+/[a-z0-9/_-]+@sha256:[0-9a-f]{64}"


def migration_dockerfile(api_image: str) -> str:
    """Share packaging with CI; the one local tag is never a release reference."""
    if not re.fullmatch(IMAGE, api_image) and api_image != "kickoff-api-ci:local":
        raise ValueError("Unsupported migration base image")
    return (
        f"FROM {api_image}\nWORKDIR /service\n"
        "COPY --chown=10001:10001 scripts/ scripts/\n"
        "COPY --chown=10001:10001 migrations/ migrations/\n"
        "USER 10001:10001\n"
        'ENTRYPOINT ["python", "/service/scripts/run_kickoff_migrations.py"]\n'
        "CMD []\n"
    )


def inspect(source: Path) -> tuple[dict[str, bytes], dict[str, str]]:
    source = source.resolve()
    directory = source / "migrations"
    if directory.is_symlink() or directory.is_junction():
        raise ValueError("Linked migration sources are not permitted")
    paths = sorted(directory.glob("*.sql"))
    schemas = [p for p in paths if not p.stem.endswith("_grants")]
    if not schemas:
        raise ValueError(
            "No migration pairs found; integrate the reviewed source first"
        )
    payload: dict[str, bytes] = {}
    pairs: dict[str, str] = {}
    numbers: set[str] = set()
    for schema in schemas:
        match = re.fullmatch(r"([0-9]{3})_[a-z0-9_]+", schema.stem)
        if not match or match[1] in numbers:
            raise ValueError("Migration names need unique three-digit versions")
        numbers.add(match[1])
        grants = schema.with_name(schema.stem + "_grants.sql")
        for path in (schema, grants):
            if path.is_symlink() or not path.is_file():
                raise ValueError("Missing or linked migration pair")
            data = path.read_bytes()
            if not data.strip():
                raise ValueError("Empty migration source")
            payload[f"migrations/{path.name}"] = data
        pairs[schema.name] = hashlib.sha256(
            payload[f"migrations/{schema.name}"]
            + b"\x00"
            + payload[f"migrations/{grants.name}"]
        ).hexdigest()
    if {p.name for p in paths} != {Path(name).name for name in payload}:
        raise ValueError("Unpaired grants found")
    runner = source / "scripts" / "migrate_kickoff.py"
    if (
        runner.is_symlink()
        or not runner.is_file()
        or not runner.resolve().is_relative_to(source)
    ):
        raise ValueError("Missing or linked migration runner")
    payload["scripts/migrate_kickoff.py"] = runner.read_bytes()
    if not payload["scripts/migrate_kickoff.py"].strip():
        raise ValueError("Empty migration runner")
    payload["scripts/run_kickoff_migrations.py"] = (
        ROOT / "scripts" / "run_kickoff_migrations.py"
    ).read_bytes()
    return payload, pairs


def prepare(source: Path, output: Path, api_image: str) -> dict[str, object]:
    if not re.fullmatch(IMAGE, api_image):
        raise ValueError(
            "Use the reviewed API image's immutable Artifact Registry digest"
        )
    payload, pairs = inspect(source)
    document: dict[str, object] = {
        "scope": "offline build context only; not verified or executed",
        "api_image": api_image,
        "migration_pairs": pairs,
        "files_sha256": {
            name: hashlib.sha256(data).hexdigest() for name, data in payload.items()
        },
    }
    # A dedicated context prevents credentials in the checkout entering the build.
    output.mkdir(parents=True, exist_ok=False)
    for name, data in payload.items():
        target = output / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
    (output / "Dockerfile").write_text(
        migration_dockerfile(api_image),
        encoding="utf-8",
    )
    (output / "migration-context.json").write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8"
    )
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--api-image")
    args = parser.parse_args()
    try:
        if args.output is None:
            _, pairs = inspect(args.source_root)
            document: dict[str, object] = {"migration_pairs": pairs, "prepared": False}
        elif args.api_image:
            document = prepare(args.source_root, args.output, args.api_image)
        else:
            raise ValueError("Preparing a context requires an immutable API image")
    except ValueError, OSError:
        print(
            json.dumps(
                {"result": "blocked", "reason": "Invalid or missing migration inputs"}
            )
        )
        return 1
    print(json.dumps({"result": "passed", "database_contacted": False, **document}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
