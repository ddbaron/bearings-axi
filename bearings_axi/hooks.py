"""Opt-in session-start integrations and bounded read-only context probe."""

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

from .board import build_board, filter_board, is_local_actionable_card, normalize_repo_to_project
from .contracts import (
    COLUMN_CAPTAINS_CALL,
    DEFAULT_CONTEXT_TIMEOUT,
    PROG,
    CliError,
    ExitCode,
    HomeNotConfiguredError,
    ParsedCommand,
    ProjectEntry,
    failure,
    usage_error,
)
from .firstmate import fetch_snapshot, resolve_home
from .projects import load_projects

_MARKER = "# bearings-axi:session-start"
_PLUGIN_FILE = "bearings-axi.js"
_PLUGIN_MARKER = "// bearings-axi:managed-plugin"
_MATCHER = "startup|resume"

HOOK_OUTER_TIMEOUT_SECONDS = 5
MAX_CONTEXT_CAPTAINS_CALL = 5
MAX_CONTEXT_SUMMARY_CHARS = 120

_OPENCODE_PLUGIN = """\
// bearings-axi:managed-plugin
// Managed by `bearings-axi setup hooks`. Run setup again instead of editing this file.
//
// An OpenCode V2 plugin, written against the plugin API at
// https://opencode.ai/docs/build/plugins/server. It imports nothing from
// @opencode/plugin, so OpenCode loads it without an install.
//
// Once per session it runs `bearings-axi context` and adds that compact
// Firstmate board summary to the session's system instructions. A failed or
// timed-out run adds nothing.
import { execFile } from "node:child_process"

const command = __BEARINGS_AXI_COMMAND__

function readiness(cwd) {
  return new Promise((resolve) => {
    execFile(command, ["context"], { cwd, encoding: "utf8", timeout: 5000 }, (error, stdout) => {
      resolve(error ? "" : String(stdout).trim())
    })
  })
}

export default {
  id: "bearings-axi",
  async setup(ctx) {
    const sessions = new Map()
    await ctx.session.hook("context", async (event) => {
      if (!sessions.has(event.sessionID)) {
        sessions.set(event.sessionID, readiness(ctx.location.directory))
      }
      const text = await sessions.get(event.sessionID)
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


def display_path(path: Path) -> str:
    """Format a path with the user's home directory collapsed to ~."""
    try:
        home = Path.home().resolve()
        resolved = path.resolve()
        if resolved == home:
            return "~"
        if resolved.is_relative_to(home):
            return f"~/{resolved.relative_to(home)}"
    except (OSError, RuntimeError, ValueError):
        pass
    return str(path)


def executable_path() -> str:
    """Return the current executable path with home directory collapsed to ~."""
    return display_path(Path(os.path.abspath(sys.argv[0])))


def _find_git_root(cwd: Path) -> Path | None:
    """Return the nearest ancestor containing .git, or None."""
    try:
        current = cwd.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    for candidate in (current, *current.parents):
        try:
            if (candidate / ".git").exists():
                return candidate
        except OSError:
            return None
    return None


def _detect_cwd_project(cwd: Path | None, projects: tuple[ProjectEntry, ...]) -> str | None:
    """Match cwd (or its enclosing git repository root) to a registered project."""
    if not projects:
        return None
    try:
        base = (cwd or Path.cwd()).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    candidates: list[Path] = []
    git_root = _find_git_root(base)
    if git_root is not None:
        candidates.append(git_root)
    if base not in candidates:
        candidates.append(base)
    registered = {project.name for project in projects}
    for candidate in candidates:
        matched = normalize_repo_to_project(str(candidate), projects)
        if matched is not None and matched in registered:
            return matched
    return None


