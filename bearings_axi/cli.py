"""Strict hand-rolled CLI parser and dispatcher for bearings-axi."""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence

from .commands import (
    cmd_board,
    cmd_decide,
    cmd_defer,
    cmd_doctor,
    cmd_projects,
    cmd_recurring,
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

_COMMAND_SPECS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # command: (value_options, boolean_switches)
    "tui": (
        frozenset({"home", "fm-root", "project", "refresh", "timeout"}),
        frozenset({"all-decisions"}),
    ),
    "board": (
        frozenset({"home", "fm-root", "project", "column", "owner", "timeout"}),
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
        frozenset({"home", "fm-root", "timeout"}),
        frozenset(),
    ),
    "recurring": (
        frozenset({"home", "fm-root"}),
        frozenset(),
    ),
    "doctor": (
        frozenset({"home", "fm-root", "timeout"}),
        frozenset(),
    ),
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
  {PROG} --version | -v | -V    Print version

Run '{PROG} <command> --help' for command-specific options.
"""

_SUBCOMMAND_HELP: dict[str, str] = {
    "tui": (
        f"Usage: {PROG} tui [--home PATH] [--fm-root PATH] [--project NAME] "
        f"[--refresh SECONDS] [--timeout SECONDS] [--all-decisions]\n\n"
        f"Launch the interactive Kanban TUI (exits 2 when not attached to a TTY).\n"
        f"Auto-refresh defaults to {DEFAULT_REFRESH_SECONDS}s "
        f"(minimum {MIN_REFRESH_SECONDS}s, or 0 to disable).\n"
    ),
    "board": (
        f"Usage: {PROG} board [--home PATH] [--fm-root PATH] [--project NAME] "
        f"[--column COL] [--owner HOME] [--all-decisions] [--all-landed] "
        f"[--all-queued] [--timeout SECONDS] [--json]\n\n"
        f"Print the compact TOON (or --json) Kanban board without opening a TUI.\n"
        f"Columns: captains_call, underway, charted_next, landed.\n"
    ),
    "show": (
        f"Usage: {PROG} show <task-id> [--full] [--home PATH] [--fm-root PATH] "
        f"[--timeout SECONDS]\n\n"
        f"Display task details via fm-tasks-axi.sh show <id> --full.\n"
        f"Body is truncated at 1500 chars unless --full is passed.\n"
    ),
    "decide": (
        f"Usage: {PROG} decide <task-id> --answer TEXT [--label TEXT] [--release] "
        f"[--home PATH] [--fm-root PATH] [--timeout SECONDS]\n\n"
        f"Record a captain decision through fm-captain-hold.sh.\n"
    ),
    "defer": (
        f"Usage: {PROG} defer <task-id> --until YYYY-MM-DD [--reason TEXT] "
        f"[--home PATH] [--fm-root PATH] [--timeout SECONDS]\n\n"
        f"Defer a captain-held task via fm-captain-hold.sh hold --until.\n"
    ),
    "projects": (
        f"Usage: {PROG} projects [--home PATH] [--fm-root PATH] [--timeout SECONDS]\n\n"
        "List registered projects from data/projects.md with posture and status breakdown.\n"
    ),
    "recurring": (
        f"Usage: {PROG} recurring [--home PATH] [--fm-root PATH]\n\n"
        f"List recurring jobs from data/recurring.toml with schedule, runner, and last activity.\n"
    ),
    "doctor": (
        f"Usage: {PROG} doctor [--home PATH] [--fm-root PATH] [--timeout SECONDS]\n\n"
        f"Check FM_HOME, Firstmate scripts, jq, tasks-axi, snapshot health, and bindings.\n"
        f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s.\n"
    ),
}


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
                        [f"{PROG} {name} --help"],
                    )
                if opt_name not in value_opts:
                    raise usage_error(
                        f"Unknown option --{opt_name} for {name}.",
                        [f"{PROG} {name} --help"],
                    )
                parsed_opts[opt_name] = opt_val
                i += 1
                continue
            if body in switches:
                parsed_switches.add(body)
                i += 1
                continue
            if body in value_opts:
                if i + 1 >= len(args) or args[i + 1].startswith("--"):
                    raise usage_error(
                        f"Option --{body} requires a value.",
                        [f"{PROG} {name} --help"],
                    )
                parsed_opts[body] = args[i + 1]
                i += 2
                continue
            raise usage_error(
                f"Unknown option --{body} for {name}.",
                [f"{PROG} {name} --help"],
            )
        if token.startswith("-") and token != "-":
            raise usage_error(
                f"Unknown flag {token} for {name}.",
                [f"{PROG} {name} --help"],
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
            return cmd_board(ParsedCommand("board", (), {}, frozenset()))

        first = args[0]
        if first in _HELP_FLAGS:
            sys.stdout.write(_TOP_HELP)
            sys.stdout.flush()
            return int(ExitCode.OK)

        if first not in _COMMAND_SPECS:
            raise usage_error(
                f"Unknown command: {first!r}",
                [f"{PROG} --help", f"{PROG} board", f"{PROG} tui"],
            )

        rest = args[1:]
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
        if first == "tui":
            return cmd_tui(parsed, is_tty=is_tty)

        raise usage_error(f"Unhandled command: {first!r}", [f"{PROG} --help"])
    except CliError as exc:
        write_document(error_document(exc))
        return int(exc.exit_code)
