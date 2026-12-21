"""Firstmate script bridge with strict non-interference and process-group cleanup.

Reads go exclusively through:
- bin/fm-bearings-snapshot.sh --json --fields gate-text
- bin/fm-tasks-axi.sh list --fields created,closed --limit 1000
- bin/fm-tasks-axi.sh show <id> --full
- bin/fm-captain-hold.sh read-only queries (open, binding)
- data/projects.md (via bearings_axi.projects)
- state/<id>.meta existence checks for live-worker detection
- bounded read-only scout report preview under data/

Writes go exclusively through:
- bin/fm-captain-hold.sh (answer, answers, hold --until, reconcile-requests)

This module never touches state/.lock, state/.wake-queue, watchers, worker
inboxes, or data/backlog.md directly.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path

import toon_format

from .contracts import (
    DECISION_TIMEOUT_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DETAIL_TIMEOUT_SECONDS,
    FM_DATA_OVERRIDE_ENV,
    FM_HOME_ENV,
    FM_ROOT_OVERRIDE_ENV,
    MAX_DECISION_BYTES,
    MAX_REPORT_BYTES,
    PROVENANCE_SOURCE,
    RECONCILE_SOURCE_ID,
    RESERVED_RECONCILE_WORD,
    TASK_ID_RE,
    DecisionResult,
    HomeConfig,
    HomeNotConfiguredError,
    TaskDetail,
    TaskMeta,
    failure,
    usage_error,
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TASK_ID_RE = TASK_ID_RE
_LIST_KEY_RE = re.compile(r"^([A-Za-z0-9_.-]+)\[\d+\]$")
_VERIFIED_SKIPPED_NOOP_REASONS = frozenset(
    {
        "already closed",
        "already answered",
        "already released",
        "not held for the captain",
    }
)


def _kill_process_group(proc: subprocess.Popen[str]) -> None:
    """Terminate a subprocess and its entire process group cleanly."""
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            return
        except OSError:
            proc.terminate()
        try:
            proc.wait(timeout=1.5)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except OSError:
            proc.kill()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
    else:
        proc.kill()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass


class ProcessTracker:
    """Thread-safe registry of live Firstmate subprocesses for clean cancellation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen[str]] = set()

    def register(self, proc: subprocess.Popen[str]) -> None:
        with self._lock:
            self._procs.add(proc)

    def unregister(self, proc: subprocess.Popen[str]) -> None:
        with self._lock:
            self._procs.discard(proc)

    def cancel_all(self) -> None:
        with self._lock:
            procs = list(self._procs)
        for proc in procs:
            _kill_process_group(proc)


def _resolve_path(raw: str, label: str, help_lines: tuple[str, ...]) -> Path:
    try:
        return Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise failure(
            f"Could not resolve {label} path {raw!r}: {exc}",
            help_lines,
        ) from exc


def resolve_home(
    home_opt: str | None = None,
    fm_root_opt: str | None = None,
    env: Mapping[str, str] | None = None,
) -> HomeConfig:
    """Resolve FM_HOME, FM_ROOT_OVERRIDE, and FM_DATA_OVERRIDE from flags/env."""
    environ = os.environ if env is None else env
    raw_home = home_opt or environ.get(FM_HOME_ENV)
    home_help = (
        "export FM_HOME=/path/to/firstmate",
        "bearings-axi board --home /path/to/firstmate",
    )
    if not raw_home:
        raise HomeNotConfiguredError()

    fm_home = _resolve_path(raw_home, "Firstmate home", home_help)
    try:
        home_is_dir = fm_home.is_dir()
    except (OSError, ValueError):
        home_is_dir = False
    if not home_is_dir:
        raise failure(
            f"Firstmate home directory does not exist: {fm_home}",
            ["bearings-axi doctor --home /path/to/firstmate"],
        )

    raw_root = fm_root_opt or environ.get(FM_ROOT_OVERRIDE_ENV)
    if raw_root:
        fm_root = _resolve_path(
            raw_root,
            "Firstmate root",
            ("bearings-axi doctor", "bearings-axi board --fm-root /path/to/firstmate"),
        )
    else:
        fm_root = fm_home

    raw_data = environ.get(FM_DATA_OVERRIDE_ENV) if home_opt is None else None
    if raw_data:
        data_dir = _resolve_path(raw_data, "Firstmate data", ("bearings-axi doctor",))
    else:
        data_dir = fm_home / "data"
    bin_dir = fm_root / "bin"
    return HomeConfig(fm_home=fm_home, fm_root=fm_root, data_dir=data_dir, bin_dir=bin_dir)


