"""Initialize one empty M2 runtime secret using hidden input and gcloud stdin."""

from __future__ import annotations

import argparse
import getpass
import json
import shutil
import subprocess
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from cryptography.fernet import Fernet

PROJECT = "ospsd-team5"
NAMES = (
    "DATABASE_URL",
    "KICKOFF_GRANT_KEY",
    "KICKOFF_GOOGLE_CLIENT_ID",
    "KICKOFF_GOOGLE_CLIENT_SECRET",
    "KICKOFF_DROPBOX_CLIENT_ID",
    "KICKOFF_DROPBOX_CLIENT_SECRET",
    "KICKOFF_TRELLO_CLIENT_ID",
    "KICKOFF_TRELLO_CLIENT_SECRET",
)
LINUX_CA = "/service/.venv/lib/python3.14/site-packages/certifi/cacert.pem"


def secret_id(name: str) -> str:
    if name not in NAMES:
        raise ValueError("Use a dedicated M2 runtime secret name.")
    return "team5-kickoff-api-verify-" + name.lower().replace("_", "-")


def prepare_value(name: str, value: str) -> bytes:
    secret_id(name)
    if not value or value != value.strip() or any(c in value for c in "\r\n\x00"):
        raise ValueError("Use a nonempty single value without surrounding whitespace.")
    if value[0] in "\"'" or value[-1] in "\"'":
        raise ValueError("Do not include surrounding quotes.")
    if name == "KICKOFF_GRANT_KEY":
        Fernet(value.encode("ascii"))
    if name == "DATABASE_URL":
        url = urlsplit(value)
        pairs = parse_qsl(url.query, keep_blank_values=True)
        query = dict(pairs)
        allowed = {"sslmode", "channel_binding", "sslrootcert", "connect_timeout"}
        if (
            url.scheme != "postgresql"
            or not url.hostname
            or not url.hostname.endswith(".neon.tech")
            or "-pooler." not in url.hostname
            or unquote(url.username or "") != "kickoff_runtime"
            or not url.password
            or unquote(url.path) != "/kickoff"
            or url.fragment
            or url.port == 0
            or len(query) != len(pairs)
            or set(query) - allowed
        ):
            raise ValueError(
                "Use the pooled Neon kickoff_runtime URL for the kickoff database."
            )
        if (
            query.get("sslmode", "verify-full") != "verify-full"
            or query.get("channel_binding", "require") != "require"
        ):
            raise ValueError("Keep sslmode=verify-full and channel_binding=require.")
        if "connect_timeout" in query and query["connect_timeout"] != "5":
            raise ValueError("Use connect_timeout=5 or omit it.")
        query.update(
            sslmode="verify-full", channel_binding="require", sslrootcert=LINUX_CA
        )
        value = urlunsplit(url._replace(query=urlencode(query)))
    return value.encode("utf-8")


def diagnose_value(name: str, value: str) -> dict[str, object]:
    checks = {
        "nonempty": bool(value),
        "no_surrounding_whitespace": value == value.strip(),
        "single_line": not any(c in value for c in "\r\n\x00"),
        "no_surrounding_quotes": not value.startswith(("'", '"'))
        and not value.endswith(("'", '"')),
    }
    if name == "DATABASE_URL":
        try:
            url = urlsplit(value)
            pairs = parse_qsl(url.query, keep_blank_values=True)
            query = dict(pairs)
            checks.update(
                {
                    "url_parseable": True,
                    "postgresql_scheme": url.scheme == "postgresql",
                    "neon_host": bool(
                        url.hostname and url.hostname.endswith(".neon.tech")
                    ),
                    "pooled_host": bool(url.hostname and "-pooler." in url.hostname),
                    "runtime_role": unquote(url.username or "") == "kickoff_runtime",
                    "password_present": bool(url.password),
                    "kickoff_database": unquote(url.path) == "/kickoff",
                    "no_fragment": not url.fragment,
                    "valid_port": url.port != 0,
                    "unique_options": len(query) == len(pairs),
                    "supported_options": not (
                        set(query)
                        - {
                            "sslmode",
                            "channel_binding",
                            "sslrootcert",
                            "connect_timeout",
                        }
                    ),
                    "verify_full": query.get("sslmode", "verify-full") == "verify-full",
                    "channel_binding_required": query.get("channel_binding", "require")
                    == "require",
                    "connect_timeout_supported": query.get("connect_timeout", "5")
                    == "5",
                }
            )
        except ValueError:
            checks["url_parseable"] = False
    try:
        prepare_value(name, value)
        checks["value_accepted"] = True
    except ValueError:
        checks["value_accepted"] = False
    return {
        "result": "passed" if checks["value_accepted"] else "failed",
        "operation": "diagnose",
        "checks": checks,
        "cloud_contacted": False,
        "database_contacted": False,
        "writes_performed": False,
    }


