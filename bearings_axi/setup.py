"""Opt-in session-start hook and plugin installer."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ._version import VERSION
from .contracts import (
    PROG,
    CliError,
    ExitCode,
    ParsedCommand,
    failure,
    usage_error,
)
from .paths import display_path

_MARKER = "# bearings-axi:session-start"
_PLUGIN_FILE = "bearings-axi.js"
_PLUGIN_MARKER = "// bearings-axi:managed-plugin"
_MATCHER = "startup|resume"

HOOK_OUTER_TIMEOUT_SECONDS = 5

_OPENCODE_PLUGIN = """\
// bearings-axi:managed-plugin
// Managed by `bearings-axi setup hooks`. Run setup again instead of editing this file.
//
// An OpenCode V2 plugin, written against the plugin API at
// https://opencode.ai/docs/build/plugins/server. It imports nothing from
// @opencode/plugin, so OpenCode loads it without an install.
//
// Once per session and working directory it runs `bearings-axi context` and
// adds that compact Firstmate board summary to the session's system
// instructions. A failed or timed-out run adds nothing.
import { execFile } from "node:child_process"

const command = __BEARINGS_AXI_COMMAND__

function readiness(cwd) {
  return new Promise((resolve) => {
    execFile(command, ["context"], { cwd, encoding: "utf8", timeout: 5000 }, (error, stdout) => {
      resolve(error ? "" : String(stdout).trim())
    })
  })
}

async function sessionDirectory(ctx, sessionID) {
  try {
    const session = await ctx.session.get({ sessionID })
    const directory = session?.location?.directory
    return typeof directory === "string" ? directory : ""
  } catch {
    return ""
  }
}

export default {
  id: "bearings-axi",
  async setup(ctx) {
    const readinessByLocation = new Map()
    await ctx.session.hook("context", async (event) => {
      const directory = await sessionDirectory(ctx, event.sessionID)
      if (!directory) return
      const cacheKey = JSON.stringify([event.sessionID, directory])
      if (!readinessByLocation.has(cacheKey)) {
        readinessByLocation.set(cacheKey, readiness(directory))
      }
      const text = await readinessByLocation.get(cacheKey)
      if (text) {
        event.system.push({ type: "text", text })
      }
    })
  },
}
"""


@dataclass(frozen=True)
class _FileSnapshot:
    """Snapshot of a hook target captured before planning an edit."""

    exists: bool
    mode: int | None = None
    content: str | None = None


def _command_path(environ: Mapping[str, str]) -> Path:
    raw = sys.argv[0]
    if not os.path.isabs(raw):
        raw = shutil.which(raw, path=environ.get("PATH", os.defpath)) or raw
    return Path(raw).absolute()


def _portable_command(environ: Mapping[str, str]) -> str:
    return str(_command_path(environ))


def _normalized_path(raw: str | Path) -> Path | None:
    try:
        return Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _is_disposable_environment(executable: Path, environ: Mapping[str, str]) -> bool:
    candidates = [executable]
    resolved = _normalized_path(executable)
    if resolved is not None and resolved != executable:
        candidates.append(resolved)

    cache_roots: list[Path] = []
    for raw in (environ.get("UV_CACHE_DIR"), environ.get("PIPX_VENV_CACHEDIR")):
        if raw:
            root = _normalized_path(raw)
            if root is not None:
                cache_roots.append(root)
    home_raw = environ.get("HOME")
    home = _normalized_path(home_raw if home_raw else Path.home())
    pipx_home_raw = environ.get("PIPX_HOME")
    if pipx_home_raw:
        pipx_home = _normalized_path(pipx_home_raw)
        if pipx_home is not None:
            cache_roots.append(pipx_home / ".cache")
    if home is not None:
        cache_roots.extend(
            (
                home / ".cache" / "uv",
                home / "Library" / "Caches" / "uv",
                home / ".cache" / "pipx",
                home / "Library" / "Caches" / "pipx",
            )
        )
    xdg_cache_raw = environ.get("XDG_CACHE_HOME")
    if xdg_cache_raw:
        xdg_cache = _normalized_path(xdg_cache_raw)
        if xdg_cache is not None:
            cache_roots.extend((xdg_cache / "uv", xdg_cache / "pipx"))

    for candidate in candidates:
        normalized = _normalized_path(candidate)
        if normalized is None:
            normalized = candidate.absolute()
        if any(normalized == root or normalized.is_relative_to(root) for root in cache_roots):
            return True
        parts = [part.lower() for part in normalized.parts]
        for part in parts:
            if part.startswith(("environments-v", "archive-v")):
                return True
            if "cache" in part and ("uv" in part or "pipx" in part):
                return True
            if part in {"uvx", "pipx-run"} or part.startswith(("uvx-", "pipx-run-")):
                return True
        if any("cache" in part for part in parts) and any(
            part in {"uv", "pipx", "uvx"} for part in parts
        ):
            return True
    return False


def _hook_command(environ: Mapping[str, str]) -> str:
    return f"{shlex.quote(_portable_command(environ))} context 2>/dev/null || true {_MARKER}"


def _opencode_plugin(environ: Mapping[str, str]) -> str:
    command = json.dumps(_portable_command(environ))
    return _OPENCODE_PLUGIN.replace("__BEARINGS_AXI_COMMAND__", command, 1)


def _managed(handler: object) -> bool:
    return (
        isinstance(handler, dict)
        and isinstance(handler.get("command"), str)
        and handler["command"].endswith(f" {_MARKER}")
    )


def _read_snapshot(path: Path) -> _FileSnapshot:
    """Read a regular file and its mode atomically via one file descriptor."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return _FileSnapshot(exists=False)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Not a regular file: {path}")
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = -1
            content = handle.read()
        return _FileSnapshot(exists=True, mode=stat.S_IMODE(st.st_mode), content=content)
    finally:
        if fd >= 0:
            os.close(fd)


