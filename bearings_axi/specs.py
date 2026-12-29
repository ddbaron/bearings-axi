"""Single-source field declarations and CLI command specifications."""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from dataclasses import dataclass

from ._version import VERSION
from .contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_CHARTED_NEXT,
    COLUMN_LANDED,
    COLUMN_UNDERWAY,
    DEFAULT_BODY_TRUNCATE_CHARS,
    DEFAULT_CONTEXT_TIMEOUT,
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    MIN_REFRESH_SECONDS,
    PROG,
)

BOARD_FIELDS: tuple[str, ...] = (
    "id",
    "column",
    "owner",
    "title",
    "summary",
    "state",
    "kind",
    "repo",
    "project",
    "filed",
    "activity_at",
    "artifact",
    "pr_url",
    "reason",
    "blocked_by",
    "doing",
    "question",
    "name",
    "what",
)

BOARD_DEFAULT_FIELDS_BY_COLUMN: dict[str, tuple[str, ...]] = {
    COLUMN_CAPTAINS_CALL: ("id", "owner", "summary"),
    COLUMN_UNDERWAY: ("id", "state", "repo", "name"),
    COLUMN_CHARTED_NEXT: ("id", "kind", "filed", "title"),
    COLUMN_LANDED: ("id", "owner", "artifact", "what"),
    "warnings": ("id", "owner", "reason", "title"),
}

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
PROJECT_EXTRA_FIELDS: tuple[str, ...] = tuple(
    field for field in PROJECT_ALL_FIELDS if field not in PROJECT_DEFAULT_FIELDS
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
RECURRING_EXTRA_FIELDS: tuple[str, ...] = tuple(
    field for field in RECURRING_ALL_FIELDS if field not in RECURRING_DEFAULT_FIELDS
)


def flag_suffix(
    pairs: Sequence[tuple[str, str | None]],
    switches: Sequence[tuple[str, bool]] = (),
) -> str:
    parts = [f"--{name} {shlex.quote(val)}" for name, val in pairs if val]
    parts.extend(f"--{name}" for name, enabled in switches if enabled)
    return (" " + " ".join(parts)) if parts else ""


def scope_flag_suffix(home_opt: str | None, fm_root_opt: str | None) -> str:
    return flag_suffix((("home", home_opt), ("fm-root", fm_root_opt)))


@dataclass(frozen=True)
class CommandSpec:
    """Authoritative declaration for one CLI subcommand."""

    name: str
    value_options: frozenset[str]
    switches: frozenset[str]
    usage: str
    summary: str
    description: str
    examples: tuple[str, ...]

    @property
    def valid_flags(self) -> tuple[str, ...]:
        return tuple(sorted(f"--{flag}" for flag in (self.value_options | self.switches)))

    def format_help(self) -> str:
        examples_block = "\n".join(f"  {example}" for example in self.examples)
        return f"Usage: {self.usage}\n\n{self.description}\n\nExamples:\n{examples_block}\n"


COMMAND_SPECS: dict[str, CommandSpec] = {
    "tui": CommandSpec(
        name="tui",
        value_options=frozenset({"home", "fm-root", "project", "refresh", "timeout"}),
        switches=frozenset({"all-decisions"}),
        usage=(
            f"{PROG} tui [--home PATH] [--fm-root PATH] [--project NAME] "
            f"[--refresh SECONDS] [--timeout SECONDS] [--all-decisions]"
        ),
        summary="Always open the interactive Kanban TUI",
        description=(
            f"Launch the interactive Kanban TUI (exits 2 when not attached to a TTY).\n"
            f"Auto-refresh defaults to {DEFAULT_REFRESH_SECONDS}s "
            f"(minimum {MIN_REFRESH_SECONDS}s, or 0 to disable). "
            f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s."
        ),
        examples=(
            f"{PROG} tui",
            f"{PROG} tui --project bearings-axi --refresh 60",
            f"{PROG} tui --home /path/to/firstmate --refresh 0",
        ),
    ),
    "board": CommandSpec(
        name="board",
        value_options=frozenset(
            {"home", "fm-root", "project", "column", "owner", "fields", "timeout"}
        ),
        switches=frozenset({"all-decisions", "all-landed", "all-queued", "json"}),
        usage=(
            f"{PROG} board [--home PATH] [--fm-root PATH] [--project NAME] "
            f"[--column COL] [--owner HOME] [--fields LIST] [--all-decisions] "
            f"[--all-landed] [--all-queued] [--timeout SECONDS] [--json]"
        ),
        summary="Print compact TOON (or --json) Kanban board",
        description=(
            f"Print the compact TOON (or --json) Kanban board without opening a TUI.\n"
            f"Columns: captains_call, underway, charted_next, landed. "
            f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s.\n"
            f"Use --fields to select explicit fields for cards and warnings: "
            f"{', '.join(BOARD_FIELDS)}."
        ),
        examples=(
            f"{PROG} board",
            f"{PROG} board --project bearings-axi --column captains_call",
            f"{PROG} board --fields id,owner,state,title --all-decisions",
        ),
    ),
    "show": CommandSpec(
        name="show",
        value_options=frozenset({"home", "fm-root", "timeout"}),
        switches=frozenset({"full"}),
        usage=f"{PROG} show <task-id> [--full] [--home PATH] [--fm-root PATH] [--timeout SECONDS]",
        summary="Show full task detail in TOON",
        description=(
            f"Display task details via fm-tasks-axi.sh show <id> --full.\n"
            "Includes the registered project name and description from data/projects.md "
            "when available.\n"
            f"Body is truncated at {DEFAULT_BODY_TRUNCATE_CHARS} chars unless --full is passed. "
            f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s."
        ),
        examples=(
            f"{PROG} show call-design-1",
            f"{PROG} show call-design-1 --full",
            f"{PROG} show call-design-1 --home /path/to/firstmate",
        ),
    ),
    "decide": CommandSpec(
        name="decide",
        value_options=frozenset({"home", "fm-root", "answer", "label", "timeout"}),
        switches=frozenset({"release"}),
        usage=(
            f"{PROG} decide <task-id> --answer TEXT [--label TEXT] [--release] "
            f"[--home PATH] [--fm-root PATH] [--timeout SECONDS]"
        ),
        summary="Record a captain decision via fm-captain-hold.sh",
        description=(
            "Record a captain decision through fm-captain-hold.sh.\n"
            "Pass --release to release a live/in_flight task; otherwise records a close.\n"
            "Already-closed or already-released tasks return status skipped with exit 0."
        ),
        examples=(
            f'{PROG} decide call-design-1 --answer "Option A: Python + Textual"',
            f'{PROG} decide call-underway-1 --answer "Proceed with migration" --release',
            f'{PROG} decide call-design-1 --answer "Use TOON" --label "Option A"',
        ),
    ),
    "defer": CommandSpec(
        name="defer",
        value_options=frozenset({"home", "fm-root", "until", "reason", "timeout"}),
        switches=frozenset(),
        usage=(
            f"{PROG} defer <task-id> --until YYYY-MM-DD [--reason TEXT] "
            f"[--home PATH] [--fm-root PATH] [--timeout SECONDS]"
        ),
        summary="Defer a captain-held task with --until YYYY-MM-DD",
        description=(
            "Defer a captain-held task via fm-captain-hold.sh hold --until.\n"
            "If --reason is omitted, preserves the existing hold reason or task title."
        ),
        examples=(
            f"{PROG} defer call-design-1 --until 2026-12-31",
            f'{PROG} defer call-design-1 --until 2026-12-31 --reason "Revisit after launch"',
            f"{PROG} defer call-design-1 --until 2026-12-31 --home /path/to/firstmate",
        ),
    ),
    "projects": CommandSpec(
        name="projects",
        value_options=frozenset({"home", "fm-root", "fields", "timeout"}),
        switches=frozenset(),
        usage=(
            f"{PROG} projects [--home PATH] [--fm-root PATH] [--fields LIST] [--timeout SECONDS]"
        ),
        summary="List registered projects from data/projects.md",
        description=(
            "List registered projects from data/projects.md ordered by Kanban urgency.\n"
            f"Default fields: {','.join(PROJECT_DEFAULT_FIELDS)}.\n"
            f"Additional --fields: {','.join(PROJECT_EXTRA_FIELDS)}."
        ),
        examples=(
            f"{PROG} projects",
            f"{PROG} projects --fields name,status,mode,yolo,forge,pr,branch",
            f"{PROG} projects --home /path/to/firstmate",
        ),
    ),
    "recurring": CommandSpec(
        name="recurring",
        value_options=frozenset({"home", "fm-root", "fields"}),
        switches=frozenset(),
        usage=f"{PROG} recurring [--home PATH] [--fm-root PATH] [--fields LIST]",
        summary="List recurring jobs from data/recurring.toml",
        description=(
            "List recurring jobs from data/recurring.toml (strictly read-only).\n"
            f"Default fields: {','.join(RECURRING_DEFAULT_FIELDS)}.\n"
            f"Additional --fields: {','.join(RECURRING_EXTRA_FIELDS)}."
        ),
        examples=(
            f"{PROG} recurring",
            f"{PROG} recurring --fields id,name,schedule,runner,project,last_activity",
            f"{PROG} recurring --home /path/to/firstmate",
        ),
    ),
    "doctor": CommandSpec(
        name="doctor",
        value_options=frozenset({"home", "fm-root", "timeout"}),
        switches=frozenset(),
        usage=f"{PROG} doctor [--home PATH] [--fm-root PATH] [--timeout SECONDS]",
        summary="Check Firstmate home, scripts, and snapshot health",
        description=(
            "Check FM_HOME, Firstmate scripts, jq, tasks-axi, snapshot health, and bindings.\n"
            f"Always emits problem_count (including 0). "
            f"Default timeout is {int(DEFAULT_TIMEOUT_SECONDS)}s."
        ),
        examples=(
            f"{PROG} doctor",
            f"{PROG} doctor --home /path/to/firstmate",
            f"{PROG} doctor --home /path/to/firstmate --timeout 15",
        ),
    ),
    "setup": CommandSpec(
        name="setup",
        value_options=frozenset(),
        switches=frozenset({"project", "user", "status", "uninstall", "dry-run"}),
        usage=f"{PROG} setup hooks [--project | --user] [--status | --uninstall] [--dry-run]",
        summary="Opt in to session-start context hooks/plugins",
        description=(
            "Opt in to SessionStart ambient context for Claude Code, Codex, and OpenCode.\n"
            "Requires a persistent install; disposable uvx/pipx-run installs are refused.\n"
            "Defaults to --project scope (current directory). Use --user for user-level config.\n"
            "Idempotent: rerun to repair a moved executable path; "
            "--dry-run previews without writing.\n"
            "Note for Codex: enable `[features] hooks = true` and review workspace hooks "
            "with `/hooks`."
        ),
        examples=(
            f"{PROG} setup hooks --dry-run",
            f"{PROG} setup hooks",
            f"{PROG} setup hooks --user --status",
        ),
    ),
    "context": CommandSpec(
        name="context",
        value_options=frozenset({"home", "fm-root", "timeout"}),
        switches=frozenset(),
        usage=f"{PROG} context [--home PATH] [--fm-root PATH] [--timeout SECONDS]",
        summary="Print compact session-start Firstmate context",
        description=(
            "Emit a compact, directory-aware, bounded, read-only Firstmate summary for "
            "session start (always exit 0).\n"
            f"Default timeout is {int(DEFAULT_CONTEXT_TIMEOUT)}s "
            "(strictly below the 5s hook/plugin budget)."
        ),
        examples=(
            f"{PROG} context",
            f"{PROG} context --home /path/to/firstmate",
            f"{PROG} context --timeout 2",
        ),
    ),
}

SKILL_CLI_ORDER: tuple[str, ...] = (
    "board",
    "show",
    "decide",
    "defer",
    "projects",
    "recurring",
    "doctor",
    "context",
    "setup",
    "tui",
)


def render_skill_cli_reference() -> str:
    """Render the generated CLI command and field reference block for SKILL.md."""
    usage_lines = "\n".join(COMMAND_SPECS[name].usage for name in SKILL_CLI_ORDER)
    return "\n".join(
        (
            "```sh",
            usage_lines,
            "```",
            "",
            f"- Version: `{VERSION}` (`--version`, `-v`, `-V` print bare `{VERSION}`).",
            (
                f"- `projects` defaults to {len(PROJECT_DEFAULT_FIELDS)} fields "
                f"(`{','.join(PROJECT_DEFAULT_FIELDS)}`); request additional fields with "
                f"`--fields` (`{','.join(PROJECT_EXTRA_FIELDS)}`)."
            ),
            (
                f"- `recurring` defaults to {len(RECURRING_DEFAULT_FIELDS)} fields "
                f"(`{','.join(RECURRING_DEFAULT_FIELDS)}`); request additional fields with "
                f"`--fields` (`{','.join(RECURRING_EXTRA_FIELDS)}`)."
            ),
            (
                "- `board` defaults to 3–4 compact fields per column; request explicit fields "
                f"for cards and warnings with `--fields` (`{','.join(BOARD_FIELDS)}`)."
            ),
            (
                "- `decide` is idempotent for verified no-ops: an already-closed or "
                "already-released `skipped:` result from `fm-captain-hold.sh` returns "
                "`status: skipped` with exit `0`, while genuine refusals or write failures "
                "exit `1`."
            ),
        )
    )