def call_gcloud(args: list[str], *, value: bytes | None = None) -> Any:
    executable = shutil.which("gcloud.cmd") or shutil.which("gcloud")
    if executable is None:
        raise ValueError("Install/authenticate gcloud first.")
    result = subprocess.run(
        [executable, *args, "--project=" + PROJECT, "--quiet"],
        input=value,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        # Neither gcloud stderr nor raw exceptions are safe credential diagnostics.
        raise ValueError(
            "Gcloud failed; inspect IAM and secret metadata before retrying."
        )
    return json.loads(result.stdout)


def initialize(name: str, *, upload: bool, generate: bool = False) -> dict[str, object]:
    if generate and (name != "KICKOFF_GRANT_KEY" or not upload):
        raise ValueError("Generation requires the grant-key name and explicit upload.")
    target = secret_id(name)
    versions = call_gcloud(
        [
            "secrets",
            "versions",
            "list",
            target,
            "--limit=1",
            "--format=json(name,state)",
        ]
    )
    if not isinstance(versions, list):
        raise ValueError("Unexpected version metadata.")
    # Even disabled/destroyed versions can indicate an existing ciphertext key.
    if versions:
        raise ValueError(
            "Secret already has version history; coordinate rotation instead of initializing."
        )
    if not upload:
        return {
            "result": "prepared",
            "secret": target,
            "writes_performed": False,
            "existing_versions": 0,
        }
    entered = (
        Fernet.generate_key().decode("ascii")
        if generate
        else getpass.getpass(f"{name} value (hidden): ")
    )
    value = prepare_value(name, entered)
    created = call_gcloud(
        [
            "secrets",
            "versions",
            "add",
            target,
            "--data-file=-",
            "--format=json(name,state)",
        ],
        value=value,
    )
    if not isinstance(created, dict) or created.get("state") != "ENABLED":
        raise ValueError(
            "Unexpected creation result; inspect version metadata before retrying."
        )
    reference = created.get("name")
    prefix = f"projects/443712114053/secrets/{target}/versions/"
    if (
        not isinstance(reference, str)
        or not reference.startswith(prefix)
        or not reference[len(prefix) :].isdigit()
    ):
        raise ValueError("Version reference needs inspection; do not retry blindly.")
    return {
        "result": "passed",
        "secret": target,
        "version": reference.rsplit("/", 1)[1],
        "writes_performed": True,
        "generated_locally": generate,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret", choices=NAMES, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--upload", action="store_true")
    mode.add_argument("--diagnose", action="store_true")
    parser.add_argument(
        "--generate",
        action="store_true",
        help="With --upload and KICKOFF_GRANT_KEY only, generate in memory and upload without showing the key.",
    )
    args = parser.parse_args()
    try:
        if args.generate and (args.secret != "KICKOFF_GRANT_KEY" or not args.upload):
            raise ValueError("Generation requires explicit grant-key upload.")
        if args.diagnose:
            result = diagnose_value(
                args.secret, getpass.getpass(f"{args.secret} value (hidden): ")
            )
        else:
            result = initialize(args.secret, upload=args.upload, generate=args.generate)
    except ValueError, OSError, subprocess.SubprocessError:
        print(
            json.dumps(
                {
                    "result": "failed",
                    "details": "Check configuration and secret version metadata before retrying; values withheld.",
                }
            )
        )
        return 1
    print(json.dumps(result))
    return 1 if result["result"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