def _verify_unchanged(path: Path, expected: _FileSnapshot) -> None:
    """Refuse to overwrite or remove a file that changed since it was planned."""
    try:
        current = _read_snapshot(path)
    except (OSError, UnicodeError, ValueError):
        raise failure(
            f"Target file changed while planning update: {display_path(path)}.",
            f"Rerun {PROG} setup hooks to merge safely.",
        ) from None
    if current.exists != expected.exists or current.content != expected.content:
        raise failure(
            f"Target file changed while planning update: {display_path(path)}.",
            f"Rerun {PROG} setup hooks to merge safely.",
        )


def _plan_hooks(path: Path, desired: dict, action: str) -> tuple[dict, str, bool, _FileSnapshot]:
    try:
        snap = _read_snapshot(path)
        doc = {} if not snap.exists else json.loads(snap.content or "")
        if not isinstance(doc, dict):
            raise ValueError
        hooks = doc.get("hooks", {})
        if not isinstance(hooks, dict):
            raise ValueError
        session = hooks.get("SessionStart", [])
        if not isinstance(session, list):
            raise ValueError

        others = []
        managed = []
        insert_at = None
        for group in session:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise ValueError
            handlers = group["hooks"]
            owned = [handler for handler in handlers if _managed(handler)]
            if not owned:
                others.append(group)
                continue
            if insert_at is None:
                insert_at = len(others)
            managed.append(group)
            remaining = [handler for handler in handlers if not _managed(handler)]
            if remaining:
                others.append({**group, "hooks": remaining})
    except (OSError, UnicodeError, ValueError):
        raise failure(
            f"Cannot read valid hook settings at {display_path(path)}.",
            f"Repair the JSON settings and rerun {PROG} setup hooks.",
        ) from None

    state = "missing" if not managed else "installed" if managed == [desired] else "stale"
    if action == "status" or (action == "uninstall" and not managed):
        return doc, state, False, snap

    if action == "install":
        others.insert(len(others) if insert_at is None else insert_at, desired)
    changed = others != session
    if changed:
        if others:
            hooks["SessionStart"] = others
        else:
            hooks.pop("SessionStart", None)
        doc["hooks"] = hooks
    return doc, "installed" if action == "install" else "missing", changed, snap


def _plan_plugin(
    path: Path, source: str, action: str
) -> tuple[str | None, str, bool, _FileSnapshot]:
    try:
        snap = _read_snapshot(path)
    except (OSError, UnicodeError, ValueError):
        raise failure(
            f"Cannot read a valid OpenCode plugin at {display_path(path)}.",
            f"Repair or remove the file and rerun {PROG} setup hooks.",
        ) from None

    current = snap.content if snap.exists else None
    owned = current is not None and current.splitlines()[:1] == [_PLUGIN_MARKER]
    if current is None:
        state = "missing"
    elif not owned:
        state = "conflict"
    elif current == source:
        state = "installed"
    else:
        state = "stale"

    if action == "status":
        return None, state, False, snap
    if action == "install":
        if state == "conflict":
            raise failure(
                f"Refusing to overwrite the unmanaged file at {display_path(path)}.",
                f"Move or remove the file and rerun {PROG} setup hooks.",
            )
        return source, "installed", state in ("missing", "stale"), snap
    if state == "conflict":
        return None, "conflict", False, snap
    return None, "missing", state in ("installed", "stale"), snap


def _write_text(path: Path, text: str, *, expected: _FileSnapshot) -> None:
    _verify_unchanged(path, expected)
    temp_path = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".bearings-axi-", delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(text)
        if expected.exists and expected.mode is not None:
            os.chmod(temp_path, expected.mode)
        _verify_unchanged(path, expected)
        os.replace(temp_path, path)
    except CliError:
        raise
    except OSError:
        raise failure(
            f"Could not write {display_path(path)}.",
            f"Check directory permissions and rerun {PROG} setup hooks.",
        ) from None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _write_hooks(path: Path, doc: dict, *, expected: _FileSnapshot) -> None:
    _write_text(path, json.dumps(doc, indent=2, ensure_ascii=True) + "\n", expected=expected)