def _child_env(config: HomeConfig) -> dict[str, str]:
    child = dict(os.environ)
    child[FM_HOME_ENV] = str(config.fm_home)
    child[FM_ROOT_OVERRIDE_ENV] = str(config.fm_root)
    child[FM_DATA_OVERRIDE_ENV] = str(config.data_dir)
    return child


def _script_command(script: Path, args: list[str]) -> list[str]:
    try:
        is_file = script.is_file()
        executable = is_file and os.access(script, os.X_OK)
    except (OSError, ValueError) as exc:
        raise failure(
            f"Could not inspect Firstmate script {script}: {exc}",
            ["bearings-axi doctor", "bearings-axi board --fm-root /path/to/firstmate"],
        ) from exc
    if not is_file:
        raise failure(
            f"Required Firstmate script not found: {script}",
            ["bearings-axi doctor", "bearings-axi board --fm-root /path/to/firstmate"],
        )
    if executable:
        return [str(script), *args]
    return ["bash", str(script), *args]


def _run_script(
    config: HomeConfig,
    script_name: str,
    args: list[str],
    *,
    stdin_text: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> tuple[int, str, str]:
    script = config.bin_dir / script_name
    cmd = _script_command(script, args)
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_child_env(config),
            start_new_session=(os.name == "posix"),
        )
    except (OSError, ValueError) as exc:
        raise failure(
            f"Could not start Firstmate script {script}: {exc}",
            ["bearings-axi doctor", "bearings-axi board --fm-root /path/to/firstmate"],
        ) from exc
    if tracker is not None:
        tracker.register(proc)
    try:
        stdout, stderr = proc.communicate(input=stdin_text, timeout=timeout)
        return proc.returncode, stdout, stderr
    except subprocess.TimeoutExpired as exc:
        _kill_process_group(proc)
        raise failure(
            f"{script_name} timed out after {timeout:.0f}s",
            ["bearings-axi doctor", f"bearings-axi board --timeout {int(timeout) + 15}"],
        ) from exc
    finally:
        if tracker is not None:
            tracker.unregister(proc)


def _first_detail(stderr: str, stdout: str, fallback: str) -> str:
    for text in (stderr, stdout):
        for line in text.splitlines():
            cleaned = line.strip()
            if cleaned:
                return cleaned
    return fallback


def fetch_snapshot(
    config: HomeConfig,
    *,
    all_decisions: bool = False,
    all_landed: bool = False,
    all_queued: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> dict[str, object]:
    """Run fm-bearings-snapshot.sh --json --fields gate-text and parse JSON."""
    args = ["--json", "--fields", "gate-text"]
    if all_decisions:
        args.append("--all-decisions")
    if all_landed:
        args.append("--all-landed")
    if all_queued:
        args.append("--all-queued")

    rc, stdout, stderr = _run_script(
        config,
        "fm-bearings-snapshot.sh",
        args,
        timeout=timeout,
        tracker=tracker,
    )
    if rc != 0:
        reason = _first_detail(stderr, stdout, f"exited with status {rc}")
        raise failure(
            f"Snapshot refresh failed: {reason}",
            ["bearings-axi doctor", "bearings-axi board"],
        )

    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise failure(
            f"Snapshot returned malformed JSON: {exc.msg}",
            ["bearings-axi doctor"],
        ) from exc

    if not isinstance(data, dict):
        raise failure(
            "Snapshot returned unexpected non-object JSON payload.",
            ["bearings-axi doctor"],
        )
    return data


def _as_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"yes", "true", "1"}
    return bool(value)


