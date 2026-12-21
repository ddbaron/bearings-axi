"""Cross-module contracts, constants, and data models for bearings-axi."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path

PROG = "bearings-axi"
DIST_NAME = "bearings-axi"
DESCRIPTION = (
    "Terminal Kanban TUI and AXI CLI for visualizing Firstmate projects, "
    "tasks, and captain decisions."
)

FM_HOME_ENV = "FM_HOME"
FM_ROOT_OVERRIDE_ENV = "FM_ROOT_OVERRIDE"
FM_DATA_OVERRIDE_ENV = "FM_DATA_OVERRIDE"

DEFAULT_REFRESH_SECONDS = 60
MIN_REFRESH_SECONDS = 15
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_CONTEXT_TIMEOUT = 3.0
DECISION_TIMEOUT_SECONDS = 15.0
DETAIL_TIMEOUT_SECONDS = 10.0

TASK_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

MISSING_HOME_MESSAGE = "Firstmate home is not configured (set FM_HOME or pass --home PATH)."
MISSING_HOME_HELP: tuple[str, ...] = (
    "export FM_HOME=/path/to/firstmate",
    f"{PROG} board --home /path/to/firstmate",
    f"{PROG} doctor --home /path/to/firstmate",
)

MAX_DECISION_BYTES = 8192
MAX_REPORT_BYTES = 262144
DEFAULT_BODY_TRUNCATE_CHARS = 1500

RECONCILE_SOURCE_ID = "bearings-tui"
PROVENANCE_SOURCE = "bearings-axi"
RESERVED_RECONCILE_WORD = "reconcile"

COLUMN_CAPTAINS_CALL = "captains_call"
COLUMN_UNDERWAY = "underway"
COLUMN_CHARTED_NEXT = "charted_next"
COLUMN_LANDED = "landed"

VALID_COLUMNS = (
    COLUMN_CAPTAINS_CALL,
    COLUMN_UNDERWAY,
    COLUMN_CHARTED_NEXT,
    COLUMN_LANDED,
)

COLUMN_LABELS: dict[str, str] = {
    COLUMN_CAPTAINS_CALL: "Captain's Call",
    COLUMN_UNDERWAY: "Underway",
    COLUMN_CHARTED_NEXT: "Charted Next",
    COLUMN_LANDED: "Recently Landed",
}

WARNING_GATE_IDS = frozenset({"(main-inventory)", "(return-catchup)"})


class ExitCode(IntEnum):
    OK = 0
    FAILURE = 1
    USAGE = 2


class CliError(Exception):
    """A translated, user-facing failure with corrective help."""

    def __init__(
        self,
        exit_code: ExitCode,
        message: str,
        help_lines: str | tuple[str, ...] | list[str],
    ) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.message = message
        if isinstance(help_lines, str):
            self.help_lines: tuple[str, ...] = (help_lines,)
        else:
            self.help_lines = tuple(help_lines)


def usage_error(message: str, help_lines: str | tuple[str, ...] | list[str]) -> CliError:
    return CliError(ExitCode.USAGE, message, help_lines)


def failure(message: str, help_lines: str | tuple[str, ...] | list[str]) -> CliError:
    return CliError(ExitCode.FAILURE, message, help_lines)


class HomeNotConfiguredError(CliError):
    """Raised when neither --home nor FM_HOME is configured."""

    def __init__(self) -> None:
        super().__init__(ExitCode.FAILURE, MISSING_HOME_MESSAGE, MISSING_HOME_HELP)


@dataclass(frozen=True)
class ParsedCommand:
    """Grammatically valid subcommand invocation before domain validation."""

    name: str
    positionals: tuple[str, ...]
    options: Mapping[str, str]
    switches: frozenset[str]


@dataclass(frozen=True)
class HomeConfig:
    """Resolved Firstmate home and script root."""

    fm_home: Path
    fm_root: Path
    data_dir: Path
    bin_dir: Path


@dataclass(frozen=True)
class ProjectEntry:
    """One project registered in data/projects.md."""

    name: str
    mode: str  # mechanical mode: no-mistakes | direct-PR | local-only
    raw_mode: str  # registered mode including no-mistakes-prod-only
    yolo: bool
    branch_prefix: str
    forge: str  # none | gerrit | forgejo | external
    pr: str  # auto | manual
    description: str
    added: str | None = None

    @property
    def posture_badge(self) -> str:
        parts = [self.raw_mode]
        if self.yolo:
            parts.append("+yolo")
        if self.forge != "none":
            parts.append(f"forge={self.forge}")
        if self.pr != "auto":
            parts.append(f"pr={self.pr}")
        if self.branch_prefix != "fm/":
            parts.append(f"branch={self.branch_prefix}")
        return " ".join(parts)


@dataclass(frozen=True)
class ProjectBoardSummary:
    """Per-project Kanban status breakdown and latest activity for sorting and display."""

    project: ProjectEntry
    call: int = 0
    underway: int = 0
    next_queued: int = 0
    landed: int = 0
    latest_activity: str | None = None

    @property
    def total(self) -> int:
        return self.call + self.underway + self.next_queued + self.landed

    @property
    def tier(self) -> int:
        """Most urgent Kanban tier: 1=call, 2=underway, 3=next, 4=landed, 5=none."""
        if self.call > 0:
            return 1
        if self.underway > 0:
            return 2
        if self.next_queued > 0:
            return 3
        if self.landed > 0:
            return 4
        return 5

    @property
    def breakdown(self) -> str:
        """Compact per-status breakdown (omits zero statuses, no em dashes)."""
        parts: list[str] = []
        if self.call:
            parts.append(f"{self.call} call")
        if self.underway:
            parts.append(f"{self.underway} underway")
        if self.next_queued:
            parts.append(f"{self.next_queued} next")
        if self.landed:
            parts.append(f"{self.landed} landed")
        return " · ".join(parts)


@dataclass(frozen=True)
class Card:
    """A single Kanban card in one of the four Bearings columns."""

    id: str
    column: str
    title: str
    summary: str
    owner: str = "(main)"
    kind: str = ""
    state: str = ""
    repo: str | None = None
    project: str | None = None
    doing: str = ""
    question: str = ""
    reason: str = ""
    blocked_by: str = ""
    filed: str | None = None
    activity_at: str | None = None
    artifact: str = ""
    pr_url: str | None = None
    report_path: str | None = None
    is_warning: bool = False
    also_underway: bool = False
    has_captain_hold: bool = False
    hold_bucket: str | None = None
    key: str = ""


@dataclass(frozen=True)
class SecondmateStatus:
    """Summary of one secondmate home in the snapshot."""

    id: str
    state: str
    source: str
    freshness: str


@dataclass(frozen=True)
class BoardView:
    """Projected 4-column Kanban board built from fm-bearings.v1 + projects.md."""

    home: str
    generated: str
    columns: Mapping[str, tuple[Card, ...]]
    counts: Mapping[str, int]
    proven_clear: bool
    contributions_checked: int
    contributions_known: int
    secondmates: tuple[SecondmateStatus, ...] = ()
    secondmate_reconcile: tuple[Mapping[str, object], ...] = ()
    omitted: tuple[Mapping[str, str], ...] = ()
    warnings: tuple[Card, ...] = ()
    projects: tuple[ProjectEntry, ...] = ()
    recorded_prs: Mapping[str, str] = field(default_factory=dict)
    reports: Mapping[str, str] = field(default_factory=dict)
    is_filtered: bool = False


@dataclass(frozen=True)
class TaskMeta:
    """Lightweight per-task metadata from batched fm-tasks-axi.sh list."""

    id: str
    repo: str = ""
    kind: str = ""
    state: str = ""
    created: str = ""
    closed: str = ""


@dataclass(frozen=True)
class TaskDetail:
    """Full task details returned by fm-tasks-axi.sh show <id> --full."""

    id: str
    title: str
    state: str
    blocked: bool
    blocked_by: str
    held: bool
    hold_reason: str
    hold_kind: str
    hold_until: str
    kind: str
    repo: str
    priority: str
    created: str
    closed: str
    deps: tuple[str, ...]
    links: tuple[str, ...]
    body: str
    raw_data: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class DecisionResult:
    """Outcome of a decision mutation routed through fm-captain-hold.sh."""

    action: str  # answer | release | defer | reconcile
    task_id: str
    status: str  # closed | released | deferred | reconcile
    message: str
    stdout: str
    stderr: str
