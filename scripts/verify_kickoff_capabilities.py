"""Inspect contracts offline; --execute reads providers and writes two scratch docs."""

import argparse
import hashlib
import json
import os
import subprocess
from contextlib import ExitStack, closing
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import distribution
from pathlib import Path
from uuid import uuid4

from cloud_storage_api import DocumentStorage, NotFoundError
from issue_tracker_contract import MAX_TITLE_LENGTH, Issue, IssueCreate, IssueProvider
from pydantic import ValidationError
from team5_calendar import UpcomingCalendarService, create_calendar_service

from app.issue_tracker_dependencies import get_issue_provider
from app.storage_package import (
    PackageStorageSettings,
    package_document_storage,
    summary_store_for,
)
from app.summary_storage import SummaryStorageError


def display_title(task: str, owner: str, due: date) -> str:
    """Probe the full prefixed title; never silently truncate it."""
    return IssueCreate(title=f"[Due {due.isoformat()} - {owner}] {task}").title


def inspect_contracts() -> dict[str, object]:
    prefix = display_title("", "Test Member", date(2030, 1, 7))
    assert (
        len(
            display_title(
                "x" * (MAX_TITLE_LENGTH - len(prefix)), "Test Member", date(2030, 1, 7)
            )
        )
        == MAX_TITLE_LENGTH
    )
    try:
        display_title(
            "x" * (MAX_TITLE_LENGTH - len(prefix) + 1), "Test Member", date(2030, 1, 7)
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("Overlong title was accepted")
    try:
        IssueCreate.model_validate(
            {
                "title": "Synthetic task",
                "assignee": "Test Member",
                "due_date": "2030-01-07",
            }
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("Provider-specific fields entered the shared contract")
    return {
        "result": "passed",
        "issue_create_fields": sorted(IssueCreate.model_fields),
        "issue_read_fields": sorted(Issue.model_fields),
        "title_limit": MAX_TITLE_LENGTH,
        "prefixed_title_boundary": "256 accepted; 257 rejected without truncation",
        "native_assignee_due_fields": "not provided; rejected by IssueCreate",
        "calendar_upcoming_extension": callable(
            getattr(UpcomingCalendarService, "list_upcoming", None)
        ),
        "scenario2_limitations": [
            "list_issues is bounded and has no cursor; do not infer complete backlog coverage",
            "Issue reads expose id/title, not due date, assignee or a native completion field",
            "Kickoff must retain authoritative owner/due/completion state; title is display only",
            "Calendar list_upcoming is an implementation extension, not a shared-contract promise",
        ],
    }


def read_capabilities(
    issues: IssueProvider,
    calendar: UpcomingCalendarService,
    start: datetime,
    end: datetime,
) -> dict[str, object]:
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Use an ordered timezone-aware window")
    rows = issues.list_issues(limit=10)
    if len(rows) > 10 or any(
        not row.id or not isinstance(row.title, str) for row in rows
    ):
        raise ValueError("Unusable issue list")
    events = calendar.list_upcoming(start, end)
    if any(not event.id or not isinstance(event.title, str) for event in events):
        raise ValueError("Unusable upcoming events")
    return {
        "trello_list_issues": "passed",
        "trello_count": len(rows),
        "trello_limit": 10,
        "calendar_list_upcoming": "passed",
        "calendar_count": len(events),
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "empty_reads": "valid call evidence only; not populated-result verification",
    }


def document_capabilities(
    settings: PackageStorageSettings, storage: DocumentStorage, marker: str
) -> dict[str, object]:
    result: dict[str, object] = {"result": "failed"}
    confirmed: list[str] = []
    checks: dict[str, str] = {}
    cleanup: dict[str, str] = {}
    uncertain: list[str] = []
    stage = "storage_health"
    try:
        storage.check_health()
        store = summary_store_for(settings, storage)
        for kind, content in (
            ("handout", "# Synthetic assignment\n\nPrepare a group kickoff.\n"),
            (
                "plan",
                "# Synthetic plan\n\nOwner: Test Member\nDue: 2030-01-07\nTask: 준비\n",
            ),
        ):
            name = f"kickoff-capability-{marker}-{kind}.md"
            path = settings.root_path + "/" + name
            stage = kind + "_create_readback"
            try:
                store.save_summary(name, content)
            except (Exception, KeyboardInterrupt) as error:
                if not isinstance(error, SummaryStorageError) or error.may_have_applied:
                    uncertain.append(path)
                raise
            confirmed.append(path)
            if storage.download(path) != content.encode("utf-8"):
                raise ValueError("Exact document bytes did not match")
            checks[kind + "_create_download_utf8"] = "passed"
        result["result"] = "passed"
    except Exception, KeyboardInterrupt:
        result["failed_stage"] = stage
    finally:
        for path in reversed(confirmed):
            try:
                try:
                    storage.delete(path)
                except NotFoundError:
                    pass
                try:
                    storage.get_metadata(path)
                except NotFoundError:
                    cleanup[path] = "confirmed absent"
                else:
                    raise ValueError("Probe document remains")
            except Exception:
                cleanup[path] = "inspect before retrying"
                result["result"] = "failed"
    result.update(checks=checks, cleanup=cleanup, uncertain_paths=uncertain)
    return result


def provenance() -> dict[str, object]:
    root = Path(__file__).resolve().parents[1]
    packages = {}
    for name in (
        "team5-calendar",
        "calendar-contract",
        "issue-tracker-contract",
        "team-4-issue-tracker-trello",
        "cloud-storage-api",
        "dropbox-client-impl",
        "team1-dropbox-storage",
    ):
        package = distribution(name)
        source = json.loads(package.read_text("direct_url.json") or "{}")
        packages[name] = {
            "version": package.version,
            "git_commit": source.get("vcs_info", {}).get("commit_id"),
        }
    return {
        "base_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip(),
        "dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=root, text=True
            ).strip()
        ),
        "packages": packages,
        "source_sha256": {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in (
                "scripts/verify_kickoff_capabilities.py",
                "pyproject.toml",
                "uv.lock",
                "app/storage_package.py",
                "app/summary_storage.py",
                "app/issue_tracker_dependencies.py",
                "packages/team5-calendar/src/team5_calendar/factory.py",
            )
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.execute and args.output is None:
        parser.error("--execute requires a new --output evidence file")
    report: dict[str, object] = {
        "started_utc": datetime.now(UTC).isoformat(),
        "provenance": provenance(),
        "contract_inspection": inspect_contracts(),
        "result": "passed",
        "scope": "offline contracts only",
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8"):
            pass
    if args.execute:
        report["scope"] = (
            "test-account package probe; no UI/agent, hosted API, multi-user or independent human verification"
        )
        stage = "configuration"
        try:
            if distribution("team5-calendar").version != "0.2.0":
                raise ValueError("Install the selected Calendar 0.2.0 package")
            settings = PackageStorageSettings.from_environment()
            token_file = Path(
                os.environ.get("CALENDAR_TOKEN_FILE", "token.json")
            ).resolve()
            calendar = create_calendar_service(token_file=token_file)
            with ExitStack() as stack:
                dependency = stack.enter_context(closing(get_issue_provider()))
                issues = next(dependency)
                storage = stack.enter_context(package_document_storage(settings))
                stage = "provider_reads"
                start = datetime.now(UTC).replace(microsecond=0)
                report["reads"] = read_capabilities(
                    issues, calendar, start, start + timedelta(days=7)
                )
                stage = "storage_documents"
                documents = document_capabilities(settings, storage, uuid4().hex)
                report["documents"] = documents
                report["result"] = documents["result"]
                report["storage_implementation"] = settings.implementation
        except Exception, KeyboardInterrupt:
            report.update(
                result="failed",
                failed_stage=stage,
                details="withheld to protect credentials",
            )
    report["finished_utc"] = datetime.now(UTC).isoformat()
    if args.output:
        args.output.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(
            json.dumps({"result": report["result"], "evidence_file": str(args.output)})
        )
    else:
        print(json.dumps(report, indent=2))
    return 0 if report["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
