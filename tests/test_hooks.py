"""Tests for opt-in session-start hooks (`setup hooks`) and `context`."""

from __future__ import annotations

import json
import stat
import time
from pathlib import Path

import pytest
import toon_format

from bearings_axi.cli import main as cli_main
from bearings_axi.context import (
    MAX_CONTEXT_CAPTAINS_CALL,
    MAX_CONTEXT_SUMMARY_CHARS,
    context_document,
)
from bearings_axi.contracts import DEFAULT_CONTEXT_TIMEOUT, CliError
from bearings_axi.setup import (
    HOOK_OUTER_TIMEOUT_SECONDS,
    _read_snapshot,
    _write_text,
)

from .conftest import StubHome


def test_setup_hooks_project_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)

    # Pre-seed an unrelated Claude Code hook with mode 0644 to verify mode & entry preservation
    claude_settings = tmp_path / ".claude" / "settings.json"
    claude_settings.parent.mkdir(parents=True)
    claude_settings.write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {
                            "matcher": "startup",
                            "hooks": [{"type": "command", "command": "echo other"}],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    claude_settings.chmod(0o644)

    # 1. Dry-run does not write files
    rc_dry = cli_main(["setup", "hooks", "--dry-run"])
    assert rc_dry == 0
    dec_dry = toon_format.decode(capsys.readouterr().out)
    assert dec_dry["scope"] == "project"
    assert dec_dry["changed"] is False
    assert dec_dry["would_change"] is True
    assert not (tmp_path / ".codex" / "hooks.json").exists()
    assert not (tmp_path / ".opencode" / "plugins" / "bearings-axi.js").exists()

    # 2. Install creates all three targets and preserves unrelated hooks
    rc_inst = cli_main(["setup", "hooks"])
    assert rc_inst == 0
    dec_inst = toon_format.decode(capsys.readouterr().out)
    assert dec_inst["changed"] is True
    assert dec_inst["claude_code"] == "installed"
    assert dec_inst["codex"] == "installed"
    assert dec_inst["opencode"] == "installed"

    claude_doc = json.loads(claude_settings.read_text(encoding="utf-8"))
    assert stat.S_IMODE(claude_settings.stat().st_mode) == 0o644
    assert len(claude_doc["hooks"]["SessionStart"]) == 2
    assert claude_doc["hooks"]["SessionStart"][0]["hooks"][0]["command"] == "echo other"
    assert (
        "# bearings-axi:session-start"
        in (claude_doc["hooks"]["SessionStart"][1]["hooks"][0]["command"])
    )
    codex_doc = json.loads((tmp_path / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    assert (
        "# bearings-axi:session-start"
        in (codex_doc["hooks"]["SessionStart"][0]["hooks"][0]["command"])
    )
    plugin_text = (tmp_path / ".opencode" / "plugins" / "bearings-axi.js").read_text(
        encoding="utf-8"
    )
    assert plugin_text.startswith("// bearings-axi:managed-plugin\n")

    # 3. Idempotent re-run reports unchanged
    rc_idem = cli_main(["setup", "hooks"])
    assert rc_idem == 0
    dec_idem = toon_format.decode(capsys.readouterr().out)
    assert dec_idem["changed"] is False
    assert dec_idem["claude_code"] == "unchanged"
    assert dec_idem["codex"] == "unchanged"
    assert dec_idem["opencode"] == "unchanged"

    # 4. --status reports installed
    rc_status = cli_main(["setup", "hooks", "--status"])
    assert rc_status == 0
    dec_status = toon_format.decode(capsys.readouterr().out)
    assert dec_status["claude_code"] == "installed"
    assert dec_status["codex"] == "installed"
    assert dec_status["opencode"] == "installed"

    # 5. --uninstall removes bearings-axi entries and preserves unrelated hooks
    rc_un = cli_main(["setup", "hooks", "--uninstall"])
    assert rc_un == 0
    dec_un = toon_format.decode(capsys.readouterr().out)
    assert dec_un["changed"] is True
    assert dec_un["claude_code"] == "missing"
    assert dec_un["codex"] == "missing"
    assert dec_un["opencode"] == "missing"
    claude_after = json.loads(claude_settings.read_text(encoding="utf-8"))
    assert stat.S_IMODE(claude_settings.stat().st_mode) == 0o644
    assert len(claude_after["hooks"]["SessionStart"]) == 1
    assert claude_after["hooks"]["SessionStart"][0]["hooks"][0]["command"] == "echo other"
    assert not (tmp_path / ".opencode" / "plugins" / "bearings-axi.js").exists()


def test_setup_hooks_conflict_and_user_scope_env_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    claude_dir = tmp_path / "claude-cfg"
    codex_dir = tmp_path / "codex-cfg"
    opencode_dir = tmp_path / "opencode-cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.setenv("CODEX_HOME", str(codex_dir))
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(opencode_dir))

    # Pre-seed an unmanaged OpenCode plugin file
    unmanaged = opencode_dir / "plugins" / "bearings-axi.js"
    unmanaged.parent.mkdir(parents=True)
    unmanaged.write_text("// user custom plugin\n", encoding="utf-8")

    rc = cli_main(["setup", "hooks", "--user"])
    assert rc == 1
    dec = toon_format.decode(capsys.readouterr().out)
    assert dec["scope"] == "user"
    assert dec["claude_code"] == "installed"
    assert dec["codex"] == "installed"
    assert dec["opencode"] == "failed"
    assert unmanaged.read_text(encoding="utf-8") == "// user custom plugin\n"

    # --status reports conflict
    rc_st = cli_main(["setup", "hooks", "--user", "--status"])
    assert rc_st == 0
    dec_st = toon_format.decode(capsys.readouterr().out)
    assert dec_st["opencode"] == "conflict"


def test_setup_hooks_rejects_conflicting_flags_and_project_symlinks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc_bad = cli_main(["setup", "hooks", "--user", "--project"])
    assert rc_bad == 2
    assert "Choose one scope" in toon_format.decode(capsys.readouterr().out)["error"]

    rc_arg = cli_main(["setup", "other"])
    assert rc_arg == 2
    assert "Expected setup hooks" in toon_format.decode(capsys.readouterr().out)["error"]

    monkeypatch.chdir(tmp_path)
    real_dir = tmp_path / "outside"
    real_dir.mkdir()
    (tmp_path / ".claude").symlink_to(real_dir)
    rc_sym = cli_main(["setup", "hooks"])
    assert rc_sym == 1
    dec_sym = toon_format.decode(capsys.readouterr().out)
    assert dec_sym["claude_code"] == "failed"
    assert any("symbolic link" in err["error"] for err in dec_sym["errors"])


def test_setup_hooks_detects_intervening_edit(tmp_path: Path) -> None:
    target = tmp_path / ".claude" / "settings.json"
    target.parent.mkdir(parents=True)
    target.write_text('{"hooks": {}}\n', encoding="utf-8")
    target.chmod(0o644)

    snap = _read_snapshot(target)
    # Simulate a concurrent edit between plan and replace
    concurrent = '{"hooks": {"SessionStart": [{"matcher": "startup", "hooks": []}]}}\n'
    target.write_text(concurrent, encoding="utf-8")

    with pytest.raises(CliError) as exc:
        _write_text(target, '{"hooks": {"SessionStart": []}}\n', expected=snap)
    assert "changed while planning update" in exc.value.message
    assert target.read_text(encoding="utf-8") == concurrent
    assert stat.S_IMODE(target.stat().st_mode) == 0o644


def test_context_command_unconfigured_fleet_and_project_scoped(
    stub_home: StubHome,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("FM_HOME", raising=False)
    monkeypatch.chdir(tmp_path)

    rc_un = cli_main(["context"])
    assert rc_un == 0
    dec_un = toon_format.decode(capsys.readouterr().out)
    assert dec_un["tool"] == "bearings-axi"
    assert dec_un["configured"] is False
    assert dec_un["ready"] is False

    # Unmatched cwd -> fleet scope
    rc_fleet = cli_main(["context", "--home", str(stub_home.root)])
    assert rc_fleet == 0
    dec_fleet = toon_format.decode(capsys.readouterr().out)
    assert dec_fleet["tool"] == "bearings-axi"
    assert dec_fleet["configured"] is True
    assert dec_fleet["ready"] is True
    assert dec_fleet["scope"] == "fleet"
    assert dec_fleet["counts"]["underway"] == 4
    assert isinstance(dec_fleet["help"], list)

    # Matched registered project directory -> project scope with fleet counts
    proj_dir = tmp_path / "bearings-axi"
    proj_dir.mkdir()
    monkeypatch.chdir(proj_dir)
    rc_proj = cli_main(["context", "--home", str(stub_home.root)])
    assert rc_proj == 0
    dec_proj = toon_format.decode(capsys.readouterr().out)
    assert dec_proj["scope"] == "project"
    assert dec_proj["project"] == "bearings-axi"
    assert dec_proj["counts"]["underway"] == 1
    assert dec_proj["fleet_counts"]["underway"] == 4
    assert any("--project bearings-axi" in line for line in dec_proj["help"])


def test_context_bounds_rows_summary_and_timeout(
    stub_home: StubHome,
    tmp_path: Path,
) -> None:
    assert DEFAULT_CONTEXT_TIMEOUT < 5.0
    assert HOOK_OUTER_TIMEOUT_SECONDS <= 5.0
    many_calls = [
        {
            "id": f"call-{idx}",
            "key": f"call-{idx}",
            "verb": "captain-hold",
            "summary": f"Decision {idx}: " + ("long text " * 30),
            "owner": "(main)",
        }
        for idx in range(20)
    ]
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
                "decisions_open": many_calls,
                "landed": [],
                "gates": [],
                "reports": [],
                "recorded_prs": [],
                "omitted": [],
            }
        )
    )
    doc = context_document({}, home_opt=str(stub_home.root), cwd=tmp_path)
    assert doc["ready"] is True
    calls = doc["captains_call"]
    assert isinstance(calls, list)
    assert len(calls) == MAX_CONTEXT_CAPTAINS_CALL
    assert doc["captains_call_omitted"] == 20 - MAX_CONTEXT_CAPTAINS_CALL
    assert all(len(row["summary"]) <= MAX_CONTEXT_SUMMARY_CHARS for row in calls)


