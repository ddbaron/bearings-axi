"""Command implementations for bearings-axi (non-interactive CLI and TUI launcher)."""

from __future__ import annotations

import math
import os
import shlex
import shutil
import sys
from collections.abc import Callable

from .board import (
    BOARD_FIELDS,
    board_to_document,
    build_board,
    filter_board,
    sorted_projects_for_board,
)
from .contracts import (
    DEFAULT_BODY_TRUNCATE_CHARS,
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DESCRIPTION,
    FM_HOME_ENV,
    MIN_REFRESH_SECONDS,
    PROG,
    RECONCILE_SOURCE_ID,
    VALID_COLUMNS,
    CliError,
    ExitCode,
    ParsedCommand,
    usage_error,
)
from .firstmate import (
    check_binding,
    fetch_snapshot,
    fetch_task_detail,
    fetch_task_metadata,
    resolve_home,
    submit_answer,
    submit_defer,
)
from .hooks import DEFAULT_CONTEXT_TIMEOUT, context_document, executable_path, run_setup
from .output import write_document
from .projects import load_projects
from .recurring import load_recurring_jobs

PROJECT_DEFAULT_FIELDS: tuple[str, ...] = ("name", "status", "latest_activity", "mode")
PROJECT_ALL_FIELDS: tuple[str, ...] = (
    "name",
    "status",
    "latest_activity",
    "mode",
    "yolo",
    "forge",
    "pr",
    "branch",
    "description",
)

RECURRING_DEFAULT_FIELDS: tuple[str, ...] = ("id", "name", "schedule", "last_activity")
RECURRING_ALL_FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "schedule",
    "runner",
    "project",
    "last_activity",
    "source",
    "notes",
    "report",
)


def _parse_timeout(raw: str | None, *, default: float = DEFAULT_TIMEOUT_SECONDS) -> float:
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise usage_error(
            f"Invalid --timeout value {raw!r}: expected a positive number of seconds.",
            ["bearings-axi board --timeout 30"],
        ) from exc
    if not math.isfinite(value) or value <= 0:
        raise usage_error(
            f"Invalid --timeout value {raw!r}: must be a finite number greater than 0.",
            ["bearings-axi board --timeout 30"],
        )
    return value


def _parse_refresh(raw: str | None) -> int:
    if raw is None:
        return DEFAULT_REFRESH_SECONDS
    try:
        value = int(raw)
    except ValueError as exc:
        raise usage_error(
            f"Invalid --refresh value {raw!r}: expected 0 or an integer >= {MIN_REFRESH_SECONDS}.",
            ["bearings-axi tui --refresh 60", "bearings-axi tui --refresh 0"],
        ) from exc
    if value == 0:
        return 0
    if value < MIN_REFRESH_SECONDS:
        raise usage_error(
            f"Invalid --refresh value {value}: minimum is {MIN_REFRESH_SECONDS}s "
            f"(or 0 to disable auto-refresh).",
            ["bearings-axi tui --refresh 60", "bearings-axi tui --refresh 0"],
        )
    return value


def _parse_fields(
    raw: str | None,
    valid_fields: tuple[str, ...],
    command_name: str,
) -> tuple[str, ...] | None:
    if raw is None:
        return None
    parts = [part.strip() for part in raw.split(",")]
    if not parts or any(not part for part in parts):
        raise usage_error(
            f"Invalid --fields value {raw!r} for {command_name}: expected comma-separated names.",
            [f"Valid --fields for {command_name}: {', '.join(valid_fields)}"],
        )
    valid_set = frozenset(valid_fields)
    unknown = [part for part in parts if part not in valid_set]
    if unknown:
        raise usage_error(
            f"Unknown --fields value(s) for {command_name}: {', '.join(unknown)}.",
            [f"Valid --fields for {command_name}: {', '.join(valid_fields)}"],
        )
    return tuple(dict.fromkeys(parts))


def _scope_suffix(home_opt: str | None, fm_root_opt: str | None) -> str:
    parts: list[str] = []
    if home_opt:
        parts.append(f"--home {shlex.quote(home_opt)}")
    if fm_root_opt:
        parts.append(f"--fm-root {shlex.quote(fm_root_opt)}")
    return (" " + " ".join(parts)) if parts else ""


