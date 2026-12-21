"""Behavioral tests for generated session-start hook and OpenCode plugin artifacts."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import toon_format

from bearings_axi._version import VERSION
from bearings_axi.cli import main as cli_main


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def test_setup_hooks_records_absolute_command_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    marker = tmp_path / "hook-ran.txt"
    executable = tmp_path / "venv" / "bin" / "bearings-axi"
    _write_executable(
        executable,
        f"#!/bin/sh\nprintf '%s' \"$PWD\" > {shlex.quote(str(marker))}\n",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", [str(executable)])
    monkeypatch.setenv("PATH", str(executable.parent))
    rc = cli_main(["setup", "hooks"])
    assert rc == 0
    capsys.readouterr()

    claude_doc = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    command = claude_doc["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert shlex.split(command)[0] == str(executable)

    run_dir = tmp_path / "project"
    run_dir.mkdir()
    env = {"PATH": "/usr/bin:/bin"}
    completed = subprocess.run(command, shell=True, cwd=run_dir, env=env, check=False)
    assert completed.returncode == 0
    assert marker.read_text(encoding="utf-8") == str(run_dir)


def test_setup_hooks_refuses_disposable_environment_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    disposable_paths = (
        tmp_path
        / ".cache"
        / "uv"
        / "environments-v2"
        / "bearings-axi-abc"
        / "bin"
        / "bearings-axi",
        tmp_path / ".cache" / "pipx" / "run-abc" / "bin" / "bearings-axi",
    )
    for executable in disposable_paths:
        _write_executable(executable, "#!/bin/sh\n")
        monkeypatch.setattr("sys.argv", [str(executable)])
        monkeypatch.setenv("PATH", str(executable.parent))
        rc = cli_main(["setup", "hooks"])
        assert rc == 1
        decoded = toon_format.decode(capsys.readouterr().out)
        assert "persistent install" in decoded["error"]
        assert f"uv tool install bearings-axi=={VERSION}" in decoded["help"]
        assert f"pipx install bearings-axi=={VERSION}" in decoded["help"]
        assert not (tmp_path / ".claude" / "settings.json").exists()
        assert not (tmp_path / ".codex" / "hooks.json").exists()
        assert not (tmp_path / ".opencode" / "plugins" / "bearings-axi.js").exists()

    rc_dry = cli_main(["setup", "hooks", "--dry-run"])
    assert rc_dry == 0
    dec_dry = toon_format.decode(capsys.readouterr().out)
    assert dec_dry["would_change"] is True
    assert dec_dry["changed"] is False
    assert not (tmp_path / ".claude" / "settings.json").exists()

    rc_status = cli_main(["setup", "hooks", "--status"])
    assert rc_status == 0
    dec_status = toon_format.decode(capsys.readouterr().out)
    assert dec_status["claude_code"] == "missing"


def test_setup_hooks_allows_uninstall_from_disposable_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    persistent = tmp_path / "venv" / "bin" / "bearings-axi"
    _write_executable(persistent, "#!/bin/sh\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", [str(persistent)])
    monkeypatch.setenv("PATH", str(persistent.parent))
    rc_inst = cli_main(["setup", "hooks"])
    assert rc_inst == 0
    capsys.readouterr()
    assert (tmp_path / ".claude" / "settings.json").exists()

    disposable = (
        tmp_path / ".cache" / "uv" / "environments-v2" / "bearings-axi-abc" / "bin" / "bearings-axi"
    )
    _write_executable(disposable, "#!/bin/sh\n")
    monkeypatch.setattr("sys.argv", [str(disposable)])
    monkeypatch.setenv("PATH", str(disposable.parent))
    rc_un = cli_main(["setup", "hooks", "--uninstall"])
    assert rc_un == 0
    dec_un = toon_format.decode(capsys.readouterr().out)
    assert dec_un["changed"] is True
    claude_after = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    codex_after = json.loads((tmp_path / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    assert not claude_after.get("hooks", {}).get("SessionStart")
    assert not codex_after.get("hooks", {}).get("SessionStart")
    assert not (tmp_path / ".opencode" / "plugins" / "bearings-axi.js").exists()


def test_opencode_plugin_uses_session_location_and_location_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required to execute the generated OpenCode plugin")

    log = tmp_path / "calls.log"
    executable = tmp_path / "bin" / "bearings-axi"
    _write_executable(
        executable,
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$PWD\" >> {shlex.quote(str(log))}\n"
        "printf 'context:%s' \"${PWD##*/}\"\n",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", [str(executable)])
    monkeypatch.setenv("PATH", str(executable.parent))
    rc = cli_main(["setup", "hooks"])
    assert rc == 0
    capsys.readouterr()

    plugin_source = tmp_path / ".opencode" / "plugins" / "bearings-axi.js"
    plugin_copy = tmp_path / "bearings-axi.mjs"
    plugin_copy.write_text(plugin_source.read_text(encoding="utf-8"), encoding="utf-8")

    dir_a = tmp_path / "alpha-service"
    dir_b = tmp_path / "beta-cli"
    dir_a.mkdir()
    dir_b.mkdir()
    harness = tmp_path / "harness.mjs"
    harness.write_text(
        """
import { pathToFileURL } from "node:url"

const [pluginPath, loadDirArg, eventsArg] = process.argv.slice(2)
const events = JSON.parse(eventsArg)
const sessionDirs = new Map()
const { default: plugin } = await import(pathToFileURL(pluginPath).href)
let handler = null
const ctx = {
  location: { directory: loadDirArg },
  session: {
    async get({ sessionID }) {
      return { id: sessionID, location: { directory: sessionDirs.get(sessionID) } }
    },
    async hook(name, callback) {
      if (name === "context") handler = callback
      return { dispose() {} }
    },
  },
}
await plugin.setup(ctx)
const results = []
for (const event of events) {
  sessionDirs.set(event.sessionID, event.directory)
  const current = { sessionID: event.sessionID, system: [] }
  await handler(current)
  results.push(current.system.map((part) => part.text).join("|"))
}
process.stdout.write(JSON.stringify(results))
""".lstrip(),
        encoding="utf-8",
    )
    events = [
        {"sessionID": "s1", "directory": str(dir_a)},
        {"sessionID": "s1", "directory": str(dir_b)},
        {"sessionID": "s2", "directory": str(dir_a)},
        {"sessionID": "s1", "directory": str(dir_b)},
    ]
    completed = subprocess.run(
        [
            node,
            str(harness),
            str(plugin_copy),
            str(tmp_path / "plugin-load-location"),
            json.dumps(events),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        check=True,
    )
    assert json.loads(completed.stdout) == [
        "context:alpha-service",
        "context:beta-cli",
        "context:alpha-service",
        "context:beta-cli",
    ]
    assert log.read_text(encoding="utf-8").splitlines() == [
        str(dir_a),
        str(dir_b),
        str(dir_a),
    ]
