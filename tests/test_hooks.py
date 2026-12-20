"""Tests for opt-in session-start hooks (`setup hooks`) and `context`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import toon_format

from bearings_axi.cli import main as cli_main

from .conftest import StubHome


def test_setup_hooks_project_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)

    # Pre-seed an unrelated Claude Code hook to verify preservation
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


def test_context_command_unconfigured_and_configured(
    stub_home: StubHome,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("FM_HOME", raising=False)
    rc_un = cli_main(["context"])
    assert rc_un == 0
    dec_un = toon_format.decode(capsys.readouterr().out)
    assert dec_un["tool"] == "bearings-axi"
    assert dec_un["configured"] is False
    assert dec_un["ready"] is False

    rc_ok = cli_main(["context", "--home", str(stub_home.root)])
    assert rc_ok == 0
    dec_ok = toon_format.decode(capsys.readouterr().out)
    assert dec_ok["tool"] == "bearings-axi"
    assert dec_ok["configured"] is True
    assert dec_ok["ready"] is True
    assert dec_ok["counts"]["underway"] == 4
    assert isinstance(dec_ok["help"], list)
