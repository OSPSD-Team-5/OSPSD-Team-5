"""Bounded two-user progress reads; never publishes or logs browser credentials."""

from __future__ import annotations

import argparse
import getpass
import json
import re
import statistics
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable
from uuid import UUID

import httpx

from app.kickoff_agent_contracts import RunProgress
from scripts.verify_hosting_routes import public_origin


@dataclass(frozen=True, repr=False)
class User:
    run_id: UUID
    session: str


def validate(origin: str, commit: str, rounds: int, interval: float) -> str:
    origin = public_origin(origin)
    if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("Supply the full reviewed commit SHA.")
    if not 1 <= rounds <= 24 or not 5 <= interval <= 20:
        raise ValueError("Use 1-24 rounds and a 5-20 second polling interval.")
    return origin


def workload(
    client: httpx.Client,
    *,
    origin: str,
    commit: str,
    users: tuple[User, User],
    rounds: int = 2,
    interval: float = 5,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, object]:
    origin = validate(origin, commit, rounds, interval)
    first, second = users
    if first.run_id == second.run_id or first.session == second.session:
        raise ValueError(
            "Use two different runs and independently authenticated users."
        )
    if any(
        not user.session
        or any(character.isspace() or character in ';,"' for character in user.session)
        for user in users
    ):
        raise ValueError(
            "Supply session cookie values only, without cookie attributes."
        )
    started = clock()
    records: list[dict[str, object]] = []
    elapsed_samples: list[float] = []

    def read(label: str, run_id: UUID, session: str | None, expected: int) -> bool:
        if clock() - started >= 600:
            records.append({"check": label, "result": "failed", "reason": "deadline"})
            return False
        headers = {"Accept": "application/json"}
        if session is not None:
            headers["Cookie"] = "__session=" + session
        request = httpx.Request("GET", f"{origin}/agent/runs/{run_id}", headers=headers)
        before = clock()
        try:
            response = client.send(request, auth=None, follow_redirects=False)
        except httpx.HTTPError:
            elapsed_samples.append(round((clock() - before) * 1000, 3))
            records.append({"check": label, "result": "failed", "reason": "transport"})
            return False
        elapsed = round((clock() - before) * 1000, 3)
        elapsed_samples.append(elapsed)
        valid = response.status_code == expected
        cache = {
            part.strip().lower()
            for part in response.headers.get("cache-control", "").split(",")
        }
        valid = valid and {"private", "no-store"} <= cache
        media = response.headers.get("content-type", "").split(";", 1)[0].lower()
        valid = (
            valid and media == "application/json" and len(response.content) <= 1_000_000
        )
        if valid:
            try:
                if expected == 200:
                    progress = RunProgress.model_validate_json(response.content)
                    valid = progress.run_id == run_id
                else:
                    valid = isinstance(response.json(), dict)
            except ValueError:
                valid = False
        records.append(
            {
                "check": label,
                "status": response.status_code,
                "elapsed_ms": elapsed,
                "result": "passed" if valid else "failed",
            }
        )
        return valid

    passed = True
    # Check isolation before repeated traffic. A failure stops further submissions.
    negatives = (
        ("b_reads_a", first.run_id, second.session, 404),
        ("a_reads_b", second.run_id, first.session, 404),
        ("anonymous_a", first.run_id, None, 401),
        ("anonymous_b", second.run_id, None, 401),
    )
    for label, run_id, session, expected in negatives:
        if not read(label, run_id, session, expected):
            passed = False
            break
    if passed:
        for index in range(rounds):
            if index:
                sleep(interval)
            for label, user in zip(("a", "b"), users, strict=True):
                if not read(
                    f"{label}_progress_{index + 1}", user.run_id, user.session, 200
                ):
                    passed = False
                    break
            if not passed:
                break
    return {
        "result": "passed" if passed else "failed",
        "scope": "authenticated read-only Agent progress; not S1/S2, publish or capacity acceptance",
        "recorded_utc": datetime.now(UTC).isoformat(),
        "candidate_commit": commit,
        "origin": origin,
        "limits": {
            "rounds_per_user": rounds,
            "interval_seconds": interval,
            "maximum_requests": 4 + 2 * rounds,
            "deadline_seconds": 600,
            "concurrency": 1,
            "automatic_retries": 0,
        },
        "requests": len(elapsed_samples),
        "elapsed_ms": round((clock() - started) * 1000, 3),
        "median_request_ms": statistics.median(elapsed_samples)
        if elapsed_samples
        else None,
        "max_request_ms": max(elapsed_samples) if elapsed_samples else None,
        "checks": records,
        "provider_writes": "none issued by this tool",
        "limitations": [
            "Caller supplies candidate SHA; deployed artifact match is checked separately.",
            "Distinct sessions do not prove distinct accounts; operator must verify identities.",
            "GET may refresh session/rate-limit state; this is not a database read-only guarantee.",
            "No completion, CSRF, approval, cancellation, restart, cleanup or model-spend acceptance.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--run-a", type=UUID)
    parser.add_argument("--run-b", type=UUID)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        origin = validate(args.origin, args.commit, args.rounds, args.interval)
        if not args.execute:
            print(
                json.dumps(
                    {
                        "result": "prepared",
                        "network_contacted": False,
                        "maximum_requests": 4 + 2 * args.rounds,
                        "scope": "read-only progress; authenticated execution pending",
                    }
                )
            )
            return 0
        if args.run_a is None or args.run_b is None or args.output is None:
            raise ValueError(
                "Execution requires two existing run IDs and a new evidence output path."
            )
        # Reserve evidence before traffic, so an existing report can never be overwritten.
        with args.output.open("x", encoding="utf-8") as output:
            output.write('{"result":"interrupted","scope":"inspect before retrying"}\n')
            output.flush()
            users = tuple(
                User(
                    run_id, getpass.getpass(f"User {label} __session value (hidden): ")
                )
                for label, run_id in (("A", args.run_a), ("B", args.run_b))
            )
            with httpx.Client(timeout=10, trust_env=False) as client:
                report = workload(
                    client,
                    origin=origin,
                    commit=args.commit,
                    users=(users[0], users[1]),
                    rounds=args.rounds,
                    interval=args.interval,
                )
            output.seek(0)
            output.truncate()
            json.dump(report, output, indent=2)
            output.write("\n")
        print(
            json.dumps({"result": report["result"], "evidence_file": str(args.output)})
        )
        return 0 if report["result"] == "passed" else 1
    except ValueError, OSError:
        print(
            json.dumps(
                {
                    "result": "failed",
                    "details": "Check inputs and output path; values withheld.",
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
