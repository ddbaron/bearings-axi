"""Strict hand-rolled CLI parser and dispatcher for bearings-axi."""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence

from ._version import VERSION
from .commands import (
    cmd_board,
    cmd_context,
    cmd_decide,
    cmd_defer,
    cmd_doctor,
    cmd_home,
    cmd_projects,
    cmd_recurring,
    cmd_setup,
    cmd_show,
    cmd_tui,
)
from .contracts import (
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    MIN_REFRESH_SECONDS,
    PROG,
    CliError,
    ExitCode,
    ParsedCommand,
    usage_error,
)
from .output import error_document, write_document

_HELP_FLAGS = frozenset({"-h", "--help"})
_VERSION_FLAGS = frozenset({"--version", "-v", "-V"})
_ROOT_FLAGS = ("--help", "-h", "--version", "-v", "-V")

_COMMAND_SPECS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # command: (value_options, boolean_switches)
    "tui": (
        frozenset({"home", "fm-root", "project", "refresh", "timeout"}),
        frozenset({"all-decisions"}),
    ),
    "board": (
        frozenset({"home", "fm-root", "project", "column", "owner", "fields", "timeout"}),
        frozenset({"all-decisions", "all-landed", "all-queued", "json"}),
    ),
    "show": (
        frozenset({"home", "fm-root", "timeout"}),
        frozenset({"full"}),
    ),
    "decide": (
        frozenset({"home", "fm-root", "answer", "label", "timeout"}),
        frozenset({"release"}),
    ),
    "defer": (
        frozenset({"home", "fm-root", "until", "reason", "timeout"}),
        frozenset(),
    ),
    "projects": (
        frozenset({"home", "fm-root", "fields", "timeout"}),
        frozenset(),
    ),
    "recurring": (
        frozenset({"home", "fm-root", "fields"}),
        frozenset(),
    ),
    "doctor": (
        frozenset({"home", "fm-root", "timeout"}),
        frozenset(),
    ),
    "setup": (
        frozenset(),
        frozenset({"project", "user", "status", "uninstall", "dry-run"}),
    ),
    "context": (
        frozenset({"home", "fm-root", "timeout"}),
        frozenset(),
    ),
}

_USAGE: dict[str, str] = {
    "tui": (
        f"{PROG} tui [--home PATH] [--fm-root PATH] [--project NAME] "
        f"[--refresh SECONDS] [--timeout SECONDS] [--all-decisions]"
    ),
    "board": (
        f"{PROG} board [--home PATH] [--fm-root PATH] [--project NAME] "
        f"[--column COL] [--owner HOME] [--fields LIST] [--all-decisions] "
        f"[--all-landed] [--all-queued] [--timeout SECONDS] [--json]"
    ),
    "show": f"{PROG} show <task-id> [--full] [--home PATH] [--fm-root PATH] [--timeout SECONDS]",
    "decide": (
        f"{PROG} decide <task-id> --answer TEXT [--label TEXT] [--release] "
        f"[--home PATH] [--fm-root PATH] [--timeout SECONDS]"
    ),
    "defer": (
        f"{PROG} defer <task-id> --until YYYY-MM-DD [--reason TEXT] "
        f"[--home PATH] [--fm-root PATH] [--timeout SECONDS]"
    ),
    "projects": (
        f"{PROG} projects [--home PATH] [--fm-root PATH] [--fields LIST] [--timeout SECONDS]"
    ),
    "recurring": f"{PROG} recurring [--home PATH] [--fm-root PATH] [--fields LIST]",
    "doctor": f"{PROG} doctor [--home PATH] [--fm-root PATH] [--timeout SECONDS]",
    "setup": f"{PROG} setup hooks [--project | --user] [--status | --uninstall] [--dry-run]",
    "context": f"{PROG} context [--home PATH] [--fm-root PATH] [--timeout SECONDS]",
}

