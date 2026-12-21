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
        assert out == f"{VERSION}\n"

    rc_extra = cli_main(["--version", "extra"])
    assert rc_extra == 2
    decoded = toon_format.decode(capsys.readouterr().out)
    assert "takes no further arguments" in decoded["error"]


def test_help_flags(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["--help"]) == 0
    assert "Terminal Kanban TUI" in capsys.readouterr().out

    for cmd in (
        "tui",
        "board",
        "show",
        "decide",
        "defer",
        "projects",
        "recurring",
        "doctor",
        "setup",
        "context",
    ):
        assert cli_main([cmd, "--help"]) == 0
        out = capsys.readouterr().out
        assert f"bearings-axi {cmd}" in out
        assert "Examples:" in out
        example_lines = [
            line.strip()
            for line in out.split("Examples:", 1)[1].splitlines()
            if line.strip().startswith("bearings-axi ")
        ]
        assert len(example_lines) >= 2


def test_unknown_flag_and_invalid_usage_exit_2(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["board", "--home", str(stub_home.root), "--bogus-flag"])
    assert rc == 2
    decoded = toon_format.decode(capsys.readouterr().out)
    assert "Unknown option" in decoded["error"]
    assert isinstance(decoded["help"], list)
    assert any("Valid flags for board:" in line and "--fields" in line for line in decoded["help"])

    # Repeated value option fails loud instead of silently overwriting
    rc_rep = cli_main(
        ["board", "--home", str(stub_home.root), "--project", "alpha", "--project", "beta"]
    )
    assert rc_rep == 2
    decoded_rep = toon_format.decode(capsys.readouterr().out)
    assert "Repeated option --project" in decoded_rep["error"]
    assert any("Valid flags for board:" in line for line in decoded_rep["help"])

    # Repeated --opt=val also fails loud
    rc_rep_eq = cli_main(["board", "--project=alpha", "--project=beta"])
    assert rc_rep_eq == 2
    decoded_rep_eq = toon_format.decode(capsys.readouterr().out)
    assert "Repeated option --project" in decoded_rep_eq["error"]

    # Repeated boolean switch fails loud
    rc_rep_sw = cli_main(["board", "--json", "--json"])
    assert rc_rep_sw == 2
    decoded_rep_sw = toon_format.decode(capsys.readouterr().out)
    assert "Repeated flag --json" in decoded_rep_sw["error"]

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
    assert isinstance(decoded["bin"], str) and decoded["bin"]
    assert "Firstmate" in decoded["description"]
    assert decoded["home"] == "test-home/firstmate"
    assert decoded["counts"]["underway"] == 4
    assert isinstance(decoded["help"], list)
    assert "next_steps" not in decoded


