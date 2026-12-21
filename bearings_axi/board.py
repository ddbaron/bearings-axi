"""Kanban board projection from fm-bearings.v1 snapshots and projects.md."""

from __future__ import annotations

import datetime as _dt
import shlex
from collections.abc import Mapping, Sequence

from .contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_CHARTED_NEXT,
    COLUMN_LANDED,
    COLUMN_UNDERWAY,
    PROG,
    TASK_ID_RE,
    VALID_COLUMNS,
    WARNING_GATE_IDS,
    BoardView,
    Card,
    ProjectBoardSummary,
    ProjectEntry,
    SecondmateStatus,
    TaskMeta,
)
from .projects import normalize_repo_to_project
from .specs import BOARD_DEFAULT_FIELDS_BY_COLUMN


def _str(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _list_of_dicts(raw: object) -> list[dict[str, object]]:
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _safe_int(value: object) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0


_ACTIVITY_TIMESTAMP_KEYS = (
    "updated_at",
    "updated",
    "last_event_at",
    "last_activity",
    "closed_at",
    "closed",
    "filed",
    "created_at",
    "created",
    "timestamp",
    "at",
)


def _parse_activity_epoch(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    raw = str(value).strip()
    if not raw or raw in {"-", "none", "null"}:
        return None
    if raw.isdigit():
        num = float(raw)
        return num if num > 0 else None
    try:
        if "T" in raw or " " in raw:
            iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
            dt = _dt.datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_dt.UTC)
            return dt.timestamp()
        dt = _dt.datetime.fromisoformat(raw + "T00:00:00+00:00")
        return dt.timestamp()
    except ValueError:
        return None


def _extract_activity_timestamp(row: Mapping[str, object]) -> str | None:
    best_epoch: float | None = None
    best_raw: str | None = None
    for key in _ACTIVITY_TIMESTAMP_KEYS:
        val = row.get(key)
        epoch = _parse_activity_epoch(val)
        if epoch is not None and (best_epoch is None or epoch > best_epoch):
            best_epoch = epoch
            best_raw = str(val).strip()
    return best_raw


def _freshest_activity(*candidates: object) -> str | None:
    best_epoch: float | None = None
    best_raw: str | None = None
    for val in candidates:
        epoch = _parse_activity_epoch(val)
        if epoch is not None and (best_epoch is None or epoch > best_epoch):
            best_epoch = epoch
            best_raw = str(val).strip()
    return best_raw


def _resolve_card_meta(
    row: Mapping[str, object],
    tid: str,
    owner: str,
    repo_by_id: Mapping[str, str | None],
    task_meta: Mapping[str, TaskMeta],
) -> tuple[str | None, str | None, TaskMeta | None]:
    meta = task_meta.get(tid) if owner == "(main)" else None
    raw_repo = _str(row.get("repo")).strip()
    if raw_repo == "-":
        raw_repo = ""
    repo = raw_repo or repo_by_id.get(tid) or (meta.repo if meta and meta.repo else None)
    activity_at = _freshest_activity(
        _extract_activity_timestamp(row),
        meta.closed if meta else None,
        meta.created if meta else None,
    )
    return repo, activity_at, meta


def _is_warning_gate(row: Mapping[str, object]) -> bool:
    gate_id = _str(row.get("id"))
    if gate_id in WARNING_GATE_IDS:
        return True
    reason = _str(row.get("reason_full") or row.get("reason")).lower()
    if gate_id.startswith("(") and gate_id.endswith(")"):
        return True
    return "unavailable" in reason or "main inventory" in reason


def build_board(
    snapshot: Mapping[str, object],
    projects: Sequence[ProjectEntry] = (),
    task_meta: Mapping[str, TaskMeta] | None = None,
) -> BoardView:
    """Transform an fm-bearings.v1 JSON dict into the 4-column Kanban BoardView."""
    meta_by_id: Mapping[str, TaskMeta] = task_meta if task_meta is not None else {}
    home = _str(snapshot.get("home")) or "(unknown)"
    generated = _str(snapshot.get("generated"))

    # Map recorded PRs and scout reports by task id
    recorded_prs: dict[str, str] = {}
    for row in _list_of_dicts(snapshot.get("recorded_prs")):
        tid = _str(row.get("id"))
        url = _str(row.get("url"))
        if tid and url:
            recorded_prs[tid] = url

    reports: dict[str, str] = {}
    for row in _list_of_dicts(snapshot.get("reports")):
        tid = _str(row.get("id"))
        path = _str(row.get("path"))
        if tid and path:
            reports[tid] = path

    # Contributions metadata
    contrib_raw = snapshot.get("contributions")
    contrib = contrib_raw if isinstance(contrib_raw, Mapping) else {}
    proven_clear = bool(contrib.get("proven_clear", False))
    contrib_checked = _safe_int(contrib.get("checked", 0))
    contrib_known = _safe_int(contrib.get("known", 0))

    # First pass: collect underway ids & repos so we can cross-badge held underway tasks
    in_flight_rows = _list_of_dicts(snapshot.get("in_flight"))
    underway_ids: set[str] = set()
    repo_by_id: dict[str, str | None] = {}
    for row in in_flight_rows:
        tid = _str(row.get("id"))
        if tid:
            underway_ids.add(tid)
            repo_raw = _str(row.get("repo")).strip()
            repo_by_id[tid] = None if (not repo_raw or repo_raw == "-") else repo_raw

    # 1. Captain's Call: decisions_open[] + deduplicated contributions.captain[]
    decisions_rows = _list_of_dicts(snapshot.get("decisions_open"))
    captains_cards: list[Card] = []
    seen_captain_ids: set[str] = set()

    for row in decisions_rows:
        tid = _str(row.get("id"))
        if not tid or tid in seen_captain_ids:
            continue
        seen_captain_ids.add(tid)
        owner = _str(row.get("owner")) or "(main)"
        summary = _str(row.get("summary")) or tid
        question = _str(row.get("question")) or summary
        repo, activity_at, _ = _resolve_card_meta(row, tid, owner, repo_by_id, meta_by_id)
        project = normalize_repo_to_project(repo, projects)
        captains_cards.append(
            Card(
                id=tid,
                column=COLUMN_CAPTAINS_CALL,
                title=summary,
                summary=summary,
                owner=owner,
                kind=_str(row.get("verb")) or "captain-hold",
                repo=repo,
                project=project,
                question=question,
                activity_at=activity_at,
                pr_url=_str(row.get("pr_url")) or recorded_prs.get(tid),
                report_path=reports.get(tid),
                also_underway=(tid in underway_ids),
                has_captain_hold=True,
                hold_bucket=_str(row.get("hold_bucket")) or None,
                key=_str(row.get("key")) or tid,
            )
        )

    for row in _list_of_dicts(contrib.get("captain")):
        tid = _str(row.get("id") or row.get("task_id") or row.get("key"))
        if not tid or tid in seen_captain_ids:
            continue
        seen_captain_ids.add(tid)
        owner = _str(row.get("owner")) or "(main)"
        summary = _str(row.get("summary") or row.get("title") or row.get("reason")) or tid
        repo, activity_at, _ = _resolve_card_meta(row, tid, owner, repo_by_id, meta_by_id)
        project = normalize_repo_to_project(repo, projects)
        captains_cards.append(
            Card(
                id=tid,
                column=COLUMN_CAPTAINS_CALL,
                title=summary,
                summary=summary,
                owner=owner,
                kind="contribution",
                repo=repo,
                project=project,
                question=_str(row.get("question")) or summary,
                activity_at=activity_at,
                pr_url=recorded_prs.get(tid),
                report_path=reports.get(tid),
                also_underway=(tid in underway_ids),
                has_captain_hold=True,
                key=tid,
            )
        )

    # 2. Underway: in_flight[] (working first, then done awaiting landing/teardown, then id)
    underway_cards: list[Card] = []
    for row in in_flight_rows:
        tid = _str(row.get("id"))
        if not tid:
            continue
        owner = tid.split("/", 1)[0] if "/" in tid else "(main)"
        state = _str(row.get("state")) or "working"
        repo, activity_at, _ = _resolve_card_meta(row, tid, owner, repo_by_id, meta_by_id)
        project = normalize_repo_to_project(repo, projects)
        name = _str(row.get("name")) or tid
        doing = _str(row.get("doing")) or state
        underway_cards.append(
            Card(
                id=tid,
                column=COLUMN_UNDERWAY,
                title=name,
                summary=doing,
                owner=owner,
                kind=_str(row.get("kind")) or "ship",
                state=state,
                repo=repo,
                project=project,
                doing=doing,
                activity_at=activity_at,
                pr_url=recorded_prs.get(tid),
                report_path=reports.get(tid),
                has_captain_hold=(tid in seen_captain_ids),
            )
        )

    def _underway_sort_key(card: Card) -> tuple[int, str]:
        if card.state == "done":
            return (1, card.id)
        if card.state == "working":
            return (0, card.id)
        return (0, card.id)

    underway_cards.sort(key=_underway_sort_key)

    # 3. Charted Next: gates[] + secondmate_reconcile[] warnings pinned at top
    warning_cards: list[Card] = []
    queued_cards: list[Card] = []

    for row in _list_of_dicts(snapshot.get("gates")):
        tid = _str(row.get("id"))
        if not tid:
            continue
        owner = _str(row.get("owner")) or "(main)"
        title_full = _str(row.get("title_full") or row.get("title")) or tid
        reason_full = _str(row.get("reason_full") or row.get("reason"))
        blocked_by = _str(row.get("blocked_by"))
        filed_raw = row.get("filed")
        filed = _str(filed_raw) if filed_raw else None
        is_warn = _is_warning_gate(row)
        if is_warn:
            repo = _str(row.get("repo")).strip() or None
            activity_at = _extract_activity_timestamp(row)
        else:
            repo, activity_at, _ = _resolve_card_meta(row, tid, owner, repo_by_id, meta_by_id)
        project = normalize_repo_to_project(repo, projects)
        card = Card(
            id=tid,
            column=COLUMN_CHARTED_NEXT,
            title=title_full,
            summary=reason_full or title_full,
            owner=owner,
            kind="warning" if is_warn else "queued",
            repo=repo,
            project=project,
            reason=reason_full,
            blocked_by="" if blocked_by == "-" else blocked_by,
            filed=filed,
            activity_at=activity_at,
            pr_url=_str(row.get("pr_url")) or recorded_prs.get(tid),
            report_path=reports.get(tid),
            is_warning=is_warn,
        )
        if is_warn:
            warning_cards.append(card)
        else:
            queued_cards.append(card)

    reconcile_rows = _list_of_dicts(snapshot.get("secondmate_reconcile"))
    for row in reconcile_rows:
        mate_id = _str(row.get("id"))
        if not mate_id:
            continue
        kind = _str(row.get("kind")) or "inventory"
        ids = row.get("ids")
        id_list = ", ".join(str(x) for x in ids) if isinstance(ids, list) else ""
        detail = f"secondmate {mate_id} reconcile ({kind})" + (f": {id_list}" if id_list else "")
        warning_cards.append(
            Card(
                id=f"(reconcile:{mate_id})",
                column=COLUMN_CHARTED_NEXT,
                title=detail,
                summary=detail,
                owner=mate_id,
                kind="warning",
                reason="secondmate inventory mismatch",
                is_warning=True,
            )
        )

    charted_cards = warning_cards + queued_cards

    # 4. Recently Landed: landed[]
    landed_cards: list[Card] = []
    for row in _list_of_dicts(snapshot.get("landed")):
        tid = _str(row.get("id"))
        if not tid:
            continue
        owner = _str(row.get("owner")) or "(main)"
        what = _str(row.get("what")) or tid
        artifact = _str(row.get("artifact")) or "-"
        pr_url = (
            artifact
            if artifact.startswith("https://")
            else (_str(row.get("pr_url")) or recorded_prs.get(tid))
        )
        repo, activity_at, _ = _resolve_card_meta(row, tid, owner, repo_by_id, meta_by_id)
        project = normalize_repo_to_project(repo, projects)
        landed_cards.append(
            Card(
                id=tid,
                column=COLUMN_LANDED,
                title=what,
                summary=what,
                owner=owner,
                kind="landed",
                state="done",
                repo=repo,
                project=project,
                activity_at=activity_at,
                artifact=artifact,
                pr_url=pr_url,
                report_path=reports.get(tid),
            )
        )

    # Secondmates health & omitted disclosures
    secondmates: list[SecondmateStatus] = []
    for row in _list_of_dicts(snapshot.get("secondmates")):
        mid = _str(row.get("id"))
        if not mid:
            continue
        secondmates.append(
            SecondmateStatus(
                id=mid,
                state=_str(row.get("state") or row.get("bearings_state")) or "unknown",
                source=_str(row.get("source") or row.get("summary_source")) or "live",
                freshness=_str(row.get("freshness") or row.get("health")) or "live",
            )
        )

    omitted: list[dict[str, str]] = []
    for row in _list_of_dicts(snapshot.get("omitted")):
        surface = _str(row.get("surface"))
        reveal = _str(row.get("reveal"))
        if surface:
            omitted.append({"surface": surface, "reveal": reveal})

    columns: dict[str, tuple[Card, ...]] = {
        COLUMN_CAPTAINS_CALL: tuple(captains_cards),
        COLUMN_UNDERWAY: tuple(underway_cards),
        COLUMN_CHARTED_NEXT: tuple(charted_cards),
        COLUMN_LANDED: tuple(landed_cards),
    }
    counts = {
        COLUMN_CAPTAINS_CALL: len(captains_cards),
        COLUMN_UNDERWAY: len(underway_cards),
        COLUMN_CHARTED_NEXT: len(queued_cards),  # warnings excluded from queued count
        COLUMN_LANDED: len(landed_cards),
        "warnings": len(warning_cards),
    }

    return BoardView(
        home=home,
        generated=generated,
        columns=columns,
        counts=counts,
        proven_clear=proven_clear,
        contributions_checked=contrib_checked,
        contributions_known=contrib_known,
        secondmates=tuple(secondmates),
        secondmate_reconcile=tuple(reconcile_rows),
        omitted=tuple(omitted),
        warnings=tuple(warning_cards),
        projects=tuple(projects),
        recorded_prs=recorded_prs,
        reports=reports,
    )


def filter_board(
    board: BoardView,
    *,
    project: str | None = None,
    owner: str | None = None,
    query: str | None = None,
    column: str | None = None,
) -> BoardView:
    """Return a filtered BoardView by project, owner, search query, or column."""
    proj_lower = project.strip().lower() if project else None
    owner_clean = owner.strip() if owner else None
    query_lower = query.strip().lower() if query else None
    has_filter = bool(proj_lower or owner_clean or query_lower or column)

    def _matches(card: Card) -> bool:
        if proj_lower:
            if proj_lower != (card.project or "").lower():
                return False
        if owner_clean and card.owner != owner_clean:
            return False
        if query_lower:
            haystack = " ".join(
                filter(
                    None,
                    (card.id, card.title, card.summary, card.project, card.repo, card.owner),
                )
            ).lower()
            if query_lower not in haystack:
                return False
        return True

    new_cols: dict[str, tuple[Card, ...]] = {}
    for col in VALID_COLUMNS:
        if column and col != column:
            new_cols[col] = ()
        else:
            new_cols[col] = tuple(c for c in board.columns[col] if _matches(c))

    warnings = tuple(c for c in new_cols[COLUMN_CHARTED_NEXT] if c.is_warning)
    queued_count = sum(1 for c in new_cols[COLUMN_CHARTED_NEXT] if not c.is_warning)
    counts = {
        COLUMN_CAPTAINS_CALL: len(new_cols[COLUMN_CAPTAINS_CALL]),
        COLUMN_UNDERWAY: len(new_cols[COLUMN_UNDERWAY]),
        COLUMN_CHARTED_NEXT: queued_count,
        COLUMN_LANDED: len(new_cols[COLUMN_LANDED]),
        "warnings": len(warnings),
    }

    return BoardView(
        home=board.home,
        generated=board.generated,
        columns=new_cols,
        counts=counts,
        proven_clear=board.proven_clear,
        contributions_checked=board.contributions_checked,
        contributions_known=board.contributions_known,
        secondmates=board.secondmates,
        secondmate_reconcile=board.secondmate_reconcile,
        omitted=board.omitted,
        warnings=warnings,
        projects=board.projects,
        recorded_prs=board.recorded_prs,
        reports=board.reports,
        is_filtered=board.is_filtered or has_filter,
    )


def empty_state_message(board: BoardView, column: str) -> str:
    """Canonical definitive empty-state string for each Kanban column."""
    if board.is_filtered:
        return "No cards match the current filters"
    if column == COLUMN_CAPTAINS_CALL:
        if board.proven_clear:
            return "Nothing needs your action right now"
        return (
            f"No decisions recorded "
            f"(coverage: {board.contributions_checked}/{board.contributions_known} checked)"
        )
    if column == COLUMN_UNDERWAY:
        return "Nothing is underway"
    if column == COLUMN_CHARTED_NEXT:
        return "Nothing is queued"
    if column == COLUMN_LANDED:
        return "No recent completions in baseline"
    return "Empty"


def is_local_actionable_card(card: Card) -> bool:
    """Return True if the card is a local (main) task addressable by CLI show/decide."""
    return card.owner == "(main)" and not card.is_warning and bool(TASK_ID_RE.match(card.id))


def _card_field_value(card: Card, field: str) -> object:
    if field == "id":
        return card.id
    if field == "column":
        return card.column
    if field == "owner":
        return card.owner
    if field in ("title", "name", "what"):
        return card.title
    if field == "summary":
        return card.summary
    if field == "state":
        return card.state or "-"
    if field == "kind":
        return card.kind or "-"
    if field == "repo":
        return card.project or card.repo or "-"
    if field == "project":
        return card.project or "-"
    if field == "filed":
        return card.filed or "-"
    if field == "activity_at":
        return card.activity_at or "-"
    if field == "artifact":
        return card.artifact or "-"
    if field == "pr_url":
        return card.pr_url or "-"
    if field == "reason":
        return card.reason or card.title or "-"
    if field == "blocked_by":
        return card.blocked_by or "-"
    if field == "doing":
        return card.doing or "-"
    if field == "question":
        return card.question or "-"
    return "-"


def _project_card(card: Card, fields: Sequence[str]) -> dict[str, object]:
    return {field: _card_field_value(card, field) for field in fields}


def _flag_suffix(
    pairs: Sequence[tuple[str, str | None]],
    switches: Sequence[tuple[str, bool]] = (),
) -> str:
    parts = [f"--{name} {shlex.quote(val)}" for name, val in pairs if val]
    parts.extend(f"--{name}" for name, enabled in switches if enabled)
    return (" " + " ".join(parts)) if parts else ""


def _contextual_board_help(
    board: BoardView,
    *,
    home_opt: str | None = None,
    fm_root_opt: str | None = None,
    project_opt: str | None = None,
    column_opt: str | None = None,
    owner_opt: str | None = None,
    all_decisions: bool = False,
    all_landed: bool = False,
    all_queued: bool = False,
) -> list[str]:
    scope = _flag_suffix((("home", home_opt), ("fm-root", fm_root_opt)))
    active_expansions = (
        ("all-decisions", all_decisions),
        ("all-landed", all_landed),
        ("all-queued", all_queued),
    )
    board_flags = _flag_suffix(
        (
            ("home", home_opt),
            ("fm-root", fm_root_opt),
            ("project", project_opt),
            ("column", column_opt),
            ("owner", owner_opt),
        ),
        active_expansions,
    )
    reset_flags = _flag_suffix(
        (("home", home_opt), ("fm-root", fm_root_opt)),
        active_expansions,
    )

    captains_cards = board.columns[COLUMN_CAPTAINS_CALL]
    underway_cards = board.columns[COLUMN_UNDERWAY]
    charted_cards = tuple(c for c in board.columns[COLUMN_CHARTED_NEXT] if not c.is_warning)
    landed_cards = board.columns[COLUMN_LANDED]
    total_visible = (
        len(captains_cards) + len(underway_cards) + len(charted_cards) + len(landed_cards)
    )

    actionable_calls = [c for c in captains_cards if is_local_actionable_card(c)]
    has_live_call = any(c.also_underway for c in actionable_calls)
    has_close_call = any(not c.also_underway for c in actionable_calls)
    actionable_other = any(
        is_local_actionable_card(c) for c in (*underway_cards, *charted_cards, *landed_cards)
    )

    suggestions: list[str] = []
    if actionable_calls:
        suggestions.append(f"{PROG} show <task-id> --full{scope}")
        if has_close_call:
            suggestions.append(f'{PROG} decide <task-id> --answer "<decision>"{scope}')
        if has_live_call:
            suggestions.append(f'{PROG} decide <task-id> --answer "<decision>" --release{scope}')
    elif actionable_other:
        suggestions.append(f"{PROG} show <task-id> --full{scope}")

    if total_visible == 0 and board.is_filtered:
        suggestions.append(f"{PROG} board{reset_flags}")
        suggestions.append(f"{PROG} projects{scope}")
    elif total_visible == 0:
        suggestions.append(f"{PROG} projects{scope}")
        suggestions.append(f"{PROG} recurring{scope}")
        suggestions.append(f"{PROG} doctor{scope}")

    omitted_reveals = {o.get("reveal", "") for o in board.omitted}
    if (
        "--all-decisions" in omitted_reveals
        and not all_decisions
        and column_opt in (None, COLUMN_CAPTAINS_CALL)
    ):
        suggestions.append(f"{PROG} board{board_flags} --all-decisions")
    if (
        "--all-queued" in omitted_reveals
        and not all_queued
        and column_opt in (None, COLUMN_CHARTED_NEXT)
    ):
        suggestions.append(f"{PROG} board{board_flags} --all-queued")
    if "--all-landed" in omitted_reveals and not all_landed and column_opt in (None, COLUMN_LANDED):
        suggestions.append(f"{PROG} board{board_flags} --all-landed")

    if board.is_filtered and len(suggestions) < 2:
        suggestions.append(f"{PROG} board{reset_flags}")
    if len(suggestions) < 2:
        suggestions.append(f"{PROG} projects{scope}")
    return list(dict.fromkeys(suggestions))


def board_to_document(
    board: BoardView,
    *,
    fields: Sequence[str] | None = None,
    bin_path: str | None = None,
    description: str | None = None,
    home_opt: str | None = None,
    fm_root_opt: str | None = None,
    project_opt: str | None = None,
    column_opt: str | None = None,
    owner_opt: str | None = None,
    all_decisions: bool = False,
    all_landed: bool = False,
    all_queued: bool = False,
) -> dict[str, object]:
    """Build the compact AXI TOON/JSON board document."""
    captains_fields = fields or BOARD_DEFAULT_FIELDS_BY_COLUMN[COLUMN_CAPTAINS_CALL]
    underway_fields = fields or BOARD_DEFAULT_FIELDS_BY_COLUMN[COLUMN_UNDERWAY]
    charted_fields = fields or BOARD_DEFAULT_FIELDS_BY_COLUMN[COLUMN_CHARTED_NEXT]
    landed_fields = fields or BOARD_DEFAULT_FIELDS_BY_COLUMN[COLUMN_LANDED]
    warning_fields = fields or BOARD_DEFAULT_FIELDS_BY_COLUMN["warnings"]

    captains_rows = [_project_card(c, captains_fields) for c in board.columns[COLUMN_CAPTAINS_CALL]]
    underway_rows = [_project_card(c, underway_fields) for c in board.columns[COLUMN_UNDERWAY]]
    charted_rows = [
        _project_card(c, charted_fields)
        for c in board.columns[COLUMN_CHARTED_NEXT]
        if not c.is_warning
    ]
    landed_rows = [_project_card(c, landed_fields) for c in board.columns[COLUMN_LANDED]]
    warning_rows = [_project_card(c, warning_fields) for c in board.warnings]

    doc: dict[str, object] = {}
    if bin_path is not None:
        doc["bin"] = bin_path
    if description is not None:
        doc["description"] = description
    doc.update(
        {
            "home": board.home,
            "generated": board.generated,
            "counts": dict(board.counts),
            "captains_call": captains_rows,
            "underway": underway_rows,
            "charted_next": charted_rows,
            "landed": landed_rows,
        }
    )
    if not captains_rows and not board.is_filtered:
        doc["captains_call_status"] = empty_state_message(board, COLUMN_CAPTAINS_CALL)
    if warning_rows:
        doc["warnings"] = warning_rows
    if board.secondmates:
        doc["secondmates"] = [
            {"id": m.id, "state": m.state, "freshness": m.freshness} for m in board.secondmates
        ]
    doc["omitted_count"] = len(board.omitted)
    if board.omitted:
        doc["omitted"] = [dict(o) for o in board.omitted]
    doc["help"] = _contextual_board_help(
        board,
        home_opt=home_opt,
        fm_root_opt=fm_root_opt,
        project_opt=project_opt,
        column_opt=column_opt,
        owner_opt=owner_opt,
        all_decisions=all_decisions,
        all_landed=all_landed,
        all_queued=all_queued,
    )
    return doc


def sorted_projects_for_board(
    projects: Sequence[ProjectEntry],
    board: BoardView | None,
) -> list[ProjectBoardSummary]:
    """Sort projects by most urgent Kanban tier, then latest card activity, then name.

    Tiers:
      1) has any Captain's Call card
      2) else has any Underway card
      3) else has any Charted Next card
      4) else only Recently Landed cards
      5) no cards (alphabetical)
    """
    per_col: dict[str, dict[str, int]] = {}
    latest_by_project: dict[str, tuple[float, str]] = {}
    if board is not None:
        for col in VALID_COLUMNS:
            for card in board.columns[col]:
                if not card.project or card.is_warning:
                    continue
                bucket = per_col.setdefault(card.project, {})
                bucket[col] = bucket.get(col, 0) + 1
                epoch = _parse_activity_epoch(card.activity_at)
                if epoch is not None and card.activity_at:
                    prev = latest_by_project.get(card.project)
                    if prev is None or epoch > prev[0]:
                        latest_by_project[card.project] = (epoch, card.activity_at)

    summaries: list[ProjectBoardSummary] = []
    for proj in projects:
        bucket = per_col.get(proj.name, {})
        latest = latest_by_project.get(proj.name)
        summaries.append(
            ProjectBoardSummary(
                project=proj,
                call=bucket.get(COLUMN_CAPTAINS_CALL, 0),
                underway=bucket.get(COLUMN_UNDERWAY, 0),
                next_queued=bucket.get(COLUMN_CHARTED_NEXT, 0),
                landed=bucket.get(COLUMN_LANDED, 0),
                latest_activity=latest[1] if latest is not None else None,
            )
        )

    def _sort_key(summary: ProjectBoardSummary) -> tuple[int, int, float, str, str]:
        name = summary.project.name
        if summary.tier == 5:
            return (5, 0, 0.0, name.lower(), name)
        latest = latest_by_project.get(name)
        if latest is not None:
            return (summary.tier, 0, -latest[0], name.lower(), name)
        return (summary.tier, 1, 0.0, name.lower(), name)

    return sorted(summaries, key=_sort_key)
