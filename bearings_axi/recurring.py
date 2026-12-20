"""Read-only loader for Firstmate data/recurring.toml and bounded report previews.

Strictly read-only: never executes launchctl, check scripts, or any state-mutating command.
"""

from __future__ import annotations

import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .contracts import MAX_REPORT_BYTES, HomeConfig


@dataclass(frozen=True)
class RecurringJob:
    """One recurring job entry from data/recurring.toml."""

    id: str
    name: str
    schedule: str
    runner: str
    source: str
    project: str = ""
    activity_path: str = ""
    report_path: str = ""
    notes: str = ""
    last_activity: str = "-"
    last_activity_epoch: float | None = None


@dataclass(frozen=True)
class RecurringLoadResult:
    """Result of loading data/recurring.toml, with a calm notice on missing/malformed input."""

    jobs: tuple[RecurringJob, ...]
    notice: str = ""


def resolve_recurring_path(raw: str, fm_home: Path) -> Path | None:
    """Resolve a recurring.toml path (~ expands to HOME; relative paths live under fm_home)."""
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned.startswith("~"):
        return Path(cleaned).expanduser()
    candidate = Path(cleaned)
    if candidate.is_absolute():
        return candidate
    return fm_home / candidate


def format_relative_mtime(mtime: float, *, now: float | None = None) -> str:
    """Format a file modification time as a compact relative duration."""
    now_ts = time.time() if now is None else now
    delta = int(now_ts - mtime)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{delta // 60}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    return f"{delta // 86400}d ago"


def _opt_str(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def load_recurring_jobs(
    config: HomeConfig,
    *,
    now: float | None = None,
) -> RecurringLoadResult:
    """Load and parse data/recurring.toml read-only, never raising on missing or malformed files."""
    toml_path = config.data_dir / "recurring.toml"
    try:
        toml_is_file = toml_path.is_file()
    except (OSError, ValueError):
        return RecurringLoadResult(
            jobs=(),
            notice="Could not parse data/recurring.toml; check TOML syntax.",
        )
    if not toml_is_file:
        return RecurringLoadResult(
            jobs=(),
            notice="No recurring jobs file found (data/recurring.toml).",
        )

    try:
        raw_text = toml_path.read_text(encoding="utf-8")
        parsed = tomllib.loads(raw_text)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return RecurringLoadResult(
            jobs=(),
            notice="Could not parse data/recurring.toml; check TOML syntax.",
        )

    raw_jobs = parsed.get("job")
    if raw_jobs is None:
        return RecurringLoadResult(
            jobs=(),
            notice="No recurring jobs defined in data/recurring.toml.",
        )
    if not isinstance(raw_jobs, list):
        return RecurringLoadResult(
            jobs=(),
            notice="Invalid recurring jobs format in data/recurring.toml.",
        )

    jobs: list[RecurringJob] = []
    for entry in raw_jobs:
        if not isinstance(entry, dict):
            return RecurringLoadResult(
                jobs=(),
                notice="Invalid recurring job entry in data/recurring.toml.",
            )
        jid = _opt_str(entry.get("id"))
        name = _opt_str(entry.get("name")) or jid
        if not jid and not name:
            continue
        activity_raw = _opt_str(entry.get("activity"))
        last_activity = "-"
        last_epoch: float | None = None
        try:
            resolved_act = resolve_recurring_path(activity_raw, config.fm_home)
        except (OSError, RuntimeError, ValueError):
            resolved_act = None
        if resolved_act is not None:
            try:
                st = resolved_act.stat()
                last_epoch = st.st_mtime
                last_activity = format_relative_mtime(st.st_mtime, now=now)
            except (OSError, ValueError):
                last_activity = "-"
                last_epoch = None

        jobs.append(
            RecurringJob(
                id=jid or name,
                name=name,
                schedule=_opt_str(entry.get("schedule")) or "-",
                runner=_opt_str(entry.get("runner")) or "-",
                source=_opt_str(entry.get("source")) or "-",
                project=_opt_str(entry.get("project")),
                activity_path=activity_raw,
                report_path=_opt_str(entry.get("report")),
                notes=_opt_str(entry.get("notes")),
                last_activity=last_activity,
                last_activity_epoch=last_epoch,
            )
        )

    if not jobs:
        return RecurringLoadResult(
            jobs=(),
            notice="No recurring jobs defined in data/recurring.toml.",
        )
    return RecurringLoadResult(jobs=tuple(jobs), notice="")


def read_recurring_report(
    config: HomeConfig,
    report_path: str,
    *,
    max_bytes: int = MAX_REPORT_BYTES,
) -> tuple[str, bool, str]:
    """Read a recurring job's optional report file read-only with a strict byte cap."""
    try:
        resolved = resolve_recurring_path(report_path, config.fm_home)
    except (OSError, RuntimeError, ValueError):
        return "", False, f"Could not read report file: {report_path}"
    if resolved is None:
        return "", False, ""
    try:
        report_is_file = resolved.is_file()
    except (OSError, RuntimeError, ValueError):
        return "", False, f"Could not read report file: {report_path}"
    if not report_is_file:
        return "", False, f"Report file not found: {report_path}"
    try:
        with resolved.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except (OSError, ValueError):
        return "", False, f"Could not read report file: {report_path}"
    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
    return raw.decode("utf-8", errors="replace"), truncated, ""