def test_bare_non_tty_unconfigured_home_exits_0(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("FM_HOME", raising=False)
    rc = cli_main([], is_tty=lambda: False)
    assert rc == 0
    decoded = toon_format.decode(capsys.readouterr().out)
    assert isinstance(decoded["bin"], str) and decoded["bin"]
    assert "Firstmate" in decoded["description"]
    assert decoded["configured"] is False
    assert "FM_HOME" in decoded["status"]
    assert any("FM_HOME" in line for line in decoded["help"])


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
    assert not any("bind bearings-tui" in step for step in decoded.get("help", []))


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


def test_malformed_contribution_counts_do_not_crash_board_callers(
    stub_home: StubHome,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stub_home.configure(
        snapshot_raw=json.dumps(
            {
                "schema": "fm-bearings.v1",
                "home": "test-home/firstmate",
                "generated": "2026-12-20T14:04:22Z",
                "contributions": {"checked": "n/a", "known": 1},
                "decisions_open": [],
                "in_flight": [],
                "gates": [],
                "landed": [],
                "secondmates": [],
                "secondmate_reconcile": [],
                "reports": [],
                "recorded_prs": [],
                "omitted": [],
            }
        )
    )
    rc_board = cli_main(["board", "--home", str(stub_home.root), "--json"])
    assert rc_board == 0
    board_doc = json.loads(capsys.readouterr().out)
    assert board_doc["counts"]["captains_call"] == 0

    monkeypatch.setenv("FM_HOME", str(stub_home.root))
    rc_home = cli_main([], is_tty=lambda: False)
    assert rc_home == 0
    home_doc = toon_format.decode(capsys.readouterr().out)
    assert home_doc["home"] == "test-home/firstmate"
    assert home_doc["counts"]["captains_call"] == 0

    rc_projects = cli_main(["projects", "--home", str(stub_home.root)])
    assert rc_projects == 0
    projects_doc = toon_format.decode(capsys.readouterr().out)
    assert "snapshot_warning" not in projects_doc


def test_decide_release_already_released_is_skipped_noop(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    stub_home.configure(
        hold_rc=1,
        hold_stdout="skipped: call-underway-1 (already released)",
    )
    rc = cli_main(
        [
            "decide",
            "call-underway-1",
            "--answer",
            "Proceed with rollout",
            "--release",
            "--home",
            str(stub_home.root),
        ]
    )
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    assert dec["status"] == "skipped"
    assert dec["action"] == "release"
    assert dec["message"] == "skipped: call-underway-1 (already released)"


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
    # Default schema is 4 fields
    assert list(dec["jobs"][0].keys()) == ["id", "name", "schedule", "last_activity"]
    assert dec["jobs"][0]["id"] == "fleet-check"
    assert dec["jobs"][0]["name"] == "Fleet Health Check"
    assert dec["jobs"][0]["schedule"] == "Every 30m"
    assert dec["jobs"][0]["last_activity"] == "just now"
    assert dec["jobs"][1]["id"] == "weekly-tidy"
    assert dec["jobs"][1]["last_activity"] == "-"

    # Explicit --fields unlocks extra columns
    rc_fields = cli_main(
        [
            "recurring",
            "--home",
            str(stub_home.root),
            "--fields",
            "id,runner,project,source",
        ]
    )
    assert rc_fields == 0
    dec_fields = toon_format.decode(capsys.readouterr().out)
    assert dec_fields["jobs"][0] == {
        "id": "fleet-check",
        "runner": "firstmate",
        "project": "bearings-axi",
        "source": "bin/fm-check.sh",
    }
    assert dec_fields["jobs"][1]["project"] == "-"
    # Strictly read-only: no firstmate scripts invoked
    assert stub_home.read_calls() == []


def test_fields_on_board_projects_and_recurring_validation(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    # Default projects schema is 4 fields
    rc_proj = cli_main(["projects", "--home", str(stub_home.root)])
    assert rc_proj == 0
    dec_proj = toon_format.decode(capsys.readouterr().out)
    assert list(dec_proj["projects"][0].keys()) == ["name", "status", "latest_activity", "mode"]

    # Explicit --fields on projects
    rc_proj_f = cli_main(
        ["projects", "--home", str(stub_home.root), "--fields", "name,yolo,forge,pr,branch"]
    )
    assert rc_proj_f == 0
    dec_proj_f = toon_format.decode(capsys.readouterr().out)
    assert list(dec_proj_f["projects"][0].keys()) == ["name", "yolo", "forge", "pr", "branch"]

    # Explicit --fields on board (also projects warning cards)
    stub_home.configure(snapshot_fixture="warnings_fleet.json")
    rc_warn_f = cli_main(["board", "--home", str(stub_home.root), "--fields", "id,owner", "--json"])
    assert rc_warn_f == 0
    dec_warn_f = json.loads(capsys.readouterr().out)
    assert dec_warn_f["warnings"]
    assert all(list(row.keys()) == ["id", "owner"] for row in dec_warn_f["warnings"])

    # board --help lists valid --fields names derived from shared specs
    assert cli_main(["board", "--help"]) == 0
    board_help = capsys.readouterr().out
    assert "pr_url" in board_help and "activity_at" in board_help

    stub_home.configure(snapshot_fixture="active_fleet.json")
    rc_board_f = cli_main(
        ["board", "--home", str(stub_home.root), "--fields", "id,owner,state", "--json"]
    )
    assert rc_board_f == 0
    dec_board_f = json.loads(capsys.readouterr().out)
    assert list(dec_board_f["underway"][0].keys()) == ["id", "owner", "state"]

    # Unknown --fields fails loud with exit 2 before calling scripts
    stub_home.clear_calls()
    for cmd in ("board", "projects", "recurring"):
        rc_bad = cli_main([cmd, "--home", str(stub_home.root), "--fields", "id,bogus_col"])
        assert rc_bad == 2
        dec_bad = toon_format.decode(capsys.readouterr().out)
        assert "bogus_col" in dec_bad["error"]
        assert any(f"Valid --fields for {cmd}:" in line for line in dec_bad["help"])
    assert stub_home.read_calls() == []


def test_board_contextual_help_adapts_and_carries_filters(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    home_str = str(stub_home.root)
    # Filtered board with matches carries forward --home and --project
    rc = cli_main(
        [
            "board",
            "--home",
            home_str,
            "--project",
            "bearings-axi",
            "--column",
            "underway",
            "--json",
        ]
    )
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert "next_steps" not in data
    assert isinstance(data["help"], list)
    assert any(f"--home {home_str}" in line for line in data["help"])
    # No captain's call items in underway-only filter -> no decide suggestion
    assert not any("bearings-axi decide" in line for line in data["help"])

    # Empty filtered board with expansion flag preserves scope + expansion on filter reset
    rc_empty_f = cli_main(
        [
            "board",
            "--home",
            home_str,
            "--project",
            "nonexistent",
            "--all-queued",
            "--json",
        ]
    )
    assert rc_empty_f == 0
    data_empty_f = json.loads(capsys.readouterr().out)
    assert any(
        line == f"bearings-axi board --home {home_str} --all-queued"
        for line in data_empty_f["help"]
    )

    # Active fleet has both a close-only call and a live (also_underway) call -> both decide forms
    rc_active = cli_main(["board", "--home", home_str, "--json"])
    assert rc_active == 0
    data_active = json.loads(capsys.readouterr().out)
    assert any('--answer "<decision>" --release' in line for line in data_active["help"])
    assert any(
        '--answer "<decision>"' in line and "--release" not in line for line in data_active["help"]
    )
    # Non-truncation omitted surfaces (bodies, live PRs) must NOT trigger --all-decisions
    assert not any("--all-decisions" in line for line in data_active["help"])

    # Remote-only secondmate cards must NOT suggest CLI show or decide
    stub_home.configure(snapshot_fixture="multi_home.json")
    rc_remote = cli_main(["board", "--home", home_str, "--json"])
    assert rc_remote == 0
    data_remote = json.loads(capsys.readouterr().out)
    assert not any("bearings-axi show" in line for line in data_remote["help"])
    assert not any("bearings-axi decide" in line for line in data_remote["help"])

    # Truncation suggestion respects --column and carries forward active expansion flags
    stub_home.configure(
        snapshot_raw=json.dumps(
            {
                "schema": "fm-bearings.v1",
                "home": "test-home/firstmate",
                "generated": "2026-12-20T14:04:22Z",
                "prs": "omitted",
                "contributions": {"known": 0, "checked": 0, "complete": True, "captain": []},
                "in_flight": [],
                "secondmates": [],
                "secondmate_reconcile": [],
                "decisions_open": [],
                "landed": [
                    {
                        "id": "landed-1",
                        "what": "Shipped feature",
                        "artifact": "local main",
                        "owner": "(main)",
                    }
                ],
                "gates": [],
                "reports": [],
                "recorded_prs": [],
                "omitted": [
                    {"surface": "decisions_open showing 5 of 10", "reveal": "--all-decisions"},
                    {"surface": "landed showing 5 of 12", "reveal": "--all-landed"},
                ],
            }
        )
    )
    rc_trunc = cli_main(
        [
            "board",
            "--home",
            home_str,
            "--column",
            "landed",
            "--all-queued",
            "--json",
        ]
    )
    assert rc_trunc == 0
    data_trunc = json.loads(capsys.readouterr().out)
    assert not any("--all-decisions" in line for line in data_trunc["help"])
    assert any(
        line == f"bearings-axi board --home {home_str} --column landed --all-queued --all-landed"
        for line in data_trunc["help"]
    )

    # Empty unfiltered board adapts to empty columns
    stub_home.configure(snapshot_raw=None, snapshot_fixture="empty_clear.json")
    rc_empty = cli_main(["board", "--home", home_str, "--json"])
    assert rc_empty == 0
    data_empty = json.loads(capsys.readouterr().out)
    assert not any("bearings-axi decide" in line for line in data_empty["help"])
    assert any(f"bearings-axi projects --home {home_str}" in line for line in data_empty["help"])