_TOP_HELP = f"""{PROG} - Terminal Kanban TUI and AXI CLI for Firstmate

Usage:
  {PROG}                        Open TUI on TTY, or print TOON board when piped
  {PROG} tui [options]          Always open the interactive Kanban TUI
  {PROG} board [options]        Print compact TOON (or --json) Kanban board
  {PROG} show <task-id> [--full] Show full task detail in TOON
  {PROG} decide <task-id> --answer TEXT [--label TEXT] [--release]
  {PROG} defer <task-id> --until YYYY-MM-DD [--reason TEXT]
  {PROG} projects [options]     List registered projects from data/projects.md
  {PROG} recurring [options]    List recurring jobs from data/recurring.toml
  {PROG} doctor [options]       Check Firstmate home, scripts, and snapshot health
  {PROG} setup hooks [options]  Opt in to session-start context hooks/plugins
  {PROG} context [options]      Print compact session-start Firstmate context
  {PROG} --version | -v | -V    Print version

Run '{PROG} <command> --help' for command-specific options and examples.
"""

_SUBCOMMAND_HELP: dict[str, str] = {
    "tui": (
        f"Usage: {_USAGE['tui']}\n\n"
        f"Launch the interactive Kanban TUI (exits 2 when not attached to a TTY).\n"
        f"Auto-refresh defaults to {DEFAULT_REFRESH_SECONDS}s "
        f"(minimum {MIN_REFRESH_SECONDS}s, or 0 to disable). "
        f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s.\n\n"
        f"Examples:\n"
        f"  {PROG} tui\n"
        f"  {PROG} tui --project bearings-axi --refresh 60\n"
        f"  {PROG} tui --home /path/to/firstmate --refresh 0\n"
    ),
    "board": (
        f"Usage: {_USAGE['board']}\n\n"
        f"Print the compact TOON (or --json) Kanban board without opening a TUI.\n"
        f"Columns: captains_call, underway, charted_next, landed. "
        f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s.\n"
        f"Use --fields to select explicit card fields (comma-separated).\n\n"
        f"Examples:\n"
        f"  {PROG} board\n"
        f"  {PROG} board --project bearings-axi --column captains_call\n"
        f"  {PROG} board --fields id,owner,state,title --all-decisions\n"
    ),
    "show": (
        f"Usage: {_USAGE['show']}\n\n"
        f"Display task details via fm-tasks-axi.sh show <id> --full.\n"
        f"Body is truncated at 1500 chars unless --full is passed. "
        f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s.\n\n"
        f"Examples:\n"
        f"  {PROG} show call-design-1\n"
        f"  {PROG} show call-design-1 --full\n"
        f"  {PROG} show call-design-1 --home /path/to/firstmate\n"
    ),
    "decide": (
        f"Usage: {_USAGE['decide']}\n\n"
        f"Record a captain decision through fm-captain-hold.sh.\n"
        f"Pass --release to release a live/in_flight task; otherwise records a close.\n"
        f"Already-answered tasks return status skipped with exit 0 (idempotent).\n\n"
        f"Examples:\n"
        f'  {PROG} decide call-design-1 --answer "Option A: Python + Textual"\n'
        f'  {PROG} decide call-underway-1 --answer "Proceed with migration" --release\n'
        f'  {PROG} decide call-design-1 --answer "Use TOON" --label "Option A"\n'
    ),
    "defer": (
        f"Usage: {_USAGE['defer']}\n\n"
        f"Defer a captain-held task via fm-captain-hold.sh hold --until.\n"
        f"If --reason is omitted, preserves the existing hold reason or task title.\n\n"
        f"Examples:\n"
        f"  {PROG} defer call-design-1 --until 2026-12-31\n"
        f'  {PROG} defer call-design-1 --until 2026-12-31 --reason "Revisit after launch"\n'
        f"  {PROG} defer call-design-1 --until 2026-12-31 --home /path/to/firstmate\n"
    ),
    "projects": (
        f"Usage: {_USAGE['projects']}\n\n"
        f"List registered projects from data/projects.md ordered by Kanban urgency.\n"
        f"Default fields: name,status,latest_activity,mode.\n"
        f"Use --fields to request additional fields (yolo,forge,pr,branch,description).\n\n"
        f"Examples:\n"
        f"  {PROG} projects\n"
        f"  {PROG} projects --fields name,status,mode,yolo,forge,pr,branch\n"
        f"  {PROG} projects --home /path/to/firstmate\n"
    ),
    "recurring": (
        f"Usage: {_USAGE['recurring']}\n\n"
        f"List recurring jobs from data/recurring.toml (strictly read-only).\n"
        f"Default fields: id,name,schedule,last_activity.\n"
        f"Use --fields to request additional fields (runner,project,source,notes,report).\n\n"
        f"Examples:\n"
        f"  {PROG} recurring\n"
        f"  {PROG} recurring --fields id,name,schedule,runner,project,last_activity\n"
        f"  {PROG} recurring --home /path/to/firstmate\n"
    ),
    "doctor": (
        f"Usage: {_USAGE['doctor']}\n\n"
        f"Check FM_HOME, Firstmate scripts, jq, tasks-axi, snapshot health, and bindings.\n"
        f"Always emits problem_count (including 0). "
        f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s.\n\n"
        f"Examples:\n"
        f"  {PROG} doctor\n"
        f"  {PROG} doctor --home /path/to/firstmate\n"
        f"  {PROG} doctor --home /path/to/firstmate --timeout 15\n"
    ),
    "setup": (
        f"Usage: {_USAGE['setup']}\n\n"
        f"Opt in to SessionStart ambient context for Claude Code, Codex, and OpenCode.\n"
        f"Defaults to --project scope (current directory). Use --user for user-level config.\n"
        f"Idempotent: rerun to repair a moved executable path; "
        f"--dry-run previews without writing.\n\n"
        f"Examples:\n"
        f"  {PROG} setup hooks --dry-run\n"
        f"  {PROG} setup hooks\n"
        f"  {PROG} setup hooks --user --status\n"
    ),
    "context": (
        f"Usage: {_USAGE['context']}\n\n"
        f"Emit a compact, bounded, read-only Firstmate summary for session start (always exit 0).\n"
        f"Default timeout is 5s.\n\n"
        f"Examples:\n"
        f"  {PROG} context\n"
        f"  {PROG} context --home /path/to/firstmate\n"
        f"  {PROG} context --timeout 3\n"
    ),
}