def _as_opt_str(value: object, *, strip_none: bool = False) -> str:
    cleaned = _as_str(value).strip()
    if not cleaned or cleaned == "-":
        return ""
    if strip_none and cleaned.lower() == "none":
        return ""
    return cleaned


def _as_str_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        items: list[str] = []
        for v in value:
            if v is None:
                continue
            s = str(v).strip()
            if s and s not in {"-", "[]"} and s.lower() != "none":
                items.append(s)
        return tuple(items)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned in {"-", "[]"} or cleaned.lower() == "none":
            return ()
        if cleaned.startswith("[") and cleaned.endswith("]"):
            cleaned = cleaned[1:-1].strip()
            if not cleaned:
                return ()
        return tuple(
            part.strip()
            for part in cleaned.split(",")
            if part.strip() and part.strip() not in {"-", "[]"} and part.strip().lower() != "none"
        )
    return ()


def _decode_task_scalar(raw: str) -> object:
    value = raw.strip()
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            decoded = value[1:-1]
        return decoded if isinstance(decoded, str) else value
    if value == "[]":
        return []
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_decode_task_scalar(part) for part in inner.split(",")]
    return value


def _unwrap_task_dict(decoded: dict[str, object]) -> dict[str, object]:
    nested = decoded.get("task")
    if isinstance(nested, dict):
        return nested
    return decoded


def _parse_task_show_output(stdout: str) -> dict[str, object]:
    stripped = stdout.strip()
    if not stripped:
        return {}
    try:
        decoded = toon_format.decode(stripped)
        if isinstance(decoded, dict):
            return _unwrap_task_dict(decoded)
    except Exception:
        pass
    try:
        decoded_json = json.loads(stripped)
        if isinstance(decoded_json, dict):
            return _unwrap_task_dict(decoded_json)
    except Exception:
        pass
    # Simple fallback key: value parser (handles both top-level and `task:`-indented blocks)
    result: dict[str, object] = {}
    body_lines: list[str] = []
    in_body = False
    body_indent = 0
    in_task = False
    list_key: str | None = None
    list_indent = 0
    list_items: list[str] = []

    def _flush_list() -> None:
        nonlocal list_key, list_items
        if list_key is not None:
            result[list_key] = list_items
            list_key = None
            list_items = []

    for raw_line in stdout.splitlines():
        if raw_line.startswith("help") and ":" in raw_line:
            break
        stripped_line = raw_line.strip()
        if not stripped_line:
            if in_body:
                body_lines.append("")
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if in_body:
            if indent > body_indent:
                body_lines.append(raw_line[body_indent + 2 :])
                continue
            in_body = False
            body_indent = 0
        if list_key is not None and indent > list_indent:
            item = stripped_line[2:].strip() if stripped_line.startswith("- ") else stripped_line
            decoded_item = _decode_task_scalar(item)
            if isinstance(decoded_item, str) and decoded_item:
                list_items.append(decoded_item)
            continue
        _flush_list()
        if not in_task and indent == 0 and stripped_line == "task:":
            in_task = True
            continue
        effective = raw_line[2:] if (in_task and raw_line.startswith("  ")) else raw_line
        if effective.startswith("body:"):
            val = effective[len("body:") :].strip()
            if val and val != "|":
                decoded_body = _decode_task_scalar(val)
                result["body"] = decoded_body if isinstance(decoded_body, str) else val
            else:
                in_body = True
                body_indent = indent
            continue
        if ":" not in effective:
            continue
        k, v = effective.split(":", 1)
        key_clean = k.strip()
        val_clean = v.strip()
        list_match = _LIST_KEY_RE.match(key_clean)
        if list_match:
            header_key = list_match.group(1)
            if val_clean:
                result[header_key] = _decode_task_scalar(val_clean)
            else:
                list_key = header_key
                list_indent = indent
                list_items = []
            continue
        result[key_clean] = _decode_task_scalar(val_clean)
    _flush_list()
    if body_lines:
        result["body"] = "\n".join(body_lines)
    return result


