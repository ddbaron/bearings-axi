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
    PROG,
    CliError,
    ExitCode,
    ParsedCommand,
    usage_error,
)
from .output import error_document, write_document
from .specs import COMMAND_SPECS

_HELP_FLAGS = frozenset({"-h", "--help"})
_VERSION_FLAGS = frozenset({"--version", "-v", "-V"})
_ROOT_FLAGS = ("--help", "-h", "--version", "-v", "-V")

_COMMAND_SPECS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    name: (spec.value_options, spec.switches) for name, spec in COMMAND_SPECS.items()
}
_USAGE: dict[str, str] = {name: spec.usage for name, spec in COMMAND_SPECS.items()}
_SUBCOMMAND_HELP: dict[str, str] = {
    name: spec.format_help() for name, spec in COMMAND_SPECS.items()
}

_TOP_HELP = f"""{PROG} - Terminal Kanban TUI and AXI CLI for Firstmate

Usage:
  {PROG}                        Open TUI on TTY, or print TOON board when piped
  {PROG} tui [options]          {COMMAND_SPECS["tui"].summary}
  {PROG} board [options]        {COMMAND_SPECS["board"].summary}
  {PROG} show <task-id> [--full] {COMMAND_SPECS["show"].summary}
  {PROG} decide <task-id> --answer TEXT [--label TEXT] [--release]
  {PROG} defer <task-id> --until YYYY-MM-DD [--reason TEXT]
  {PROG} projects [options]     {COMMAND_SPECS["projects"].summary}
  {PROG} recurring [options]    {COMMAND_SPECS["recurring"].summary}
  {PROG} doctor [options]       {COMMAND_SPECS["doctor"].summary}
  {PROG} setup hooks [options]  {COMMAND_SPECS["setup"].summary}
  {PROG} context [options]      {COMMAND_SPECS["context"].summary}
  {PROG} --version | -v | -V    Print version

Run '{PROG} <command> --help' for command-specific options and examples.
"""


def valid_flags_for(name: str) -> tuple[str, ...]:
    """Return sorted CLI flag names (with leading --) accepted by a subcommand."""
    return COMMAND_SPECS[name].valid_flags


def _flag_help_lines(name: str) -> list[str]:
    flags = ", ".join((*valid_flags_for(name), "--help"))
    return [
        f"Valid flags for {name}: {flags}",
        f"Usage: {_USAGE[name]}",
    ]


def parse_subcommand_args(name: str, args: Sequence[str]) -> ParsedCommand:
    """Strictly parse options, switches, and positionals for one subcommand."""
    spec = COMMAND_SPECS[name]
    value_opts, switches = spec.value_options, spec.switches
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
                    f"Commands: {', '.join(COMMAND_SPECS)}",
                ],
            )

        if first not in COMMAND_SPECS:
            raise usage_error(
                f"Unknown command: {first!r}",
                [
                    f"Valid commands: {', '.join(COMMAND_SPECS)}",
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