def test_context_fails_open_within_hook_budget_when_snapshot_hangs(
    stub_home: StubHome,
    tmp_path: Path,
) -> None:
    stub_home.configure(snapshot_delay=10.0)
    started = time.monotonic()
    doc = context_document({}, home_opt=str(stub_home.root), cwd=tmp_path)
    elapsed = time.monotonic() - started
    assert doc["configured"] is True
    assert doc["ready"] is False
    assert elapsed < 5.0


def test_context_project_scope_resolves_task_metadata(
    stub_home: StubHome,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stub_home.configure(
        snapshot_fixture="real_shape_fleet.json",
        task_list_fixture="real_shape_task_list.toon",
    )
    alpha_dir = tmp_path / "alpha-service"
    alpha_dir.mkdir()
    monkeypatch.chdir(alpha_dir)
    rc_alpha = cli_main(["context", "--home", str(stub_home.root)])
    assert rc_alpha == 0
    dec_alpha = toon_format.decode(capsys.readouterr().out)
    assert dec_alpha["scope"] == "project"
    assert dec_alpha["project"] == "alpha-service"
    assert dec_alpha["counts"]["captains_call"] == 1
    assert dec_alpha["counts"]["charted_next"] == 1
    assert [row["id"] for row in dec_alpha["captains_call"]] == ["call-alpha-1"]
    assert any("--project alpha-service" in line for line in dec_alpha["help"])

    beta_dir = tmp_path / "beta-cli"
    beta_dir.mkdir()
    monkeypatch.chdir(beta_dir)
    rc_beta = cli_main(["context", "--home", str(stub_home.root)])
    assert rc_beta == 0
    dec_beta = toon_format.decode(capsys.readouterr().out)
    assert dec_beta["scope"] == "project"
    assert dec_beta["project"] == "beta-cli"
    assert dec_beta["counts"]["captains_call"] == 2
    assert dec_beta["counts"]["landed"] == 1


def test_context_expands_truncated_surfaces_for_project_and_fleet_counts(
    stub_home: StubHome,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    full_snapshot = {
        "schema": "fm-bearings.v1",
        "home": "test-home/firstmate",
        "generated": "2026-12-20T14:04:22Z",
        "contributions": {"checked": 0, "known": 0, "captain": []},
        "decisions_open": [
            {
                "id": "call-alpha-1",
                "key": "call-alpha-1",
                "verb": "decide",
                "summary": "Confirm alpha rollout window",
                "owner": "(main)",
            }
        ],
        "in_flight": [],
        "gates": [
            {
                "id": "gate-alpha-1",
                "title": "Queued alpha migration",
                "owner": "(main)",
                "reason": "queued",
                "filed": "2026-12-17",
            }
        ],
        "landed": [
            {
                "id": "landed-alpha-1",
                "what": "Landed alpha parser",
                "artifact": "local main",
                "owner": "(main)",
            }
        ],
        "secondmates": [],
        "secondmate_reconcile": [],
        "reports": [],
        "recorded_prs": [],
        "omitted": [],
    }
    truncated_snapshot = {
        **full_snapshot,
        "decisions_open": [],
        "gates": [],
        "landed": [],
        "omitted": [
            {"surface": "decisions_open showing 0 of 1", "reveal": "--all-decisions"},
            {"surface": "charted_next showing 0 of 1", "reveal": "--all-queued"},
            {"surface": "landed showing 0 of 1", "reveal": "--all-landed"},
        ],
    }
    task_list_text = (
        "count: 3 of 3 total\n"
        "tasks[3]{id,state,kind,repo,title,created,closed}:\n"
        '  call-alpha-1,held,ship,alpha-service,"Confirm alpha rollout window",2026-12-19,"-"\n'
        '  gate-alpha-1,queued,ship,alpha-service,"Queued alpha migration",2026-12-17,"-"\n'
        '  landed-alpha-1,done,ship,alpha-service,"Landed alpha parser",2026-12-14,2026-12-20\n'
        "help[2]:\n"
        "  - tasks-axi show <id>\n"
        "  - tasks-axi list --state in_flight\n"
    )
    stub_home.configure(
        snapshot_raw=json.dumps(full_snapshot),
        snapshot_truncated_raw=json.dumps(truncated_snapshot),
        task_list_text=task_list_text,
    )
    alpha_dir = tmp_path / "alpha-service"
    alpha_dir.mkdir()
    monkeypatch.chdir(alpha_dir)
    rc = cli_main(["context", "--home", str(stub_home.root)])
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    assert dec["scope"] == "project"
    assert dec["project"] == "alpha-service"
    assert dec["counts"]["captains_call"] == 1
    assert dec["counts"]["charted_next"] == 1
    assert dec["counts"]["landed"] == 1
    assert dec["fleet_counts"]["captains_call"] == 1
    assert dec["fleet_counts"]["charted_next"] == 1
    assert dec["fleet_counts"]["landed"] == 1
    assert [row["id"] for row in dec["captains_call"]] == ["call-alpha-1"]


def test_context_normalizes_malformed_contribution_counts(
    stub_home: StubHome,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stub_home.configure(
        snapshot_raw=json.dumps(
            {
                "schema": "fm-bearings.v1",
                "home": "test-home/firstmate",
                "generated": "2026-12-20T14:04:22Z",
                "contributions": {"checked": "n/a", "known": 1},
                "in_flight": [],
                "decisions_open": [],
                "landed": [],
                "gates": [],
                "secondmates": [],
                "secondmate_reconcile": [],
                "reports": [],
                "recorded_prs": [],
                "omitted": [],
            }
        )
    )
    rc = cli_main(["context", "--home", str(stub_home.root)])
    assert rc == 0
    dec = toon_format.decode(capsys.readouterr().out)
    assert dec["configured"] is True
    assert dec["ready"] is True
    assert dec["counts"]["captains_call"] == 0