def _truncate_text(text: str, limit: int = MAX_CONTEXT_SUMMARY_CHARS) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def context_document(
    environ: Mapping[str, str],
    *,
    home_opt: str | None = None,
    fm_root_opt: str | None = None,
    timeout: float = DEFAULT_CONTEXT_TIMEOUT,
    cwd: Path | None = None,
) -> dict[str, object]:
    """Emit a compact, directory-aware, bounded, read-only Firstmate summary (always exit 0)."""
    try:
        config = resolve_home(home_opt, fm_root_opt, env=environ)
    except HomeNotConfiguredError as exc:
        return {
            "tool": PROG,
            "configured": False,
            "ready": False,
            "status": exc.message,
            "help": list(exc.help_lines),
        }
    except CliError as exc:
        return {
            "tool": PROG,
            "configured": False,
            "ready": False,
            "status": exc.message,
            "help": list(exc.help_lines),
        }

    scope_flags = _scope_flag_suffix(home_opt, fm_root_opt)
    try:
        snapshot = fetch_snapshot(config, timeout=timeout)
    except CliError as exc:
        return {
            "tool": PROG,
            "configured": True,
            "ready": False,
            "home": display_path(config.fm_home),
            "status": exc.message,
            "help": [f"{PROG} doctor{scope_flags}"],
        }

    projects = load_projects(config.data_dir)
    fleet_board = build_board(snapshot, projects)
    matched_project = _detect_cwd_project(cwd, projects)
    active_board = (
        filter_board(fleet_board, project=matched_project)
        if matched_project is not None
        else fleet_board
    )

    all_calls = active_board.columns[COLUMN_CAPTAINS_CALL]
    shown_calls = all_calls[:MAX_CONTEXT_CAPTAINS_CALL]
    captains_rows = [
        {"id": c.id, "owner": c.owner, "summary": _truncate_text(c.summary)} for c in shown_calls
    ]

    doc: dict[str, object] = {
        "tool": PROG,
        "configured": True,
        "ready": True,
        "home": active_board.home,
        "scope": "project" if matched_project is not None else "fleet",
    }
    if matched_project is not None:
        doc["project"] = matched_project
    doc["counts"] = dict(active_board.counts)
    if matched_project is not None:
        doc["fleet_counts"] = dict(fleet_board.counts)
    if captains_rows:
        doc["captains_call"] = captains_rows
    omitted_calls = len(all_calls) - len(shown_calls)
    if omitted_calls > 0:
        doc["captains_call_omitted"] = omitted_calls

    project_flag = f" --project {shlex.quote(matched_project)}" if matched_project else ""
    actionable_calls = [c for c in shown_calls if is_local_actionable_card(c)]
    has_live_call = any(c.also_underway for c in actionable_calls)
    has_close_call = any(not c.also_underway for c in actionable_calls)

    help_lines: list[str] = []
    if actionable_calls:
        help_lines.append(f"{PROG} show <task-id> --full{scope_flags}")
        if has_close_call:
            help_lines.append(f'{PROG} decide <task-id> --answer "<decision>"{scope_flags}')
        if has_live_call:
            help_lines.append(
                f'{PROG} decide <task-id> --answer "<decision>" --release{scope_flags}'
            )
    help_lines.append(f"{PROG} board{scope_flags}{project_flag}")
    if not actionable_calls:
        help_lines.append(f"{PROG} projects{scope_flags}")
    doc["help"] = list(dict.fromkeys(help_lines))
    return doc


def _scope_flag_suffix(home_opt: str | None, fm_root_opt: str | None) -> str:
    parts: list[str] = []
    if home_opt:
        parts.append(f"--home {shlex.quote(home_opt)}")
    if fm_root_opt:
        parts.append(f"--fm-root {shlex.quote(fm_root_opt)}")
    return (" " + " ".join(parts)) if parts else ""


def _portable_command(environ: Mapping[str, str]) -> str:
    executable = Path(sys.argv[0]).absolute()
    candidate = shutil.which(PROG, path=environ.get("PATH", os.defpath))
    return (
        PROG if candidate and Path(candidate).resolve() == executable.resolve() else str(executable)
    )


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
    action = (
        "status" if "status" in switches else "uninstall" if "uninstall" in switches else "install"
    )
    dry_run = "dry-run" in switches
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
