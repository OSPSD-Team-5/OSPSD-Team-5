"""Prepare local Firebase routing configuration; never contact or deploy to cloud."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from itertools import chain
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE = re.compile(r"[a-z][a-z0-9-]{0,47}[a-z0-9]|[a-z]")


def inspect_assets(root: Path) -> dict[str, object]:
    """Reject files that could shadow protected routes or expose local secrets.

    This filename check cannot establish that a bundle contains no embedded secrets.
    """
    public = root / "web" / "dist"
    if (root / "web").is_symlink() or (root / "web").is_junction():
        raise ValueError("Linked build assets are not permitted")
    if not public.is_dir() or not (public / "index.html").is_file():
        raise ValueError("Build web/dist/index.html using the UI owner's command first")
    count = 0
    for path in chain((public,), public.rglob("*")):
        relative = path.relative_to(public)
        if path.is_symlink() or path.is_junction():
            raise ValueError("Linked build assets are not permitted")
        parts = tuple(part.lower() for part in relative.parts)
        if parts and parts[0] in {"api", "agent", "__"}:
            raise ValueError("Static assets must not shadow reserved routes")
        if any(part.startswith(".") or part == "node_modules" for part in parts):
            raise ValueError("Hidden files or node_modules found in build assets")
        if path.name.lower() in {"credentials.json", "token.json", "tokens.json"} or (
            path.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}
        ):
            raise ValueError("Credential-like file found in build assets")
        count += int(path.is_file())
    return {
        "files": count,
        "index_sha256": hashlib.sha256(
            (public / "index.html").read_bytes()
        ).hexdigest(),
    }


def prepare(
    root: Path,
    api_service: str,
    agent_service: str,
    *,
    contract_confirmed: bool,
    hosting_site: str | None = None,
) -> Path:
    if not contract_confirmed:
        raise ValueError(
            "Confirm cookie, timeout, prefix and backend access contracts first"
        )
    if not all(SERVICE.fullmatch(name) for name in (api_service, agent_service)):
        raise ValueError("Supply actual Cloud Run service names")
    if api_service == agent_service:
        raise ValueError("API and Agent must be separate services")
    if not hosting_site or not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,28}[a-z0-9])?", hosting_site
    ):
        raise ValueError("Supply the verified Firebase Hosting site ID")
    inspect_assets(root)
    config = {
        "hosting": {
            "site": hosting_site,
            "public": "web/dist",
            "ignore": ["**/.*", "**/node_modules/**"],
            "headers": [
                {
                    "source": "**",
                    "headers": [
                        {"key": "Cache-Control", "value": "no-store"},
                        {"key": "X-Content-Type-Options", "value": "nosniff"},
                    ],
                }
            ],
            "rewrites": [
                {
                    "source": f"/{prefix}{{,/**}}",
                    "run": {
                        "serviceId": service,
                        "region": "us-central1",
                        "pinTag": True,
                    },
                }
                for prefix, service in (("api", api_service), ("agent", agent_service))
            ]
            + [{"source": "**", "destination": "/index.html"}],
        }
    }
    output = root / "firebase.kickoff.local.json"
    # Refuse overwrite, including a link to an existing file.
    with output.open("x", encoding="utf-8") as stream:
        json.dump(config, stream, indent=2)
        stream.write("\n")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--api-service", default="")
    parser.add_argument("--agent-service", default="")
    parser.add_argument("--contracts-confirmed", action="store_true")
    parser.add_argument("--site")
    args = parser.parse_args()
    try:
        assets = inspect_assets(ROOT)
        if args.prepare:
            prepare(
                ROOT,
                args.api_service,
                args.agent_service,
                contract_confirmed=args.contracts_confirmed,
                hosting_site=args.site,
            )
        print(
            json.dumps(
                {
                    "result": "passed",
                    "assets": assets,
                    "prepared": args.prepare,
                    "cloud_contacted": False,
                }
            )
        )
        return 0
    except (ValueError, OSError) as error:
        # OS errors may include user paths; only report their class.
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        print(
            json.dumps(
                {"result": "blocked", "reason": reason, "cloud_contacted": False}
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