def _is_interactive_tty() -> bool:
    return bool(sys.stdin.isatty() and sys.stdout.isatty())


def cmd_home() -> int:
    """Bare non-TTY view: live board when FM_HOME is set, calm unconfigured view else."""
    if not os.environ.get(FM_HOME_ENV):
        write_document(
            {
                "bin": executable_path(),
                "description": DESCRIPTION,
                "configured": False,
                "status": "Firstmate home is not configured (set FM_HOME or pass --home PATH).",
                "help": [
                    "export FM_HOME=/path/to/firstmate",
                    f"{PROG} board --home /path/to/firstmate",
                    f"{PROG} doctor --home /path/to/firstmate",
                ],
            }
        )
        return int(ExitCode.OK)

    config = resolve_home()
    snapshot = fetch_snapshot(config, timeout=DEFAULT_TIMEOUT_SECONDS)
    projects = load_projects(config.data_dir)
    task_meta = fetch_task_metadata(config, timeout=DEFAULT_TIMEOUT_SECONDS)
    board = build_board(snapshot, projects, task_meta=task_meta)
    doc = board_to_document(
        board,
        bin_path=executable_path(),
        description=DESCRIPTION,
    )
    write_document(doc)
    return int(ExitCode.OK)


def cmd_board(cmd: ParsedCommand) -> int:
    if cmd.positionals:
        raise usage_error(
            f"Unexpected positional argument(s) for board: {' '.join(cmd.positionals)}",
            ["bearings-axi board --help"],
        )
    column = cmd.options.get("column")
    if column is not None and column not in VALID_COLUMNS:
        raise usage_error(
            f"Invalid --column {column!r}: expected one of {', '.join(VALID_COLUMNS)}.",
            ["bearings-axi board --column captains_call"],
        )
    fields = _parse_fields(cmd.options.get("fields"), BOARD_FIELDS, "board")
    timeout = _parse_timeout(cmd.options.get("timeout"))
    home_opt = cmd.options.get("home")
    fm_root_opt = cmd.options.get("fm-root")
    project_opt = cmd.options.get("project")
    owner_opt = cmd.options.get("owner")
    all_decisions = "all-decisions" in cmd.switches
    all_landed = "all-landed" in cmd.switches
    all_queued = "all-queued" in cmd.switches

    config = resolve_home(home_opt, fm_root_opt)
    snapshot = fetch_snapshot(
        config,
        all_decisions=all_decisions,
        all_landed=all_landed,
        all_queued=all_queued,
        timeout=timeout,
    )
    projects = load_projects(config.data_dir)
    task_meta = fetch_task_metadata(config, timeout=timeout)
    board = build_board(snapshot, projects, task_meta=task_meta)
    filtered = filter_board(
        board,
        project=project_opt,
        owner=owner_opt,
        column=column,
    )
    doc = board_to_document(
        filtered,
        fields=fields,
        home_opt=home_opt,
        fm_root_opt=fm_root_opt,
        project_opt=project_opt,
        column_opt=column,
        owner_opt=owner_opt,
        all_decisions=all_decisions,
        all_landed=all_landed,
        all_queued=all_queued,
    )
    write_document(doc, as_json="json" in cmd.switches)
    return int(ExitCode.OK)


def cmd_show(cmd: ParsedCommand) -> int:
    if len(cmd.positionals) != 1:
        raise usage_error(
            "show requires exactly one <task-id> argument.",
            ["bearings-axi show <task-id> [--full]"],
        )
    task_id = cmd.positionals[0]
    timeout = _parse_timeout(cmd.options.get("timeout"))
    home_opt = cmd.options.get("home")
    fm_root_opt = cmd.options.get("fm-root")
    config = resolve_home(home_opt, fm_root_opt)
    detail = fetch_task_detail(config, task_id, timeout=timeout)

    full = "full" in cmd.switches
    body = detail.body
    body_truncated = False
    body_total_chars = len(body)
    if not full and body_total_chars > DEFAULT_BODY_TRUNCATE_CHARS:
        body = body[:DEFAULT_BODY_TRUNCATE_CHARS] + "…"
        body_truncated = True

    doc: dict[str, object] = {
        "id": detail.id,
        "title": detail.title,
        "state": detail.state,
        "kind": detail.kind or "-",
        "repo": detail.repo or "-",
        "priority": detail.priority or "-",
        "held": detail.held,
        "hold_kind": detail.hold_kind or "-",
        "hold_until": detail.hold_until or "-",
        "hold_reason": detail.hold_reason or "-",
        "blocked": detail.blocked,
        "blocked_by": detail.blocked_by or "-",
        "created": detail.created or "-",
        "closed": detail.closed or "-",
        "deps": list(detail.deps),
        "links": list(detail.links),
        "body": body,
    }
    if body_truncated:
        scope = _scope_suffix(home_opt, fm_root_opt)
        doc["body_truncated"] = True
        doc["body_total_chars"] = body_total_chars
        doc["help"] = [f"bearings-axi show {task_id} --full{scope}"]
    write_document(doc)
    return int(ExitCode.OK)


