"""Apply Kickoff schema/grant pairs once via the migration owner's direct URL."""

import hashlib
import os
import sys
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def migrate(owner_url: str) -> list[str]:
    applied = []
    sslmode = conninfo_to_dict(owner_url).get("sslmode", "require")
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("Migration connections require TLS.")
    with psycopg.connect(owner_url, connect_timeout=5, sslmode=sslmode) as db:
        if db.execute("SELECT current_user").fetchone() == ("kickoff_runtime",):
            raise ValueError("The runtime role cannot apply migrations.")
        db.execute("SELECT pg_advisory_xact_lock(3943, 3001)")
        db.execute("""CREATE TABLE IF NOT EXISTS kickoff_schema_migrations (
            name TEXT PRIMARY KEY, checksum TEXT NOT NULL)""")
        for schema in sorted(MIGRATIONS.glob("[0-9]*.sql")):
            if schema.stem.endswith("_grants"):
                continue
            grants = schema.with_name(schema.stem + "_grants.sql")
            ddl, privileges = schema.read_bytes(), grants.read_bytes()
            checksum = hashlib.sha256(ddl + b"\x00" + privileges).hexdigest()
            prior = db.execute(
                "SELECT checksum FROM kickoff_schema_migrations WHERE name=%s",
                (schema.name,),
            ).fetchone()
            if prior:
                if prior[0] != checksum:
                    raise ValueError(
                        "An applied migration differs from its recorded version."
                    )
                continue
            db.execute(ddl.decode())
            db.execute(privileges.decode())
            db.execute(
                "INSERT INTO kickoff_schema_migrations(name,checksum) VALUES (%s,%s)",
                (schema.name, checksum),
            )
            applied.append(schema.name)
    return applied


def main() -> int:
    try:
        applied = migrate(os.environ["DATABASE_MIGRATION_URL"])
    except KeyError, ValueError, OSError, psycopg.Error:
        print(
            "Migration failed. Check the owner role, schema, and recorded versions.",
            file=sys.stderr,
        )
        return 1
    print(f"Applied {len(applied)} Kickoff migrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