def _parse_task_list_output(stdout: str) -> dict[str, TaskMeta]:
    stripped = stdout.strip()
    if not stripped:
        return {}
    decoded: object = None
    try:
        decoded = toon_format.decode(stripped)
    except Exception:
        try:
            decoded = json.loads(stripped)
        except Exception:
            return {}

    rows: object = None
    if isinstance(decoded, dict):
        rows = decoded.get("tasks")
    elif isinstance(decoded, list):
        rows = decoded
    if not isinstance(rows, list):
        return {}

    result: dict[str, TaskMeta] = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        tid = _as_opt_str(item.get("id"))
        if not tid:
            continue
        result[tid] = TaskMeta(
            id=tid,
            repo=_as_opt_str(item.get("repo")),
            kind=_as_opt_str(item.get("kind")),
            state=_as_opt_str(item.get("state")),
            created=_as_opt_str(item.get("created")),
            closed=_as_opt_str(item.get("closed")),
        )
    return result


def fetch_task_metadata(
    config: HomeConfig,
    *,
    timeout: float = DETAIL_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> dict[str, TaskMeta]:
    """Fetch batched per-task repo and activity dates via fm-tasks-axi.sh list."""
    try:
        rc, stdout, _ = _run_script(
            config,
            "fm-tasks-axi.sh",
            ["list", "--fields", "created,closed", "--limit", "1000"],
            timeout=timeout,
            tracker=tracker,
        )
    except Exception:
        return {}
    if rc != 0:
        return {}
    return _parse_task_list_output(stdout)


def fetch_task_detail(
    config: HomeConfig,
    task_id: str,
    *,
    timeout: float = DETAIL_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> TaskDetail:
    """Fetch full task details via fm-tasks-axi.sh show <id> --full."""
    if not _TASK_ID_RE.match(task_id):
        raise usage_error(
            f"Invalid task id: {task_id!r}",
            ["bearings-axi show <task-id> --full"],
        )
    rc, stdout, stderr = _run_script(
        config,
        "fm-tasks-axi.sh",
        ["show", task_id, "--full"],
        timeout=timeout,
        tracker=tracker,
    )
    if rc != 0:
        reason = _first_detail(stderr, stdout, f"exited with status {rc}")
        raise failure(
            f"Could not load task {task_id}: {reason}",
            ["bearings-axi board", f"bearings-axi show {task_id}"],
        )

    raw = _parse_task_show_output(stdout)
    return TaskDetail(
        id=_as_str(raw.get("id")) or task_id,
        title=_as_str(raw.get("title")),
        state=_as_opt_str(raw.get("state")),
        blocked=_as_bool(raw.get("blocked", False)),
        blocked_by=_as_opt_str(raw.get("blocked_by"), strip_none=True),
        held=_as_bool(raw.get("held", False)),
        hold_reason=_as_opt_str(raw.get("hold_reason")),
        hold_kind=_as_opt_str(raw.get("hold_kind")),
        hold_until=_as_opt_str(raw.get("hold_until")),
        kind=_as_opt_str(raw.get("kind")),
        repo=_as_opt_str(raw.get("repo")),
        priority=_as_opt_str(raw.get("priority")),
        created=_as_opt_str(raw.get("created")),
        closed=_as_opt_str(raw.get("closed")),
        deps=_as_str_tuple(raw.get("deps")),
        links=_as_str_tuple(raw.get("links")),
        body=_as_str(raw.get("body")),
        raw_data=raw,
    )


def check_hold_open(
    config: HomeConfig,
    task_id: str,
    *,
    timeout: float = DETAIL_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> bool:
    """Return True if fm-captain-hold.sh reports task_id as an open captain hold."""
    if not _TASK_ID_RE.match(task_id):
        return False
    rc, _, _ = _run_script(
        config,
        "fm-captain-hold.sh",
        ["open", task_id, "--distinguish-absent"],
        timeout=timeout,
        tracker=tracker,
    )
    return rc == 0


def check_binding(
    config: HomeConfig,
    source_id: str = RECONCILE_SOURCE_ID,
    *,
    timeout: float = DETAIL_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> bool:
    """Return True if fm-captain-hold.sh binding <source_id> is bound."""
    rc, stdout, _ = _run_script(
        config,
        "fm-captain-hold.sh",
        ["binding", source_id],
        timeout=timeout,
        tracker=tracker,
    )
    return rc == 0 and bool(stdout.strip())


def validate_answer_text(answer: str, label: str = "") -> None:
    """Validate captain decision text before calling fm-captain-hold.sh."""
    stripped = answer.strip()
    if not stripped:
        raise usage_error(
            "Decision answer cannot be empty.",
            ['bearings-axi decide <task-id> --answer "<decision text>"'],
        )
    if stripped.lower() == RESERVED_RECONCILE_WORD:
        raise usage_error(
            "The literal word 'reconcile' is reserved and cannot be submitted as an answer.",
            ["Use Request Reconcile in the TUI or fm-captain-hold.sh reconcile-requests."],
        )
    combined = f"{answer}\n{label}" if label else answer
    if len(combined.encode("utf-8")) > MAX_DECISION_BYTES:
        raise usage_error(
            f"Decision text exceeds the {MAX_DECISION_BYTES}-byte limit.",
            ["Shorten the decision text to 8192 bytes or fewer."],
        )


def validate_defer_date(until: str) -> str:
    """Validate YYYY-MM-DD deferral date strictly."""
    cleaned = until.strip()
    if not _DATE_RE.match(cleaned):
        raise usage_error(
            f"Invalid --until date {until!r}: expected YYYY-MM-DD.",
            ["bearings-axi defer <task-id> --until 2026-12-31"],
        )
    try:
        _dt.date.fromisoformat(cleaned)
    except ValueError as exc:
        raise usage_error(
            f"Invalid calendar date {until!r}: {exc}",
            ["bearings-axi defer <task-id> --until 2026-12-31"],
        ) from exc
    return cleaned


def should_release_on_answer(
    config: HomeConfig,
    task_id: str,
    detail: TaskDetail | None = None,
) -> bool | None:
    """Return True to release, False to close, or None when live state is unknown.

    A task with an active worker (`state/<id>.meta`) or backlog state `in_flight`
    is a live work item and must be released rather than closed. Decision-only
    tasks without live work close on answer. Missing live detail with no worker
    record, or an unreadable worker record, leaves the live state unknown.
    """
    detail_state = detail.state.strip().lower() if detail is not None else ""
    if detail_state == "in_flight":
        return True
    if _TASK_ID_RE.match(task_id):
        meta_path = config.fm_home / "state" / f"{task_id}.meta"
        try:
            if meta_path.is_file():
                return True
        except (OSError, ValueError):
            return None
    return False if detail_state else None


def _is_verified_skipped_noop(line: str, task_id: str, rc: int) -> bool:
    """Accept `skipped:` as exit-0 no-op only when verified against Firstmate's contract.

    `fm-captain-hold.sh answers` prints `skipped: <id> (<reason>)` and exits 1 for both
    already-settled tasks (`already closed`, `already answered`, `already released`,
    `not held for the captain`) and real failures (absent id, missing option words,
    failed write). Only verified idempotent no-op states (or an explicit exit-0 `skipped:`
    line) are treated as success.
    """
    if not line.startswith("skipped:"):
        return False
    if rc == 0:
        return True
    prefix = f"skipped: {task_id} ("
    if not (line.startswith(prefix) and line.endswith(")")):
        return False
    reason = line[len(prefix) : -1].strip().lower()
    return reason in _VERIFIED_SKIPPED_NOOP_REASONS


def submit_answer(
    config: HomeConfig,
    task_id: str,
    *,
    answer: str,
    label: str = "",
    release: bool = False,
    timeout: float = DECISION_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> DecisionResult:
    """Record a captain answer (and optional release) through fm-captain-hold.sh."""
    if not _TASK_ID_RE.match(task_id):
        raise usage_error(
            f"Invalid task id: {task_id!r}",
            ['bearings-axi decide <task-id> --answer "<decision>"'],
        )
    validate_answer_text(answer, label)

    is_multiline = any(ch in text for text in (answer, label) for ch in ("\n", "\r", "\t"))
    action = "release" if release else "answer"

    if not is_multiline:
        mode = "release" if release else "done"
        stdin_payload = f"{task_id}\t{answer.strip()}\t{label.strip()}\t{mode}\n"
        rc, stdout, stderr = _run_script(
            config,
            "fm-captain-hold.sh",
            ["answers", "--any-origin", "--source", PROVENANCE_SOURCE],
            stdin_text=stdin_payload,
            timeout=timeout,
            tracker=tracker,
        )
    else:
        body_text = answer if not label.strip() else f"{answer.rstrip()}\n\n{label.strip()}"
        if not body_text.endswith("\n"):
            body_text += "\n"
        fd, tmp_name = tempfile.mkstemp(prefix="bearings-decision-", suffix=".txt")
        tmp_path = Path(tmp_name)
        try:
            os.chmod(tmp_path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(body_text)
            args = ["answer", task_id, "--decision-file", str(tmp_path)]
            if release:
                args.append("--release")
            rc, stdout, stderr = _run_script(
                config,
                "fm-captain-hold.sh",
                args,
                timeout=timeout,
                tracker=tracker,
            )
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    combined_lines = [
        line.strip() for line in (stdout + "\n" + stderr).splitlines() if line.strip()
    ]
    refused = next((line for line in combined_lines if line.startswith("refused:")), None)
    skipped = next((line for line in combined_lines if line.startswith("skipped:")), None)
    verified_skipped = skipped is not None and _is_verified_skipped_noop(skipped, task_id, rc)
    if refused is not None or (rc != 0 and not verified_skipped):
        detail = refused or skipped or _first_detail(stderr, stdout, f"exited with status {rc}")
        raise failure(
            f"Decision rejected by Firstmate: {detail}",
            [f"bearings-axi show {task_id} --full", "bearings-axi doctor"],
        )

    if verified_skipped and skipped is not None:
        return DecisionResult(
            action=action,
            task_id=task_id,
            status="skipped",
            message=skipped,
            stdout=stdout,
            stderr=stderr,
        )

    status = "released" if release else "closed"
    for line in combined_lines:
        if line.startswith("released:"):
            status = "released"
            break
        if line.startswith("closed:"):
            status = "closed"
            break

    msg = _first_detail(stdout, stderr, f"{status}: {task_id}")
    return DecisionResult(
        action=action,
        task_id=task_id,
        status=status,
        message=msg,
        stdout=stdout,
        stderr=stderr,
    )


def submit_defer(
    config: HomeConfig,
    task_id: str,
    *,
    until: str,
    reason: str,
    timeout: float = DECISION_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> DecisionResult:
    """Defer a captain-held task with --until YYYY-MM-DD through fm-captain-hold.sh."""
    if not _TASK_ID_RE.match(task_id):
        raise usage_error(
            f"Invalid task id: {task_id!r}",
            ["bearings-axi defer <task-id> --until 2026-12-31"],
        )
    valid_until = validate_defer_date(until)
    clean_reason = reason.strip()
    if not clean_reason:
        raise usage_error(
            "Deferral reason cannot be empty.",
            ['bearings-axi defer <task-id> --until 2026-12-31 --reason "Revisit later"'],
        )
    rc, stdout, stderr = _run_script(
        config,
        "fm-captain-hold.sh",
        ["hold", task_id, "--reason", clean_reason, "--until", valid_until],
        timeout=timeout,
        tracker=tracker,
    )
    if rc != 0:
        detail = _first_detail(stderr, stdout, f"exited with status {rc}")
        raise failure(
            f"Deferral rejected by Firstmate: {detail}",
            [f"bearings-axi show {task_id} --full"],
        )
    msg = _first_detail(stdout, stderr, f"deferred {task_id} until {valid_until}")
    return DecisionResult(
        action="defer",
        task_id=task_id,
        status="deferred",
        message=msg,
        stdout=stdout,
        stderr=stderr,
    )


def submit_reconcile(
    config: HomeConfig,
    task_id: str,
    *,
    note: str = "",
    timeout: float = DECISION_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
) -> DecisionResult:
    """Submit a reconcile request via fm-captain-hold.sh reconcile-requests."""
    if not _TASK_ID_RE.match(task_id):
        raise usage_error(
            f"Invalid task id: {task_id!r}",
            ["bearings-axi board"],
        )
    if not check_binding(config, RECONCILE_SOURCE_ID, timeout=timeout, tracker=tracker):
        raise failure(
            f"Reconcile source '{RECONCILE_SOURCE_ID}' is not bound in this Firstmate home.",
            [f"fm-captain-hold.sh bind {RECONCILE_SOURCE_ID} --any-origin"],
        )
    clean_note = " ".join(note.split())
    stdin_payload = f"{task_id}\t{clean_note}\n" if clean_note else f"{task_id}\n"
    rc, stdout, stderr = _run_script(
        config,
        "fm-captain-hold.sh",
        [
            "reconcile-requests",
            "--source-id",
            RECONCILE_SOURCE_ID,
            "--source",
            PROVENANCE_SOURCE,
        ],
        stdin_text=stdin_payload,
        timeout=timeout,
        tracker=tracker,
    )
    combined_lines = [
        line.strip() for line in (stdout + "\n" + stderr).splitlines() if line.strip()
    ]
    refused = next((line for line in combined_lines if line.startswith("refused:")), None)
    if rc != 0 or refused is not None:
        detail = refused or _first_detail(stderr, stdout, f"exited with status {rc}")
        raise failure(
            f"Reconcile request rejected: {detail}",
            ["bearings-axi doctor"],
        )
    msg = _first_detail(
        stdout,
        stderr,
        f"reconcile requested for {task_id} (Firstmate picks it up on its next check)",
    )
    return DecisionResult(
        action="reconcile",
        task_id=task_id,
        status="reconcile",
        message=msg,
        stdout=stdout,
        stderr=stderr,
    )


def read_scout_report(
    config: HomeConfig,
    report_path: str,
    *,
    max_bytes: int = MAX_REPORT_BYTES,
) -> tuple[str, bool]:
    """Read a scout report read-only with a strict byte cap and path boundary."""
    candidate = Path(report_path)
    if not candidate.is_absolute():
        candidate = config.fm_home / candidate
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise failure(
            f"Could not resolve scout report path {report_path!r}: {exc}",
            ["bearings-axi board"],
        ) from exc
    try:
        allowed_root = config.data_dir.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise failure(
            f"Could not resolve Firstmate data directory: {exc}",
            ["bearings-axi doctor"],
        ) from exc
    try:
        resolved.relative_to(allowed_root)
    except ValueError as exc:
        raise failure(
            f"Refusing to read report outside Firstmate data directory: {report_path}",
            ["bearings-axi board"],
        ) from exc

    try:
        is_file = resolved.is_file()
    except (OSError, RuntimeError, ValueError):
        is_file = False
    if not is_file:
        raise failure(
            f"Scout report file not found: {resolved}",
            ["bearings-axi board"],
        )
    try:
        with resolved.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except (OSError, RuntimeError, ValueError) as exc:
        raise failure(
            f"Could not read scout report file {resolved}: {exc}",
            ["bearings-axi board"],
        ) from exc
    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
    return raw.decode("utf-8", errors="replace"), truncated
