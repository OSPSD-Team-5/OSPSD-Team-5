"""Read-only anonymous routing probe; browser authentication is a separate check."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def public_origin(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
    ):
        raise ValueError(
            "Supply the canonical HTTPS origin without credentials or a path"
        )
    return value.rstrip("/")


def inspect_routes(
    origin: str, index: bytes, client: httpx.Client
) -> dict[str, object]:
    origin = public_origin(origin)
    expected = hashlib.sha256(index).hexdigest()
    checks: list[dict[str, object]] = []
    targets = (
        ("/", {200}, "ui"),
        ("/connections", {200}, "ui"),
        ("/api/auth/session", {401}, "api"),
        ("/api/__hosting_probe_missing__", {404}, "api"),
        ("/agent/__hosting_probe_missing__", {401, 403, 404}, "agent"),
    )
    for path, statuses, kind in targets:
        # Do not replay Set-Cookie from an earlier response or ambient credentials.
        client.cookies.clear()
        request = httpx.Request("GET", origin + path, headers={"Accept": "*/*"})
        try:
            response = client.send(request, auth=None, follow_redirects=False)
        except httpx.HTTPError:
            checks.append({"path": path, "result": "failed", "reason": "transport"})
            continue
        media = response.headers.get("content-type", "").split(";", 1)[0].lower()
        valid = response.status_code in statuses
        if kind == "ui":
            valid = (
                valid
                and media == "text/html"
                and (hashlib.sha256(response.content).hexdigest() == expected)
            )
        else:
            directives = {
                part.strip().lower()
                for part in response.headers.get("cache-control", "").split(",")
            }
            valid = valid and {"private", "no-store"} <= directives
            valid = valid and (media == "application/json" or media.endswith("+json"))
            try:
                valid = valid and isinstance(response.json(), dict)
            except ValueError:
                valid = False
        checks.append(
            {
                "path": path,
                "status": response.status_code,
                "result": "passed" if valid else "failed",
            }
        )
    return {
        "result": "passed"
        if all(c["result"] == "passed" for c in checks)
        else "failed",
        "scope": "anonymous routing only; no OAuth, CSRF or run-authority acceptance",
        "index_sha256": expected,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--index-file", required=True, type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.execute:
        print(
            json.dumps({"result": "blocked", "reason": "Use --execute for HTTPS GETs"})
        )
        return 1
    try:
        origin = public_origin(args.origin)
        index = args.index_file.read_bytes()
        with httpx.Client(
            timeout=15, trust_env=False, follow_redirects=False
        ) as client:
            report = inspect_routes(origin, index, client)
        if args.output is not None:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2)
                stream.write("\n")
        print(json.dumps(report))
        return 0 if report["result"] == "passed" else 1
    except ValueError, OSError, httpx.HTTPError:
        print(
            json.dumps({"result": "failed", "reason": "Invalid input or probe failure"})
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