def valid_flags_for(name: str) -> tuple[str, ...]:
    """Return sorted CLI flag names (with leading --) accepted by a subcommand."""
    value_opts, switches = _COMMAND_SPECS[name]
    flags = sorted(f"--{flag}" for flag in (value_opts | switches))
    return tuple(flags)


def _flag_help_lines(name: str) -> list[str]:
    flags = ", ".join((*valid_flags_for(name), "--help"))
    return [
        f"Valid flags for {name}: {flags}",
        f"Usage: {_USAGE[name]}",
    ]


def parse_subcommand_args(name: str, args: Sequence[str]) -> ParsedCommand:
    """Strictly parse options, switches, and positionals for one subcommand."""
    value_opts, switches = _COMMAND_SPECS[name]
    positionals: list[str] = []
    parsed_opts: dict[str, str] = {}
    parsed_switches: set[str] = set()

    i = 0
    end_of_opts = False
    while i < len(args):
        token = args[i]
        if end_of_opts:
            positionals.append(token)
            i += 1
            continue
        if token == "--":
            end_of_opts = True
            i += 1
            continue
        if token.startswith("--"):
            body = token[2:]
            if "=" in body:
                opt_name, opt_val = body.split("=", 1)
                if opt_name in switches:
                    raise usage_error(
                        f"Flag --{opt_name} does not take a value.",
                        _flag_help_lines(name),
                    )
                if opt_name not in value_opts:
                    raise usage_error(
                        f"Unknown option --{opt_name} for {name}.",
                        _flag_help_lines(name),
                    )
                if opt_name in parsed_opts:
                    raise usage_error(
                        f"Repeated option --{opt_name} for {name}.",
                        [f"Specify --{opt_name} at most once.", *_flag_help_lines(name)],
                    )
                parsed_opts[opt_name] = opt_val
                i += 1
                continue
            if body in switches:
                if body in parsed_switches:
                    raise usage_error(
                        f"Repeated flag --{body} for {name}.",
                        [f"Specify --{body} at most once.", *_flag_help_lines(name)],
                    )
                parsed_switches.add(body)
                i += 1
                continue
            if body in value_opts:
                if body in parsed_opts:
                    raise usage_error(
                        f"Repeated option --{body} for {name}.",
                        [f"Specify --{body} at most once.", *_flag_help_lines(name)],
                    )
                if i + 1 >= len(args) or args[i + 1].startswith("--"):
                    raise usage_error(
                        f"Option --{body} requires a value.",
                        _flag_help_lines(name),
                    )
                parsed_opts[body] = args[i + 1]
                i += 2
                continue
            raise usage_error(
                f"Unknown option --{body} for {name}.",
                _flag_help_lines(name),
            )
        if token.startswith("-") and token != "-":
            raise usage_error(
                f"Unknown flag {token} for {name}.",
                _flag_help_lines(name),
            )
        positionals.append(token)
        i += 1

    return ParsedCommand(
        name=name,
        positionals=tuple(positionals),
        options=parsed_opts,
        switches=frozenset(parsed_switches),
    )