def _write_plugin(path: Path, source: str | None, *, expected: _FileSnapshot) -> None:
    if source is not None:
        _write_text(path, source, expected=expected)
        return
    _verify_unchanged(path, expected)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        raise failure(
            f"Could not remove the OpenCode plugin at {display_path(path)}.",
            f"Check directory permissions and rerun {PROG} setup hooks.",
        ) from None


def _target_path(path: Path, root: Path, user: bool) -> Path:
    if user:
        return Path(os.path.realpath(path))
    current = path
    while current != root and current.parent != current:
        if current.is_symlink():
            raise failure(
                f"Refusing to follow a symbolic link in project scope: {display_path(current)}.",
                "Replace the link with a regular file or directory, then rerun "
                f"{PROG} setup hooks.",
            )
        current = current.parent
    return path


def run_setup(
    parsed: ParsedCommand, environ: Mapping[str, str]
) -> tuple[dict[str, object], ExitCode]:
    """Install, inspect, repair, or uninstall opt-in session-start hooks."""
    if parsed.positionals != ("hooks",):
        raise usage_error("Expected setup hooks.", f"Run {PROG} setup hooks --help.")
    switches = parsed.switches
    if {"user", "project"} <= switches or {"status", "uninstall"} <= switches:
        raise usage_error(
            "Choose one scope and one hook operation.",
            f"Run {PROG} setup hooks with --project or --user, and at most one of "
            "--status and --uninstall.",
        )

    user = "user" in switches
    scope = "--user" if user else "--project"
    action = (
        "status" if "status" in switches else "uninstall" if "uninstall" in switches else "install"
    )
    dry_run = "dry-run" in switches
    if (
        action == "install"
        and not dry_run
        and _is_disposable_environment(_command_path(environ), environ)
    ):
        raise failure(
            f"{PROG} setup hooks requires a persistent install, not a disposable "
            "uvx or pipx-run environment.",
            [
                f"uv tool install bearings-axi=={VERSION}",
                f"pipx install bearings-axi=={VERSION}",
                f"{PROG} setup hooks {scope}",
            ],
        )
    root = Path.home() if user else Path.cwd()
    codex_home = environ.get("CODEX_HOME") if user else None
    codex_dir = Path(codex_home).expanduser() if codex_home else root / ".codex"
    claude_home = environ.get("CLAUDE_CONFIG_DIR") if user else None
    claude_dir = Path(claude_home).expanduser() if claude_home else root / ".claude"
    opencode_home = environ.get("OPENCODE_CONFIG_DIR") if user else None
    xdg_home = environ.get("XDG_CONFIG_HOME") if user else None
    if opencode_home:
        opencode_dir = Path(opencode_home).expanduser()
    elif xdg_home:
        opencode_dir = Path(xdg_home).expanduser() / "opencode"
    elif user:
        opencode_dir = root / ".config" / "opencode"
    else:
        opencode_dir = root / ".opencode"
    paths = {
        "claude_code": claude_dir / "settings.json",
        "codex": codex_dir / "hooks.json",
        "opencode": opencode_dir / "plugins" / _PLUGIN_FILE,
    }
    desired = {
        "matcher": _MATCHER,
        "hooks": [
            {
                "type": "command",
                "command": _hook_command(environ),
                "timeout": HOOK_OUTER_TIMEOUT_SECONDS,
            }
        ],
    }

    plugin = _opencode_plugin(environ)
    results: dict[str, str] = {}
    errors: list[dict[str, str]] = []
    failure_help: list[str] = []
    changed = False
    would_change = False
    for name, path in paths.items():
        try:
            resolved_path = _target_path(path, root, user)
            payload, state, target_changed, snapshot = (
                _plan_plugin(resolved_path, plugin, action)
                if name == "opencode"
                else _plan_hooks(resolved_path, desired, action)
            )
        except CliError as error:
            results[name] = "failed"
            errors.append({"target": name, "error": error.message})
            failure_help.extend(error.help_lines)
            continue
        would_change = would_change or target_changed
        if target_changed and not dry_run:
            try:
                if name == "opencode":
                    _write_plugin(resolved_path, payload, expected=snapshot)
                else:
                    _write_hooks(resolved_path, payload, expected=snapshot)
            except CliError as error:
                results[name] = "failed"
                errors.append({"target": name, "error": error.message})
                failure_help.extend(error.help_lines)
                continue
            changed = True
        if action == "install":
            results[name] = "installed" if target_changed else "unchanged"
        else:
            results[name] = state

    result: dict[str, object] = {
        "scope": scope.removeprefix("--"),
        "changed": changed,
        **results,
    }
    if errors:
        result["errors"] = errors
    if dry_run:
        result["would_change"] = would_change
    next_steps = (
        [
            f"{PROG} setup hooks {scope} --status",
            f"{PROG} context",
            "Codex: ensure `[features] hooks = true` and review workspace hooks with `/hooks`.",
        ]
        if action == "install"
        else [
            f"{PROG} setup hooks {scope}",
        ]
    )
    result["help"] = [*dict.fromkeys(failure_help), *next_steps]
    return result, ExitCode.FAILURE if errors else ExitCode.OK
