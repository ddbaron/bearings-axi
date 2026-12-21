"""Bounded read-only session-start Firstmate context probe."""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path

from .board import build_board, filter_board, is_local_actionable_card, normalize_repo_to_project
from .contracts import (
    COLUMN_CAPTAINS_CALL,
    DEFAULT_CONTEXT_TIMEOUT,
    PROG,
    CliError,
    HomeNotConfiguredError,
    ProjectEntry,
)
from .firstmate import fetch_snapshot, fetch_task_metadata, resolve_home
from .paths import display_path
from .projects import load_projects
from .specs import flag_suffix, scope_flag_suffix

MAX_CONTEXT_CAPTAINS_CALL = 5
MAX_CONTEXT_SUMMARY_CHARS = 120


def _read_gitdir_pointer(git_root: Path) -> Path | None:
    try:
        marker = git_root / ".git"
        if not marker.is_file():
            return None
        raw = marker.read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, ValueError):
        return None
    if not raw.startswith("gitdir:"):
        return None
    raw_path = raw.split(":", 1)[1].strip()
    if not raw_path:
        return None
    path = Path(raw_path)
    if not path.is_absolute():
        path = git_root / path
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _common_git_dir(gitdir: Path) -> Path:
    try:
        commondir = gitdir / "commondir"
        if commondir.is_file():
            raw = commondir.read_text(encoding="utf-8", errors="replace").strip()
            if raw:
                path = Path(raw)
                if not path.is_absolute():
                    path = gitdir / path
                return path.resolve()
    except (OSError, RuntimeError, ValueError):
        pass
    if gitdir.parent.name == "worktrees":
        return gitdir.parent.parent
    return gitdir


def _git_remote_names(git_dir: Path) -> list[str]:
    try:
        config_text = (git_dir / "config").read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return []
    names: list[str] = []
    for raw_line in config_text.splitlines():
        line = raw_line.strip()
        key, separator, value = line.partition("=")
        if not separator or key.strip() != "url":
            continue
        url = value.strip().strip("\"'").rstrip("/")
        if not url:
            continue
        tail = url.rsplit("/", 1)[-1]
        if ":" in tail:
            tail = tail.rsplit(":", 1)[-1]
        if tail:
            names.append(tail)
    return names


def _git_project_hints(git_root: Path) -> list[Path | str]:
    try:
        marker = git_root / ".git"
        is_file = marker.is_file()
        is_dir = marker.is_dir()
    except (OSError, ValueError):
        return []
    if is_file:
        gitdir = _read_gitdir_pointer(git_root)
        if gitdir is None:
            return []
        common_dir = _common_git_dir(gitdir)
        hints: list[Path | str] = []
        if common_dir.name == ".git":
            hints.append(common_dir.parent)
        elif gitdir.name == ".git":
            hints.append(gitdir.parent)
        else:
            hints.append(common_dir)
        hints.extend(_git_remote_names(common_dir))
        return hints
    if is_dir:
        return _git_remote_names(marker)
    return []


def _detect_cwd_project(cwd: Path | None, projects: tuple[ProjectEntry, ...]) -> str | None:
    """Match the nearest registered ancestor, git worktree, or remote name."""
    if not projects:
        return None
    try:
        base = (cwd or Path.cwd()).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    registered = {project.name for project in projects}
    for candidate in (base, *base.parents):
        matched = normalize_repo_to_project(str(candidate), projects)
        if matched is not None and matched in registered:
            return matched
        for hint in _git_project_hints(candidate):
            matched = normalize_repo_to_project(str(hint), projects)
            if matched is not None and matched in registered:
                return matched
    return None


def _truncate_text(text: str, limit: int = MAX_CONTEXT_SUMMARY_CHARS) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def _configured_unready(home: str, scope_flags: str, status: str) -> dict[str, object]:
    return {
        "tool": PROG,
        "configured": True,
        "ready": False,
        "home": home,
        "status": status,
        "help": [f"{PROG} doctor{scope_flags}"],
    }


def context_document(
    environ: Mapping[str, str],
    *,
    home_opt: str | None = None,
    fm_root_opt: str | None = None,
    timeout: float = DEFAULT_CONTEXT_TIMEOUT,
    cwd: Path | None = None,
) -> dict[str, object]:
    """Emit a compact, directory-aware, bounded, read-only Firstmate summary (always exit 0)."""
    scope_flags = scope_flag_suffix(home_opt, fm_root_opt)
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
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        return {
            "tool": PROG,
            "configured": False,
            "ready": False,
            "status": f"Could not resolve Firstmate home: {detail}",
            "help": [f"{PROG} doctor{scope_flags}"],
        }

    home = display_path(config.fm_home)
    started = time.monotonic()
    try:
        snapshot = fetch_snapshot(
            config,
            all_decisions=True,
            all_landed=True,
            all_queued=True,
            timeout=timeout,
        )
        projects = load_projects(config.data_dir)
        remaining = timeout - (time.monotonic() - started)
        task_meta = fetch_task_metadata(config, timeout=remaining) if remaining > 0 else {}
        fleet_board = build_board(snapshot, projects, task_meta=task_meta)
        matched_project = _detect_cwd_project(cwd, projects)
        active_board = (
            filter_board(fleet_board, project=matched_project)
            if matched_project is not None
            else fleet_board
        )

        all_calls = active_board.columns[COLUMN_CAPTAINS_CALL]
        shown_calls = all_calls[:MAX_CONTEXT_CAPTAINS_CALL]
        captains_rows = [
            {"id": c.id, "owner": c.owner, "summary": _truncate_text(c.summary)}
            for c in shown_calls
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

        project_flag = flag_suffix((("project", matched_project),)) if matched_project else ""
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
    except CliError as exc:
        return _configured_unready(home, scope_flags, exc.message)
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        return _configured_unready(home, scope_flags, f"Could not build context summary: {detail}")
