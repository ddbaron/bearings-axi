"""CLI and AXI compliance tests for bearings-axi (100% offline)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import toon_format

from bearings_axi._entry import main as entry_main
from bearings_axi._version import VERSION
from bearings_axi.cli import main as cli_main
from bearings_axi.cli import parse_subcommand_args

from .conftest import StubHome


def test_version_flags(capsys: pytest.CaptureFixture[str]) -> None:
    for flag in ("--version", "-v", "-V"):
        rc = entry_main([flag])
        out = capsys.readouterr().out
        assert rc == 0
        assert out == f"bearings-axi {VERSION}\n"


def test_help_flags(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["--help"]) == 0
    assert "Terminal Kanban TUI" in capsys.readouterr().out

    for cmd in ("tui", "board", "show", "decide", "defer", "projects", "recurring", "doctor"):
        assert cli_main([cmd, "--help"]) == 0
        out = capsys.readouterr().out
        assert f"bearings-axi {cmd}" in out


def test_unknown_flag_and_invalid_usage_exit_2(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["board", "--home", str(stub_home.root), "--bogus-flag"])
    assert rc == 2
    decoded = toon_format.decode(capsys.readouterr().out)
    assert "Unknown option" in decoded["error"]
    assert isinstance(decoded["help"], list)

    # tui without TTY exits 2
    rc_tui = cli_main(["tui", "--home", str(stub_home.root)], is_tty=lambda: False)
    assert rc_tui == 2
    decoded_tui = toon_format.decode(capsys.readouterr().out)
    assert "TTY" in decoded_tui["error"]

    # refresh < 15 (and != 0) exits 2
    rc_ref = cli_main(
        ["tui", "--home", str(stub_home.root), "--refresh", "5"],
        is_tty=lambda: True,
    )
    assert rc_ref == 2
    decoded_ref = toon_format.decode(capsys.readouterr().out)
    assert "minimum is 15s" in decoded_ref["error"]


def test_unresolvable_home_reports_structured_error(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["board", "--home", "~definitely-no-such-user-bearings-axi/fm"])
    assert rc == 1
    decoded = toon_format.decode(capsys.readouterr().out)
    assert "Firstmate home" in decoded["error"]
    assert isinstance(decoded["help"], list)


def test_timeout_rejects_nonfinite_and_nonpositive(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    stub_home.clear_calls()
    for raw in ("0", "-1", "nan", "inf", "1e309"):
        rc = cli_main(["board", "--home", str(stub_home.root), "--timeout", raw])
        assert rc == 2
        decoded = toon_format.decode(capsys.readouterr().out)
        assert "Invalid --timeout value" in decoded["error"]
        assert isinstance(decoded["help"], list)
    assert stub_home.read_calls() == []


def test_cli_option_requires_value_before_next_flag(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    stub_home.clear_calls()
    cases = [
        ["decide", "call-design-1", "--answer", "--release", "--home", str(stub_home.root)],
        [
            "defer",
            "call-design-1",
            "--until",
            "--reason",
            "later",
            "--home",
            str(stub_home.root),
        ],
        ["board", "--project", "--json", "--home", str(stub_home.root)],
        ["tui", "--refresh", "--all-decisions", "--home", str(stub_home.root)],
    ]
    for argv in cases:
        rc = cli_main(argv)
        assert rc == 2
        decoded = toon_format.decode(capsys.readouterr().out)
        assert "requires a value" in decoded["error"]
        assert isinstance(decoded["help"], list)
    assert stub_home.read_calls() == []

    parsed = parse_subcommand_args("board", ["--project=--dash"])
    assert parsed.options["project"] == "--dash"


def test_cli_script_probe_errors_are_structured(
    stub_home: StubHome,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    snapshot_script = stub_home.bin_dir / "fm-bearings-snapshot.sh"
    projects_file = stub_home.data_dir / "projects.md"
    original_is_file = Path.is_file

    def _deny_probe(self: Path) -> bool:
        if self in {snapshot_script, projects_file}:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_probe)
    rc_board = cli_main(["board", "--home", str(stub_home.root)])
    assert rc_board == 1
    decoded_board = toon_format.decode(capsys.readouterr().out)
    assert "Could not inspect Firstmate script" in decoded_board["error"]
    assert isinstance(decoded_board["help"], list)

    rc_doc = cli_main(["doctor", "--home", str(stub_home.root)])
    assert rc_doc == 1
    decoded_doc = toon_format.decode(capsys.readouterr().out)
    assert decoded_doc["checks"]["fm-bearings-snapshot.sh"] == "missing"
    assert decoded_doc["checks"]["projects_registry"] == "absent"
    assert decoded_doc["checks"]["snapshot"] == "skipped (missing scripts)"


def test_adaptive_bare_command_non_tty_prints_toon(
    stub_home: StubHome,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FM_HOME", str(stub_home.root))
    rc = cli_main([], is_tty=lambda: False)
    assert rc == 0
    out = capsys.readouterr().out
    decoded = toon_format.decode(out)
    assert decoded["home"] == "test-home/firstmate"
    assert decoded["counts"]["underway"] == 4


def test_board_json_and_filters(stub_home: StubHome, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(
        [
            "board",
            "--home",
            str(stub_home.root),
            "--project",
            "bearings-axi",
            "--json",
        ]
    )
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["underway"] == 1
    assert data["underway"][0]["id"] == "bearings-axi-v1"


def test_board_project_filter_matches_exact_project(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(
        [
            "board",
            "--home",
            str(stub_home.root),
            "--project",
            "example",
            "--json",
        ]
    )
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    for key in ("captains_call", "underway", "charted_next", "landed"):
        assert data[key] == []


def test_board_filtered_captain_column_omits_fleet_status(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    rc_column = cli_main(["board", "--home", str(stub_home.root), "--column", "underway", "--json"])
    assert rc_column == 0
    column_data = json.loads(capsys.readouterr().out)
    assert column_data["captains_call"] == []
    assert column_data["underway"]
    assert "captains_call_status" not in column_data

    rc_project = cli_main(
        ["board", "--home", str(stub_home.root), "--project", "example", "--json"]
    )
    assert rc_project == 0
    project_data = json.loads(capsys.readouterr().out)
    assert project_data["captains_call"] == []
    assert "captains_call_status" not in project_data

    rc_owner = cli_main(["board", "--home", str(stub_home.root), "--owner", "(nobody)", "--json"])
    assert rc_owner == 0
    owner_data = json.loads(capsys.readouterr().out)
    assert owner_data["captains_call"] == []
    assert "captains_call_status" not in owner_data

    stub_home.configure(snapshot_fixture="empty_unclear.json")
    rc_empty = cli_main(["board", "--home", str(stub_home.root), "--json"])
    assert rc_empty == 0
    empty_data = json.loads(capsys.readouterr().out)
    assert empty_data["captains_call"] == []
    assert empty_data["captains_call_status"] == ("No decisions recorded (coverage: 2/5 checked)")


def test_show_truncation_and_full(stub_home: StubHome, capsys: pytest.CaptureFixture[str]) -> None:
    long_body = "x" * 2000
    stub_home.configure(
        task_detail_text=(
            f'id: call-design-1\ntitle: "Long body task"\nstate: open\n'
            f'held: true\nhold_kind: captain\nbody: "{long_body}"\n'
        )
    )
    rc = cli_main(["show", "call-design-1", "--home", str(stub_home.root)])
    assert rc == 0
    decoded = toon_format.decode(capsys.readouterr().out)
    assert decoded["body_truncated"] is True
    assert decoded["body_total_chars"] == 2000

    rc_full = cli_main(["show", "call-design-1", "--full", "--home", str(stub_home.root)])
    assert rc_full == 0
    decoded_full = toon_format.decode(capsys.readouterr().out)
    assert "body_truncated" not in decoded_full
    assert len(decoded_full["body"]) == 2000


def test_doctor_surfaces_binding_query_failure(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    hold_script = stub_home.bin_dir / "fm-captain-hold.sh"
    hold_script.write_text("#!/definitely/missing/interpreter\n", encoding="utf-8")
    hold_script.chmod(0o755)
    rc = cli_main(["doctor", "--home", str(stub_home.root)])
    assert rc == 1
    decoded = toon_format.decode(capsys.readouterr().out)
    assert decoded["checks"]["reconcile_binding"].startswith("error:")
    assert any("Could not start Firstmate script" in problem for problem in decoded["problems"])
    assert not any("bind bearings-tui" in step for step in decoded.get("next_steps", []))


def test_decide_defer_projects_and_doctor(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    # decide
    rc = cli_main(
        [
            "decide",
            "call-design-1",
            "--answer",
            "Option A: Textual",
            "--home",
            str(stub_home.root),
        ]
    )
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    assert dec["status"] == "closed"

    # defer (omits --reason so it fetches existing hold_reason)
    rc_def = cli_main(
        [
            "defer",
            "call-design-1",
            "--until",
            "2026-12-31",
            "--home",
            str(stub_home.root),
        ]
    )
    assert rc_def == 0
    dec_def = toon_format.decode(capsys.readouterr().out)
    assert dec_def["status"] == "deferred"
    assert dec_def["until"] == "2026-12-31"

    # projects
    rc_proj = cli_main(["projects", "--home", str(stub_home.root)])
    assert rc_proj == 0
    dec_proj = toon_format.decode(capsys.readouterr().out)
    assert dec_proj["project_count"] == 6

    # doctor (always emits problem_count)
    rc_doc = cli_main(["doctor", "--home", str(stub_home.root)])
    dec_doc = toon_format.decode(capsys.readouterr().out)
    assert "problem_count" in dec_doc
    assert dec_doc["checks"]["fm-bearings-snapshot.sh"] == "ok"
    assert dec_doc["checks"]["snapshot"].startswith("ok")
    assert rc_doc in (0, 1)  # depends only on whether tasks-axi is on PATH in CI


def test_projects_command_sorts_by_latest_activity_with_real_snapshot_shape(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    stub_home.configure(
        snapshot_fixture="real_shape_fleet.json",
        task_list_fixture="real_shape_task_list.toon",
    )
    stub_home.clear_calls()
    rc = cli_main(["projects", "--home", str(stub_home.root)])
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    names = [row["name"] for row in dec["projects"]]
    assert names == [
        "alpha-service",
        "beta-cli",
        "bearings-axi",
        "local-lab",
        "manual-pr-repo",
        "legacy-proj",
    ]
    by_name = {row["name"]: (row["status"], row["latest_activity"]) for row in dec["projects"]}
    assert by_name == {
        "alpha-service": ("1 call · 1 underway · 1 next", "2026-12-20"),
        "beta-cli": ("2 call · 1 landed", "2026-12-18"),
        "bearings-axi": ("1 underway", "2026-12-20"),
        "local-lab": ("1 next", "2026-12-19"),
        "manual-pr-repo": ("1 landed", "2026-12-20"),
        "legacy-proj": ("-", "-"),
    }

    # Batched: exactly one fm-tasks-axi.sh list call, never per-card show calls
    task_calls = [c for c in stub_home.read_calls() if c["script"] == "fm-tasks-axi.sh"]
    assert len(task_calls) == 1
    assert task_calls[0]["argv"] == ["list", "--fields", "created,closed", "--limit", "1000"]


def test_recurring_command_toon_output_and_missing_file(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    # Missing recurring.toml -> calm status note, exit 0, zero subprocess calls
    stub_home.clear_calls()
    rc_missing = cli_main(["recurring", "--home", str(stub_home.root)])
    assert rc_missing == 0
    dec_missing = toon_format.decode(capsys.readouterr().out)
    assert dec_missing["job_count"] == 0
    assert dec_missing["jobs"] == []
    assert "No recurring jobs file found" in dec_missing["status"]
    assert stub_home.read_calls() == []

    # Valid recurring.toml with one present activity file and one missing activity file
    act_file = stub_home.root / "state" / "check.stamp"
    act_file.parent.mkdir(parents=True, exist_ok=True)
    act_file.write_text("ok\n", encoding="utf-8")
    (stub_home.root / "data" / "recurring.toml").write_text(
        """
