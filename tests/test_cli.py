"""CLI and AXI compliance tests for bearings-axi (100% offline)."""

from __future__ import annotations

import json

import pytest
import toon_format

from bearings_axi._entry import main as entry_main
from bearings_axi._version import VERSION
from bearings_axi.cli import main as cli_main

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

    for cmd in ("tui", "board", "show", "decide", "defer", "projects", "doctor"):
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


def test_projects_command_sorts_by_latest_activity(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    snap = {
        "schema": "fm-bearings.v1",
        "home": "test-home",
        "generated": "2026-12-20T16:00:00Z",
        "in_flight": [
            {
                "id": "b-1",
                "repo": "beta-cli",
                "name": "Beta work",
                "updated_at": "2026-12-20T15:00:00Z",
            },
            {
                "id": "a-1",
                "repo": "alpha-service",
                "name": "Alpha work",
                "updated_at": "2026-12-20T10:00:00Z",
            },
        ],
        "gates": [
            {
                "id": "g-1",
                "repo": "bearings-axi",
                "title": "Bearings gate",
                "reason": "queued",
                "filed": "2026-12-19",
            },
        ],
        "decisions_open": [],
        "landed": [],
    }
    stub_home.configure(snapshot_raw=json.dumps(snap))
    rc = cli_main(["projects", "--home", str(stub_home.root)])
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    names = [row["name"] for row in dec["projects"]]
    assert names[:3] == ["beta-cli", "alpha-service", "bearings-axi"]
    # Zero-card projects come last, alphabetically
    assert names[3:] == sorted(names[3:], key=str.lower)
    assert dec["projects"][0]["active_cards"] == 1
    assert dec["projects"][0]["latest_activity"] == "2026-12-20T15:00:00Z"
