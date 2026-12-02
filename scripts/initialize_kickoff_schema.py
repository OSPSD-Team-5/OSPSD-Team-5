"""Initialize an empty Kickoff public schema from source matching the published commit."""

from __future__ import annotations

import argparse
import getpass
import json
import re
import subprocess
from pathlib import Path

import psycopg

from scripts.migrate_kickoff import migrate
from scripts.postgres_environment import ca_bundle_path
from scripts.prepare_kickoff_migrations import inspect
from scripts.run_kickoff_migrations import protected_url

ROOT = Path(__file__).resolve().parents[1]
INITIAL = {
    "001_kickoff_auth.sql",
    "002_kickoff_connections.sql",
    "003_kickoff_run_access.sql",
    "004_kickoff_rate_limits.sql",
    "005_kickoff_deletion_requests.sql",
    "040_kickoff_agent_progress.sql",
}


def pinned_source(commit: str) -> dict[str, str]:
    if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("A full published commit is required.")
    payload, pairs = inspect(ROOT)
    if set(pairs) != INITIAL:
        raise ValueError(
            "Review the changed migration set instead of using initial setup."
        )
    for name, contents in payload.items():
        result = subprocess.run(
            ["git", "show", f"{commit}:{name}"],
            cwd=ROOT,
            capture_output=True,
            check=False,
            timeout=10,
        )
        canonical = (
            contents if name.endswith(".sql") else contents.replace(b"\r\n", b"\n")
        )
        if result.returncode or result.stdout != canonical:
            raise ValueError(
                "Migration source differs from the chosen published commit."
            )
    return pairs


def initialize(owner_url: str) -> list[str]:
    with ca_bundle_path() as ca:
        connection = protected_url(owner_url, ca)
        # An existing schema requires the normal reviewed migration/recovery process.
        with psycopg.connect(connection, connect_timeout=5) as db:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL statement_timeout = '5s'")
            identity = db.execute(
                "SELECT current_database()='kickoff',current_user<>'kickoff_runtime',has_schema_privilege(current_user,'public','CREATE')"
            ).fetchone()
            tables = db.execute(
                "SELECT count(*) FROM pg_tables WHERE schemaname='public'"
            ).fetchone()
            if identity != (True, True, True) or tables != (0,):
                raise ValueError(
                    "Initial setup requires the correct owner and an empty public schema."
                )
        return migrate(connection)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        pairs = pinned_source(args.commit)
        if not args.execute:
            print(
                json.dumps(
                    {
                        "result": "prepared",
                        "source_commit": args.commit,
                        "migration_checksums": pairs,
                        "database_contacted": False,
                        "writes_performed": False,
                    }
                )
            )
            return 0
        applied = initialize(getpass.getpass("Kickoff owner Direct URL (hidden): "))
        print(
            json.dumps(
                {
                    "result": "passed",
                    "source_commit": args.commit,
                    "applied": applied,
                    "migration_checksums": pairs,
                    "writes_performed": True,
                }
            )
        )
        return 0
    except ValueError, OSError, subprocess.SubprocessError, psycopg.Error:
        print(
            json.dumps(
                {
                    "result": "failed",
                    "details": "Inspect schema/migration metadata before retrying; credentials and raw errors withheld.",
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