[[job]]
id = "fleet-check"
name = "Fleet Health Check"
schedule = "Every 30m"
runner = "firstmate"
source = "bin/fm-check.sh"
project = "bearings-axi"
activity = "state/check.stamp"

[[job]]
id = "weekly-tidy"
name = "Weekly Tidy"
schedule = "Sundays 04:00"
runner = "launchd"
source = "com.example.tidy.plist"
activity = "state/absent.stamp"
""",
        encoding="utf-8",
    )

    rc = cli_main(["recurring", "--home", str(stub_home.root)])
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    assert dec["job_count"] == 2
    assert "status" not in dec
    assert dec["jobs"][0]["id"] == "fleet-check"
    assert dec["jobs"][0]["name"] == "Fleet Health Check"
    assert dec["jobs"][0]["schedule"] == "Every 30m"
    assert dec["jobs"][0]["runner"] == "firstmate"
    assert dec["jobs"][0]["project"] == "bearings-axi"
    assert dec["jobs"][0]["last_activity"] == "just now"
    assert dec["jobs"][1]["id"] == "weekly-tidy"
    assert dec["jobs"][1]["project"] == "-"
    assert dec["jobs"][1]["last_activity"] == "-"
    # Strictly read-only: no firstmate scripts invoked
    assert stub_home.read_calls() == []