def cmd_decide(cmd: ParsedCommand) -> int:
    if len(cmd.positionals) != 1:
        raise usage_error(
            "decide requires exactly one <task-id> argument.",
            ['bearings-axi decide <task-id> --answer "<decision>" [--release]'],
        )
    task_id = cmd.positionals[0]
    answer = cmd.options.get("answer")
    if answer is None:
        raise usage_error(
            "decide requires --answer TEXT.",
            [f'bearings-axi decide {task_id} --answer "<decision>"'],
        )
    label = cmd.options.get("label", "")
    release = "release" in cmd.switches
    timeout = _parse_timeout(cmd.options.get("timeout"))
    config = resolve_home(cmd.options.get("home"), cmd.options.get("fm-root"))
    result = submit_answer(
        config,
        task_id,
        answer=answer,
        label=label,
        release=release,
        timeout=timeout,
    )
    write_document(
        {
            "task_id": result.task_id,
            "action": result.action,
            "status": result.status,
            "message": result.message,
        }
    )
    return int(ExitCode.OK)


def cmd_defer(cmd: ParsedCommand) -> int:
    if len(cmd.positionals) != 1:
        raise usage_error(
            "defer requires exactly one <task-id> argument.",
            ["bearings-axi defer <task-id> --until YYYY-MM-DD [--reason TEXT]"],
        )
    task_id = cmd.positionals[0]
    until = cmd.options.get("until")
    if until is None:
        raise usage_error(
            "defer requires --until YYYY-MM-DD.",
            [f"bearings-axi defer {task_id} --until 2026-12-31"],
        )
    timeout = _parse_timeout(cmd.options.get("timeout"))
    config = resolve_home(cmd.options.get("home"), cmd.options.get("fm-root"))

    reason = cmd.options.get("reason")
    if reason is None:
        try:
            detail = fetch_task_detail(config, task_id, timeout=timeout)
            reason = detail.hold_reason or detail.title or "Deferred by captain"
        except CliError:
            reason = "Deferred by captain"

    result = submit_defer(config, task_id, until=until, reason=reason, timeout=timeout)
    write_document(
        {
            "task_id": result.task_id,
            "action": result.action,
            "until": until.strip(),
            "status": result.status,
            "message": result.message,
        }
    )
    return int(ExitCode.OK)


