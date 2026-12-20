"""Offline unit tests for bearings_axi.recurring (strictly read-only)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bearings_axi.firstmate import resolve_home
from bearings_axi.recurring import (
    format_relative_mtime,
    load_recurring_jobs,
    read_recurring_report,
    resolve_recurring_path,
)

from .conftest import StubHome


def test_format_relative_mtime() -> None:
    now = 1_700_000_000.0
    assert format_relative_mtime(now - 10, now=now) == "just now"
    assert format_relative_mtime(now + 30, now=now) == "just now"
    assert format_relative_mtime(now - 300, now=now) == "5m ago"
    assert format_relative_mtime(now - 7_200, now=now) == "2h ago"
    assert format_relative_mtime(now - 3 * 86_400, now=now) == "3d ago"


def test_resolve_recurring_path(stub_home: StubHome, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_user_home = stub_home.root / "fake-user-home"
    fake_user_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_user_home))

    assert resolve_recurring_path("", stub_home.root) is None
    assert resolve_recurring_path("   ", stub_home.root) is None
    assert resolve_recurring_path("state/last-run", stub_home.root) == (
        stub_home.root / "state/last-run"
    )
    assert resolve_recurring_path("~/logs/job.log", stub_home.root) == (
        fake_user_home / "logs/job.log"
    )
    abs_path = stub_home.root / "abs" / "report.md"
    assert resolve_recurring_path(str(abs_path), stub_home.root) == abs_path


def test_load_recurring_jobs_parses_entries_and_activity_mtime(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_user_home = stub_home.root / "user-home"
    (fake_user_home / "reports").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_user_home))

    rel_activity = stub_home.root / "state" / "oss-maint.last-week"
    rel_activity.parent.mkdir(parents=True, exist_ok=True)
    rel_activity.write_text("2026-W50\n", encoding="utf-8")

    tilde_activity = fake_user_home / "reports" / "backup.stamp"
    tilde_activity.write_text("ok\n", encoding="utf-8")

    now = 1_700_000_000.0
    os.utime(rel_activity, (now - 7_200, now - 7_200))
    os.utime(tilde_activity, (now - 300, now - 300))

    toml_path = stub_home.root / "data" / "recurring.toml"
    toml_path.write_text(
        """
[[job]]
id = "oss-maint"
name = "OSS Weekly Maintenance"
schedule = "Mondays 09:00"
runner = "firstmate"
source = "bin/fm-oss-maint.sh"
project = "bearings-axi"
activity = "state/oss-maint.last-week"
report = "data/oss-report.md"
notes = "Checks open PRs and stale issues."

[[job]]
id = "nightly-backup"
name = "Nightly Backup"
schedule = "Daily 02:30"
runner = "launchd"
source = "~/Library/LaunchAgents/com.example.backup.plist"
project = ""
activity = "~/reports/backup.stamp"
notes = "Snapshots local config."

[[job]]
id = "missing-activity"
name = "No Activity Yet"
schedule = "Hourly"
runner = "launchd"
source = "com.example.hourly.plist"
activity = "state/does-not-exist.stamp"
""",
        encoding="utf-8",
    )

    config = resolve_home(str(stub_home.root))
    result = load_recurring_jobs(config, now=now)
    assert result.notice == ""
    assert len(result.jobs) == 3

    first, second, third = result.jobs
    assert first.id == "oss-maint"
    assert first.name == "OSS Weekly Maintenance"
    assert first.schedule == "Mondays 09:00"
    assert first.runner == "firstmate"
    assert first.source == "bin/fm-oss-maint.sh"
    assert first.project == "bearings-axi"
    assert first.report_path == "data/oss-report.md"
    assert first.notes == "Checks open PRs and stale issues."
    assert first.last_activity == "2h ago"

    assert second.id == "nightly-backup"
    assert second.runner == "launchd"
    assert second.project == ""
    assert second.last_activity == "5m ago"

    assert third.id == "missing-activity"
    assert third.last_activity == "-"
    assert third.last_activity_epoch is None


def test_load_recurring_jobs_missing_and_malformed(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    toml_path = stub_home.root / "data" / "recurring.toml"
    if toml_path.exists():
        toml_path.unlink()

    # Missing file
    missing = load_recurring_jobs(config)
    assert missing.jobs == ()
    assert "No recurring jobs file found" in missing.notice

    # Malformed TOML
    toml_path.write_text("[[job]\nnot valid toml = [\n", encoding="utf-8")
    malformed = load_recurring_jobs(config)
    assert malformed.jobs == ()
    assert "Could not parse data/recurring.toml" in malformed.notice

    # Wrong type for job
    toml_path.write_text('job = "not-a-list"\n', encoding="utf-8")
    wrong_type = load_recurring_jobs(config)
    assert wrong_type.jobs == ()
    assert "Invalid recurring jobs format" in wrong_type.notice


def test_read_recurring_report_bounds_and_missing(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    report = stub_home.root / "data" / "job-report.md"
    report.write_text("line1\nline2\n" + ("x" * 200), encoding="utf-8")

    content, truncated, err = read_recurring_report(config, "data/job-report.md", max_bytes=32)
    assert err == ""
    assert truncated is True
    assert len(content.encode("utf-8")) <= 32
    assert content.startswith("line1\nline2\n")

    missing_content, missing_trunc, missing_err = read_recurring_report(
        config, "data/nonexistent-report.md"
    )
    assert missing_content == ""
    assert missing_trunc is False
    assert "Report file not found" in missing_err

    empty_content, empty_trunc, empty_err = read_recurring_report(config, "")
    assert (empty_content, empty_trunc, empty_err) == ("", False, "")


def test_recurring_file_probe_errors_return_calm_notices(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    toml_path = config.data_dir / "recurring.toml"
    report_path = config.data_dir / "job-report.md"
    report_path.write_text("ok\n", encoding="utf-8")
    original_is_file = Path.is_file

    def _deny_toml_probe(self: Path) -> bool:
        if self == toml_path:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_toml_probe)
    loaded = load_recurring_jobs(config)
    assert loaded.jobs == ()
    assert "Could not parse data/recurring.toml" in loaded.notice

    def _deny_report_probe(self: Path) -> bool:
        if self == report_path:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_report_probe)
    content, truncated, err = read_recurring_report(config, "data/job-report.md")
    assert content == ""
    assert truncated is False
    assert "Could not read report file" in err


def test_load_recurring_jobs_non_utf8_and_unresolvable_paths(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    toml_path = stub_home.root / "data" / "recurring.toml"

    toml_path.write_bytes(b"\xff\xfe\x00not utf8")
    invalid_encoding = load_recurring_jobs(config)
    assert invalid_encoding.jobs == ()
    assert "Could not parse data/recurring.toml" in invalid_encoding.notice

    unknown_user = "~definitely-no-such-user-bearings-axi"
    toml_path.write_text(
        f"""
[[job]]
id = "unresolvable"
name = "Unresolvable"
activity = "{unknown_user}/activity.log"
report = "{unknown_user}/report.md"
""",
        encoding="utf-8",
    )
    loaded = load_recurring_jobs(config)
    assert loaded.notice == ""
    assert len(loaded.jobs) == 1
    assert loaded.jobs[0].last_activity == "-"
    assert loaded.jobs[0].last_activity_epoch is None

    content, truncated, err = read_recurring_report(config, f"{unknown_user}/report.md")
    assert content == ""
    assert truncated is False
    assert "Could not read report file" in err
