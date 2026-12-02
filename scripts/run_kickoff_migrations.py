"""Guard a one-off Linux migration process; never execute during API startup."""

from __future__ import annotations

import argparse
import importlib
import os
import runpy
import ssl
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit


def protected_url(value: str, ca: Path) -> str:
    url = urlsplit(value)
    if (
        url.scheme not in {"postgres", "postgresql"}
        or not url.hostname
        or not url.username
        or unquote(url.username) == "kickoff_runtime"
        or "-pooler." in url.hostname.lower()
        or unquote(url.path) != "/kickoff"
        or url.fragment
    ):
        raise ValueError("Use the direct migration-owner connection")
    pairs = parse_qsl(url.query, keep_blank_values=True)
    query = dict(pairs)
    allowed = {"sslmode", "channel_binding", "sslrootcert", "connect_timeout"}
    if len(query) != len(pairs) or set(query) - allowed:
        raise ValueError("Unsupported or duplicate connection options")
    if query.get("sslmode", "verify-full") != "verify-full" or (
        query.get("channel_binding", "require") != "require"
    ):
        raise ValueError("Strict TLS and channel binding are required")
    if not ca.is_file() or not str(ca).isascii():
        raise ValueError("Use a readable ASCII CA path in the execution environment")
    ssl.create_default_context(cafile=str(ca))
    # The runtime CA path replaces any path copied from a Windows URL.
    query.update(sslmode="verify-full", channel_binding="require", sslrootcert=str(ca))
    return urlunsplit(url._replace(query=urlencode(query)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute:
        print("Migration blocked: explicit --execute is required.")
        return 1
    try:
        configured = os.environ.get("KICKOFF_DB_CA_FILE")
        ca = Path(configured or str(importlib.import_module("certifi").where()))
        connection = protected_url(os.environ["DATABASE_MIGRATION_URL"], ca)
        runner = Path(__file__).with_name("migrate_kickoff.py")
        if not runner.is_file():
            raise ValueError("The migration runner is absent")
    except KeyError, ValueError, OSError, ImportError, ssl.SSLError:
        print(
            "Migration blocked: check direct owner connection and strict TLS/CA settings."
        )
        return 1
    os.environ["DATABASE_MIGRATION_URL"] = connection
    # The owner-controlled runner applies SQL; never import it during preflight.
    runpy.run_path(str(runner), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