def cmd_projects(cmd: ParsedCommand) -> int:
    if cmd.positionals:
        raise usage_error(
            f"Unexpected positional argument(s) for projects: {' '.join(cmd.positionals)}",
            ["bearings-axi projects --help"],
        )
    selected_fields = (
        _parse_fields(cmd.options.get("fields"), PROJECT_ALL_FIELDS, "projects")
        or PROJECT_DEFAULT_FIELDS
    )
    timeout = _parse_timeout(cmd.options.get("timeout"))
    home_opt = cmd.options.get("home")
    fm_root_opt = cmd.options.get("fm-root")
    config = resolve_home(home_opt, fm_root_opt)
    projects = load_projects(config.data_dir)

    board = None
    snapshot_warning: str | None = None
    try:
        snapshot = fetch_snapshot(config, timeout=timeout)
        task_meta = fetch_task_metadata(config, timeout=timeout)
        board = build_board(snapshot, projects, task_meta=task_meta)
    except CliError as exc:
        snapshot_warning = exc.message

    ordered_projects = sorted_projects_for_board(projects, board)
    rows: list[dict[str, object]] = []
    for summary in ordered_projects:
        full_row: dict[str, object] = {
            "name": summary.project.name,
            "status": summary.breakdown or "-",
            "latest_activity": summary.latest_activity or "-",
            "mode": summary.project.raw_mode,
            "yolo": summary.project.yolo,
            "forge": summary.project.forge,
            "pr": summary.project.pr,
            "branch": summary.project.branch_prefix,
            "description": summary.project.description or "-",
        }
        rows.append({field: full_row[field] for field in selected_fields})

    scope = _scope_suffix(home_opt, fm_root_opt)
    doc: dict[str, object] = {
        "home": str(config.fm_home),
        "project_count": len(rows),
        "projects": rows,
    }
    if not rows:
        doc["status"] = "No projects registered in data/projects.md"
    if snapshot_warning:
        doc["snapshot_warning"] = snapshot_warning
    help_lines: list[str] = []
    if rows:
        help_lines.append(f"bearings-axi board --project <name>{scope}")
    if cmd.options.get("fields") is None:
        help_lines.append(
            f"bearings-axi projects --fields name,status,mode,yolo,forge,pr,branch{scope}"
        )
    if help_lines:
        doc["help"] = help_lines
    write_document(doc)
    return int(ExitCode.OK)


def cmd_recurring(cmd: ParsedCommand) -> int:
    if cmd.positionals:
        raise usage_error(
            f"Unexpected positional argument(s) for recurring: {' '.join(cmd.positionals)}",
            ["bearings-axi recurring --help"],
        )
    selected_fields = (
        _parse_fields(cmd.options.get("fields"), RECURRING_ALL_FIELDS, "recurring")
        or RECURRING_DEFAULT_FIELDS
    )
    home_opt = cmd.options.get("home")
    fm_root_opt = cmd.options.get("fm-root")
    config = resolve_home(home_opt, fm_root_opt)
    result = load_recurring_jobs(config)
    rows: list[dict[str, object]] = []
    for job in result.jobs:
        full_row: dict[str, object] = {
            "id": job.id,
            "name": job.name,
            "schedule": job.schedule,
            "runner": job.runner,
            "project": job.project or "-",
            "last_activity": job.last_activity,
            "source": job.source or "-",
            "notes": job.notes or "-",
            "report": job.report_path or "-",
        }
        rows.append({field: full_row[field] for field in selected_fields})

    scope = _scope_suffix(home_opt, fm_root_opt)
    doc: dict[str, object] = {
        "home": str(config.fm_home),
        "job_count": len(rows),
        "jobs": rows,
    }
    if result.notice:
        doc["status"] = result.notice
    if cmd.options.get("fields") is None and rows:
        doc["help"] = [
            f"bearings-axi recurring --fields id,name,schedule,runner,project,last_activity{scope}"
        ]
    write_document(doc)
    return int(ExitCode.OK)


