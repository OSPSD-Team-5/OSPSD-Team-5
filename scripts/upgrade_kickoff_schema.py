"""Inspect or apply only migration 006 to the already initialized Kickoff database."""

from __future__ import annotations

import argparse
import getpass
import json
import re
import subprocess
from pathlib import Path
from typing import Mapping

import psycopg

from scripts.initialize_kickoff_schema import INITIAL
from scripts.migrate_kickoff import migrate
from scripts.postgres_environment import ca_bundle_path
from scripts.prepare_kickoff_migrations import inspect
from scripts.run_kickoff_migrations import protected_url

ROOT = Path(__file__).resolve().parents[1]
ADDITION = "006_kickoff_plans.sql"


def source_manifest(commit: str | None) -> dict[str, str]:
    payload, pairs = inspect(ROOT)
    if set(pairs) != INITIAL | {ADDITION}:
        raise ValueError("Review the migration set; this upgrade supports only 006.")
    if commit is not None:
        if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
            raise ValueError("Use a full reviewed candidate commit.")
        for name, data in payload.items():
            result = subprocess.run(
                ["git", "show", f"{commit}:{name}"],
                cwd=ROOT,
                capture_output=True,
                timeout=10,
                check=False,
            )
            canonical = data if name.endswith(".sql") else data.replace(b"\r\n", b"\n")
            if result.returncode or result.stdout != canonical:
                raise ValueError("Migration source differs from the selected commit.")
    return pairs


def pending_upgrade(pairs: Mapping[str, str], recorded: Mapping[str, str]) -> list[str]:
    if set(pairs) != INITIAL | {ADDITION} or not INITIAL <= set(recorded):
        raise ValueError("The initial six migrations must already be recorded.")
    if set(recorded) - set(pairs) or any(
        pairs[name] != checksum for name, checksum in recorded.items()
    ):
        raise ValueError("Recorded migration history differs from the reviewed source.")
    return [ADDITION] if ADDITION not in recorded else []


def operate(
    owner_url: str, *, pairs: dict[str, str], commit: str, execute: bool
) -> dict[str, object]:
    with ca_bundle_path() as ca:
        connection = protected_url(owner_url, ca)
        with psycopg.connect(connection, connect_timeout=5) as db:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL statement_timeout = '5s'")
            identity = db.execute(
                "SELECT current_database()='kickoff',current_user<>'kickoff_runtime',has_schema_privilege(current_user,'public','CREATE')"
            ).fetchone()
            if identity != (True, True, True):
                raise ValueError("Use the intended migration owner and database.")
            if db.execute("SELECT pg_try_advisory_xact_lock(3943,3001)").fetchone() != (
                True,
            ):
                raise ValueError(
                    "Another migration is running; inspect before retrying."
                )
            rows = db.execute(
                "SELECT name,checksum FROM kickoff_schema_migrations"
            ).fetchall()
            recorded: dict[str, str] = dict(rows)
            pending = pending_upgrade(pairs, recorded)
        applied: list[str] = []
        if execute and pending:
            # Recheck after credential entry and preflight; the inner runner owns the
            # transaction/advisory lock and rechecks each recorded checksum too.
            if source_manifest(commit) != pairs:
                raise ValueError("Source changed during preflight.")
            applied = migrate(connection)
        return {
            "result": "passed",
            "scope": "006 migration only; not hosted acceptance",
            "source_commit": commit,
            "already_recorded": sorted(recorded),
            "pending_before_execution": pending,
            "applied": applied,
            "migration_checksums": pairs,
            "writes_performed": bool(applied),
            "execution_requested": execute,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        if (args.check or args.execute) and args.commit is None:
            raise ValueError("Pin the candidate commit before contacting the database.")
        pairs = source_manifest(args.commit)
        if not args.check and not args.execute:
            report: dict[str, object] = {
                "result": "prepared",
                "source_commit": args.commit,
                "provenance_verified": args.commit is not None,
                "migration_checksums": pairs,
                "database_contacted": False,
                "writes_performed": False,
            }
        else:
            assert args.commit is not None
            report = operate(
                getpass.getpass("Kickoff owner Direct URL (hidden): "),
                pairs=pairs,
                commit=args.commit,
                execute=args.execute,
            )
        print(json.dumps(report))
        return 0
    except ValueError, OSError, subprocess.SubprocessError, psycopg.Error:
        print(
            json.dumps(
                {
                    "result": "failed",
                    "details": "Inspect source, TLS and recorded migration history before retrying; credentials and raw errors withheld.",
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
