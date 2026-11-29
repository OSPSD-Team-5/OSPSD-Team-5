"""Capability probe safety: no implicit writes, bounded reads and scoped cleanup."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from cloud_storage_api import DocumentStorage, NotFoundError, ProviderUnavailableError
from issue_tracker_contract import Issue, IssueProvider
from pydantic import ValidationError
from team5_calendar import UpcomingCalendarService

from app.storage_package import PackageStorageSettings
from scripts.verify_kickoff_capabilities import (
    display_title,
    document_capabilities,
    inspect_contracts,
    main,
    read_capabilities,
)


def test_contract_constraints_do_not_invent_native_fields_or_truncate() -> None:
    result = inspect_contracts()
    assert result["issue_create_fields"] == ["title"]
    assert result["issue_read_fields"] == ["id", "title"]
    with pytest.raises(ValidationError):
        display_title("x" * 256, "Test Member", datetime.now(UTC).date())


def test_default_inspection_never_initializes_providers_or_credentials(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with (
        patch("scripts.verify_kickoff_capabilities.provenance", return_value={}),
        patch("scripts.verify_kickoff_capabilities.get_issue_provider") as issues,
        patch(
            "scripts.verify_kickoff_capabilities.create_calendar_service"
        ) as calendar,
        patch(
            "scripts.verify_kickoff_capabilities.package_document_storage"
        ) as storage,
    ):
        assert main([]) == 0
        for factory in (issues, calendar, storage):
            factory.assert_not_called()
    assert json.loads(capsys.readouterr().out)["scope"] == "offline contracts only"


def test_live_probe_requires_evidence_destination_before_any_access() -> None:
    with patch("scripts.verify_kickoff_capabilities.provenance") as provenance:
        with pytest.raises(SystemExit):
            main(["--execute"])
        provenance.assert_not_called()


def test_existing_evidence_is_never_overwritten(tmp_path: Path) -> None:
    output = tmp_path / "record.json"
    output.write_text("original", encoding="utf-8")
    with patch("scripts.verify_kickoff_capabilities.provenance", return_value={}):
        with pytest.raises(FileExistsError):
            main(["--output", str(output)])
    assert output.read_text(encoding="utf-8") == "original"


def test_reads_are_bounded_and_do_not_export_private_titles() -> None:
    issues = Mock(spec=IssueProvider)
    issues.list_issues.return_value = [Issue(id="issue-1", title="PRIVATE TITLE")]
    calendar = Mock(spec=UpcomingCalendarService)
    calendar.list_upcoming.return_value = [
        SimpleNamespace(id="event-1", title="PRIVATE TITLE")
    ]
    start = datetime.now(UTC)
    result = read_capabilities(issues, calendar, start, start + timedelta(days=7))
    issues.list_issues.assert_called_once_with(limit=10)
    assert "PRIVATE" not in json.dumps(result)
    assert result["trello_count"] == result["calendar_count"] == 1
    issues.create_issue.assert_not_called()
    calendar.create.assert_not_called()


@pytest.mark.parametrize("empty", [True, False])
def test_empty_reads_are_valid_and_invalid_windows_never_contact_providers(
    empty: bool,
) -> None:
    issues = Mock(spec=IssueProvider)
    calendar = Mock(spec=UpcomingCalendarService)
    issues.list_issues.return_value = []
    calendar.list_upcoming.return_value = []
    start = datetime.now(UTC)
    if empty:
        assert (
            read_capabilities(issues, calendar, start, start + timedelta(days=1))[
                "calendar_count"
            ]
            == 0
        )
    else:
        with pytest.raises(ValueError):
            read_capabilities(issues, calendar, start, start)
        issues.list_issues.assert_not_called()
        calendar.list_upcoming.assert_not_called()


@pytest.mark.parametrize(
    "mode", ["success", "lost_ack", "cleanup_failure", "bad_download"]
)
def test_storage_cleans_only_confirmed_owned_documents_and_reports_uncertainty(
    mode: str,
) -> None:
    storage = Mock(spec=DocumentStorage)
    state = {"/team5-tests/unrelated.md": b"untouched"}

    def create(path: str, content: bytes) -> SimpleNamespace:
        state[path] = content
        if mode == "lost_ack" and path.endswith("-plan.md"):
            raise ProviderUnavailableError("PRIVATE PROVIDER MESSAGE")
        return SimpleNamespace(id=path, path=path)

    def download(path: str) -> bytes:
        return b"wrong" if mode == "bad_download" else state[path]

    def delete(path: str) -> None:
        if mode == "cleanup_failure":
            raise RuntimeError("PRIVATE PROVIDER MESSAGE")
        del state[path]

    def metadata(path: str) -> None:
        if path not in state:
            raise NotFoundError("absent")

    storage.create.side_effect = create
    storage.download.side_effect = download
    storage.delete.side_effect = delete
    storage.get_metadata.side_effect = metadata
    settings = PackageStorageSettings(
        "/team5-tests", "unused", "unused", "unused", "team1_dropbox"
    )
    result = document_capabilities(settings, storage, "synthetic-marker")
    assert state["/team5-tests/unrelated.md"] == b"untouched"
    assert "PRIVATE" not in json.dumps(result)
    deleted = [call.args[0] for call in storage.delete.call_args_list]
    if mode == "success":
        assert result["result"] == "passed"
        assert list(state) == ["/team5-tests/unrelated.md"]
        assert len(deleted) == 2
    else:
        assert result["result"] == "failed"
    if mode in {"lost_ack", "bad_download"}:
        paths = result["uncertain_paths"]
        assert isinstance(paths, list) and paths
        assert not set(paths).intersection(deleted)