def cmd_doctor(cmd: ParsedCommand) -> int:
    if cmd.positionals:
        raise usage_error(
            f"Unexpected positional argument(s) for doctor: {' '.join(cmd.positionals)}",
            ["bearings-axi doctor --help"],
        )
    timeout = _parse_timeout(cmd.options.get("timeout"))
    home_opt = cmd.options.get("home")
    fm_root_opt = cmd.options.get("fm-root")
    problems: list[str] = []
    checks: dict[str, object] = {}

    try:
        config = resolve_home(home_opt, fm_root_opt)
        checks["fm_home"] = str(config.fm_home)
        checks["fm_root"] = str(config.fm_root)
    except CliError as exc:
        problems.append(exc.message)
        write_document(
            {
                "ok": False,
                "problem_count": len(problems),
                "checks": checks,
                "problems": problems,
                "help": list(exc.help_lines),
            }
        )
        return int(ExitCode.FAILURE)

    required_scripts = (
        "fm-bearings-snapshot.sh",
        "fm-tasks-axi.sh",
        "fm-captain-hold.sh",
    )
    scripts_ok = True
    for name in required_scripts:
        script_path = config.bin_dir / name
        try:
            present = script_path.is_file()
        except (OSError, ValueError):
            present = False
        checks[name] = "ok" if present else "missing"
        if not present:
            scripts_ok = False
            problems.append(f"Missing required Firstmate script: {script_path}")

    jq_path = shutil.which("jq")
    checks["jq"] = jq_path or "missing"
    if not jq_path:
        problems.append("jq is not installed or not on PATH.")

    tasks_axi_path = shutil.which("tasks-axi")
    checks["tasks_axi"] = tasks_axi_path or "missing"
    if not tasks_axi_path:
        problems.append("tasks-axi is not installed or not on PATH.")

    projects_file = config.data_dir / "projects.md"
    try:
        projects_present = projects_file.is_file()
    except (OSError, ValueError):
        projects_present = False
    checks["projects_registry"] = "ok" if projects_present else "absent"

    away_posture = "present"
    snapshot_ok = False
    if scripts_ok:
        try:
            snap = fetch_snapshot(config, timeout=timeout)
            snapshot_ok = True
            checks["snapshot"] = f"ok ({snap.get('schema', 'unknown')})"
            gates = snap.get("gates")
            if isinstance(gates, list) and any(
                isinstance(g, dict) and g.get("id") == "(return-catchup)" for g in gates
            ):
                away_posture = "return-catchup"
        except CliError as exc:
            checks["snapshot"] = f"error: {exc.message}"
            if "away" in exc.message.lower() or "afk" in exc.message.lower():
                away_posture = "away"
            problems.append(exc.message)
    else:
        checks["snapshot"] = "skipped (missing scripts)"

    checks["away_posture"] = away_posture

    bound = False
    binding_checked = False
    if scripts_ok:
        try:
            bound = check_binding(config, RECONCILE_SOURCE_ID, timeout=timeout)
            binding_checked = True
            checks["reconcile_binding"] = "bound" if bound else "unbound"
        except CliError as exc:
            checks["reconcile_binding"] = f"error: {exc.message}"
            problems.append(exc.message)
    else:
        checks["reconcile_binding"] = "unbound"

    scope = _scope_suffix(home_opt, fm_root_opt)
    help_lines: list[str] = []
    if binding_checked and not bound:
        help_lines.append(f"fm-captain-hold.sh bind {RECONCILE_SOURCE_ID} --any-origin")
    if snapshot_ok:
        help_lines.append(f"bearings-axi board{scope}")

    doc: dict[str, object] = {
        "ok": len(problems) == 0,
        "problem_count": len(problems),
        "checks": checks,
        "problems": problems,
    }
    if help_lines:
        doc["help"] = help_lines
    write_document(doc)
    return int(ExitCode.OK if not problems else ExitCode.FAILURE)


def cmd_setup(cmd: ParsedCommand) -> int:
    doc, code = run_setup(cmd, os.environ)
    write_document(doc)
    return int(code)


def cmd_context(cmd: ParsedCommand) -> int:
    if cmd.positionals:
        raise usage_error(
            f"Unexpected positional argument(s) for context: {' '.join(cmd.positionals)}",
            ["bearings-axi context --help"],
        )
    timeout = _parse_timeout(cmd.options.get("timeout"), default=DEFAULT_CONTEXT_TIMEOUT)
    doc = context_document(
        os.environ,
        home_opt=cmd.options.get("home"),
        fm_root_opt=cmd.options.get("fm-root"),
        timeout=timeout,
    )
    write_document(doc)
    return int(ExitCode.OK)


def cmd_tui(
    cmd: ParsedCommand,
    *,
    is_tty: Callable[[], bool] = _is_interactive_tty,
) -> int:
    if cmd.positionals:
        raise usage_error(
            f"Unexpected positional argument(s) for tui: {' '.join(cmd.positionals)}",
            ["bearings-axi tui --help"],
        )
    if not is_tty():
        raise usage_error(
            "Cannot launch interactive TUI without a TTY.",
            ["bearings-axi board", "bearings-axi tui (run in an interactive terminal)"],
        )
    refresh_seconds = _parse_refresh(cmd.options.get("refresh"))
    timeout = _parse_timeout(cmd.options.get("timeout"))
    config = resolve_home(cmd.options.get("home"), cmd.options.get("fm-root"))

    # Lazy import so non-interactive CLI commands never pay Textual's import cost.
    from .tui.app import run_tui

    return run_tui(
        config,
        initial_project=cmd.options.get("project"),
        refresh_seconds=refresh_seconds,
        timeout=timeout,
        all_decisions="all-decisions" in cmd.switches,
    )