def _default_is_tty() -> bool:
    return bool(sys.stdin.isatty() and sys.stdout.isatty())


def main(
    argv: Sequence[str] | None = None,
    *,
    is_tty: Callable[[], bool] = _default_is_tty,
) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    try:
        if not args:
            if is_tty():
                return cmd_tui(
                    ParsedCommand("tui", (), {}, frozenset()),
                    is_tty=is_tty,
                )
            return cmd_home()

        first = args[0]
        rest = args[1:]
        if first in _VERSION_FLAGS:
            if rest:
                raise usage_error(
                    f"{first} takes no further arguments.",
                    [f"Run {PROG} {first} on its own, or run {PROG} --help."],
                )
            sys.stdout.write(f"{VERSION}\n")
            sys.stdout.flush()
            return int(ExitCode.OK)

        if first in _HELP_FLAGS:
            if rest:
                raise usage_error(
                    f"{first} takes no further arguments.",
                    [f"Run {PROG} --help on its own, or {PROG} <command> --help."],
                )
            sys.stdout.write(_TOP_HELP)
            sys.stdout.flush()
            return int(ExitCode.OK)

        if first.startswith("-") and first != "-":
            raise usage_error(
                f"Unknown flag: {first}",
                [
                    f"Valid flags: {', '.join(_ROOT_FLAGS)}",
                    f"Commands: {', '.join(_COMMAND_SPECS)}",
                ],
            )

        if first not in _COMMAND_SPECS:
            raise usage_error(
                f"Unknown command: {first!r}",
                [
                    f"Valid commands: {', '.join(_COMMAND_SPECS)}",
                    f"{PROG} --help",
                ],
            )

        if any(tok in _HELP_FLAGS for tok in rest):
            sys.stdout.write(_SUBCOMMAND_HELP[first])
            sys.stdout.flush()
            return int(ExitCode.OK)

        parsed = parse_subcommand_args(first, rest)
        if first == "board":
            return cmd_board(parsed)
        if first == "show":
            return cmd_show(parsed)
        if first == "decide":
            return cmd_decide(parsed)
        if first == "defer":
            return cmd_defer(parsed)
        if first == "projects":
            return cmd_projects(parsed)
        if first == "recurring":
            return cmd_recurring(parsed)
        if first == "doctor":
            return cmd_doctor(parsed)
        if first == "setup":
            return cmd_setup(parsed)
        if first == "context":
            return cmd_context(parsed)
        if first == "tui":
            return cmd_tui(parsed, is_tty=is_tty)

        raise usage_error(f"Unhandled command: {first!r}", [f"{PROG} --help"])
    except CliError as exc:
        write_document(error_document(exc))
        return int(exc.exit_code)
