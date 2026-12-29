"""Tests for Kanban board projection, filtering, empty states, and TOON output."""

from __future__ import annotations

from pathlib import Path

import toon_format

from bearings_axi.board import (
    board_to_document,
    build_board,
    empty_state_message,
    filter_board,
    sorted_projects_for_board,
)
from bearings_axi.contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_CHARTED_NEXT,
    COLUMN_LANDED,
    COLUMN_UNDERWAY,
    ProjectBoardSummary,
    ProjectEntry,
)
from bearings_axi.firstmate import _parse_task_list_output
from bearings_axi.output import encode_document
from bearings_axi.projects import parse_projects_text
from bearings_axi.tui.modals import format_project_row

from .conftest import load_fixture_json


def _sample_projects():
    text = (Path(__file__).parent / "fixtures" / "sample_projects.md").read_text(encoding="utf-8")
    return parse_projects_text(text)


def test_build_active_fleet_board() -> None:
    snap = load_fixture_json("active_fleet.json")
    board = build_board(snap, _sample_projects())

    # Captain's Call deduplicates contributions.captain against decisions_open
    captain_ids = [c.id for c in board.columns[COLUMN_CAPTAINS_CALL]]
    assert captain_ids == ["call-design-1", "call-underway-1", "call-contrib-1"]

    # Actively worked held task appears in both Captain's Call and Underway with cross-badges
    call_underway = next(
        c for c in board.columns[COLUMN_CAPTAINS_CALL] if c.id == "call-underway-1"
    )
    assert call_underway.also_underway is True
    assert call_underway.project == "alpha-service"

    underway_by_id = {c.id: c for c in board.columns[COLUMN_UNDERWAY]}
    assert underway_by_id["call-underway-1"].has_captain_hold is True
    assert underway_by_id["bearings-axi-v1"].project == "bearings-axi"
    assert underway_by_id["done-awaiting-1"].pr_url == "https://github.com/example/beta-cli/pull/55"

    # Underway ordering: working first, then done
    states = [c.state for c in board.columns[COLUMN_UNDERWAY]]
    assert states[-1] == "done"

    # Counts & TOON round-trip
    assert board.counts[COLUMN_CAPTAINS_CALL] == 3
    assert board.counts[COLUMN_UNDERWAY] == 4
    assert board.counts[COLUMN_CHARTED_NEXT] == 2
    assert board.counts[COLUMN_LANDED] == 2
    assert board.counts["warnings"] == 0

    doc = board_to_document(board)
    encoded = encode_document(doc).decode("utf-8")
    decoded = toon_format.decode(encoded)
    assert isinstance(decoded, dict)
    assert decoded["home"] == "test-home/firstmate"
    assert decoded["counts"]["underway"] == 4


def test_empty_fleet_proven_clear_vs_unclear() -> None:
    clear_board = build_board(load_fixture_json("empty_clear.json"))
    assert empty_state_message(clear_board, COLUMN_CAPTAINS_CALL) == (
        "Nothing needs your action right now"
    )
    assert empty_state_message(clear_board, COLUMN_UNDERWAY) == "Nothing is underway"
    assert empty_state_message(clear_board, COLUMN_CHARTED_NEXT) == "Nothing is queued"
    assert empty_state_message(clear_board, COLUMN_LANDED) == "No recent completions in baseline"

    unclear_board = build_board(load_fixture_json("empty_unclear.json"))
    assert empty_state_message(unclear_board, COLUMN_CAPTAINS_CALL) == (
        "No decisions recorded (coverage: 2/5 checked)"
    )


def test_build_board_normalizes_malformed_contribution_counts() -> None:
    board = build_board(
        {
            "schema": "fm-bearings.v1",
            "home": "test-home/firstmate",
            "generated": "2026-12-20T14:04:22Z",
            "contributions": {"checked": "n/a", "known": {"bad": 1}},
            "decisions_open": [],
            "in_flight": [],
            "gates": [],
            "landed": [],
            "secondmates": [],
            "secondmate_reconcile": [],
            "reports": [],
            "recorded_prs": [],
            "omitted": [],
        }
    )
    assert board.contributions_checked == 0
    assert board.contributions_known == 0


def test_filtered_boards_use_filtered_empty_state_not_fleet_status() -> None:
    board = build_board(load_fixture_json("active_fleet.json"), _sample_projects())

    unfiltered_doc = board_to_document(board)
    assert unfiltered_doc["captains_call"]
    assert "captains_call_status" not in unfiltered_doc

    clear_doc = board_to_document(build_board(load_fixture_json("empty_clear.json")))
    assert clear_doc["captains_call_status"] == "Nothing needs your action right now"
    unclear_doc = board_to_document(build_board(load_fixture_json("empty_unclear.json")))
    assert unclear_doc["captains_call_status"] == "No decisions recorded (coverage: 2/5 checked)"

    column_filtered = filter_board(board, column=COLUMN_UNDERWAY)
    assert column_filtered.is_filtered is True
    column_doc = board_to_document(column_filtered)
    assert column_doc["captains_call"] == []
    assert "captains_call_status" not in column_doc
    assert column_doc["underway"]
    assert empty_state_message(column_filtered, COLUMN_CAPTAINS_CALL) == (
        "No cards match the current filters"
    )
    assert empty_state_message(column_filtered, COLUMN_CHARTED_NEXT) == (
        "No cards match the current filters"
    )

    project_filtered = filter_board(board, project="bearings-axi")
    assert project_filtered.is_filtered is True
    project_doc = board_to_document(project_filtered)
    assert project_doc["captains_call"] == []
    assert "captains_call_status" not in project_doc
    assert project_doc["underway"]

    owner_filtered = filter_board(board, owner="(nobody)")
    assert owner_filtered.is_filtered is True
    owner_doc = board_to_document(owner_filtered)
    assert "captains_call_status" not in owner_doc
    assert empty_state_message(owner_filtered, COLUMN_CAPTAINS_CALL) == (
        "No cards match the current filters"
    )

    query_filtered = filter_board(board, query="Kanban TUI")
    assert query_filtered.is_filtered is True
    query_doc = board_to_document(query_filtered)
    assert query_doc["captains_call"] == []
    assert "captains_call_status" not in query_doc
    assert query_doc["underway"]


def test_warnings_pinned_in_charted_next_and_excluded_from_queued_count() -> None:
    board = build_board(load_fixture_json("warnings_fleet.json"))
    assert board.counts[COLUMN_CAPTAINS_CALL] == 0
    assert board.counts[COLUMN_CHARTED_NEXT] == 1  # only queued-normal
    assert board.counts["warnings"] == 3  # return-catchup, main-inventory, secondmate_reconcile

    charted = board.columns[COLUMN_CHARTED_NEXT]
    assert all(c.is_warning for c in charted[:3])
    assert charted[-1].id == "queued-normal"
    assert charted[-1].is_warning is False


def test_multi_home_and_filters() -> None:
    board = build_board(load_fixture_json("multi_home.json"), _sample_projects())
    assert len(board.secondmates) == 4
    assert {m.freshness for m in board.secondmates} == {
        "live",
        "cached",
        "unavailable",
        "contradiction",
    }

    east_only = filter_board(board, owner="mate-east")
    assert east_only.counts[COLUMN_CAPTAINS_CALL] == 1
    assert east_only.counts[COLUMN_UNDERWAY] == 1
    assert east_only.counts[COLUMN_LANDED] == 0

    proj_only = filter_board(board, project="alpha-service")
    assert proj_only.counts[COLUMN_UNDERWAY] == 1


def test_filter_board_project_matches_normalized_project_exactly() -> None:
    def _proj(name: str) -> ProjectEntry:
        return ProjectEntry(
            name=name,
            mode="no-mistakes",
            raw_mode="no-mistakes",
            yolo=False,
            branch_prefix="fm/",
            forge="none",
            pr="auto",
            description="",
        )

    projects = [_proj("api"), _proj("api-gateway")]
    snap = {
        "schema": "fm-bearings.v1",
        "home": "test-home",
        "generated": "2026-12-20T16:00:00Z",
        "decisions_open": [],
        "in_flight": [
            {"id": "task-api", "state": "working", "repo": "api", "name": "API"},
            {
                "id": "task-gateway",
                "state": "working",
                "repo": "/Users/x/api-gateway",
                "name": "Gateway",
            },
            {
                "id": "task-git",
                "state": "working",
                "repo": "/Users/x/api-gateway.git",
                "name": "Gateway clone",
            },
            {"id": "task-tmp", "state": "working", "repo": "/tmp/repos/foo", "name": "Foo"},
        ],
        "gates": [],
        "landed": [],
    }
    board = build_board(snap, projects)

    def _ids(filtered):
        return sorted(card.id for cards in filtered.columns.values() for card in cards)

    assert _ids(filter_board(board, project="api")) == ["task-api"]
    assert _ids(filter_board(board, project="API")) == ["task-api"]
    assert _ids(filter_board(board, project="api-gateway")) == ["task-gateway", "task-git"]
    assert _ids(filter_board(board, project="foo")) == ["task-tmp"]
    assert _ids(filter_board(board, project="tmp")) == []


def test_sorted_projects_by_latest_card_activity_with_real_snapshot_shape() -> None:
    snap = load_fixture_json("real_shape_fleet.json")
    task_list_text = (Path(__file__).parent / "fixtures" / "real_shape_task_list.toon").read_text(
        encoding="utf-8"
    )
    task_meta = _parse_task_list_output(task_list_text)
    projects = _sample_projects()

    board = build_board(snap, projects, task_meta=task_meta)

    # Cards across all four columns resolve project & activity from task_meta + gates.filed
    captains_by_id = {c.id: c for c in board.columns[COLUMN_CAPTAINS_CALL]}
    assert captains_by_id["call-alpha-1"].project == "alpha-service"
    assert captains_by_id["call-alpha-1"].activity_at == "2026-12-19"
    assert captains_by_id["call-beta-1"].project == "beta-cli"
    assert captains_by_id["call-beta-2"].project == "beta-cli"
    # Remote secondmate row and repo="-" task remain unassigned
    assert captains_by_id["call-remote-1"].project is None
    assert captains_by_id["call-norepo-1"].project is None

    # in_flight keeps its snapshot repo even when backlog has repo="-", and gets created date
    underway_by_id = {c.id: c for c in board.columns[COLUMN_UNDERWAY]}
    assert underway_by_id["bearings-axi-v1"].project == "bearings-axi"
    assert underway_by_id["bearings-axi-v1"].activity_at == "2026-12-20"

    # gates use fresher of gates[].filed and task_meta.created
    gates_by_id = {c.id: c for c in board.columns[COLUMN_CHARTED_NEXT]}
    assert gates_by_id["gate-local-1"].project == "local-lab"
    assert gates_by_id["gate-local-1"].activity_at == "2026-12-19"

    # landed uses task_meta.closed
    landed_by_id = {c.id: c for c in board.columns[COLUMN_LANDED]}
    assert landed_by_id["landed-manual-1"].project == "manual-pr-repo"
    assert landed_by_id["landed-manual-1"].activity_at == "2026-12-20"
    assert landed_by_id["landed-beta-1"].project == "beta-cli"
    assert landed_by_id["landed-beta-1"].activity_at == "2026-12-17"

    ordered = sorted_projects_for_board(projects, board)
    # Ranked by most urgent Kanban tier:
    # 1) call: alpha-service (2026-12-20), beta-cli (2026-12-18)
    # 2) underway: bearings-axi (2026-12-20)
    # 3) next: local-lab (2026-12-19)
    # 4) landed: manual-pr-repo (2026-12-20)
    # 5) no cards: legacy-proj
    assert [s.project.name for s in ordered] == [
        "alpha-service",
        "beta-cli",
        "bearings-axi",
        "local-lab",
        "manual-pr-repo",
        "legacy-proj",
    ]
    by_name = {s.project.name: (s.tier, s.total, s.breakdown, s.latest_activity) for s in ordered}
    assert by_name == {
        "alpha-service": (1, 3, "1 call · 1 underway · 1 next", "2026-12-20"),
        "beta-cli": (1, 3, "2 call · 1 landed", "2026-12-18"),
        "bearings-axi": (2, 1, "1 underway", "2026-12-20"),
        "local-lab": (3, 1, "1 next", "2026-12-19"),
        "manual-pr-repo": (4, 1, "1 landed", "2026-12-20"),
        "legacy-proj": (5, 0, "", None),
    }
    # Project counts equal exact number of assigned board cards across all 4 columns
    assigned_cards = sum(
        1
        for col in (COLUMN_CAPTAINS_CALL, COLUMN_UNDERWAY, COLUMN_CHARTED_NEXT, COLUMN_LANDED)
        for card in board.columns[col]
        if card.project is not None
    )
    assert sum(s.total for s in ordered) == assigned_cards == 9


def test_sorted_projects_within_tier_tiebreak_and_row_truncation() -> None:
    def _proj(name: str) -> ProjectEntry:
        return ProjectEntry(
            name=name,
            mode="no-mistakes",
            raw_mode="no-mistakes",
            yolo=False,
            branch_prefix="fm/",
            forge="none",
            pr="auto",
            description="",
        )

    projects = [
        _proj("zero-z"),
        _proj("call-undated"),
        _proj("call-tie-b"),
        _proj("call-tie-a"),
        _proj("call-newest"),
        _proj("zero-a"),
    ]
    snap = {
        "schema": "fm-bearings.v1",
        "home": "test-home",
        "generated": "2026-12-20T16:00:00Z",
        "decisions_open": [
            {"id": "c-new", "repo": "call-newest", "summary": "New", "created": "2026-12-20"},
            {"id": "c-tb", "repo": "call-tie-b", "summary": "Tie B", "created": "2026-12-19"},
            {"id": "c-ta", "repo": "call-tie-a", "summary": "Tie A", "created": "2026-12-19"},
            {"id": "c-un", "repo": "call-undated", "summary": "Undated"},
        ],
        "in_flight": [],
        "gates": [],
        "landed": [],
    }
    board = build_board(snap, projects)
    ordered = sorted_projects_for_board(projects, board)
    assert [s.project.name for s in ordered] == [
        "call-newest",
        "call-tie-a",
        "call-tie-b",
        "call-undated",
        "zero-a",
        "zero-z",
    ]

    # Narrow terminal truncates breakdown before project name
    busy = ProjectBoardSummary(
        project=_proj("tp_reporting_mcp"),
        call=1,
        underway=2,
        next_queued=3,
        landed=1,
    )
    wide = format_project_row(busy, name_width=16, max_width=72)
    assert wide == "tp_reporting_mcp   1 call · 2 underway · 3 next · 1 landed"

    narrow = format_project_row(busy, name_width=16, max_width=32)
    assert narrow.startswith("tp_reporting_mcp  ")
    assert narrow.endswith("…")
    assert len(narrow) <= 32

    very_narrow = format_project_row(busy, name_width=16, max_width=18)
    assert very_narrow == "tp_reporting_mcp"


def test_format_project_row_adds_truncated_description_second_line() -> None:
    project = ProjectEntry(
        name="orchard-ui",
        mode="no-mistakes",
        raw_mode="no-mistakes",
        yolo=False,
        branch_prefix="fm/",
        forge="none",
        pr="auto",
        description="A fictional [dashboard] for orchard schedules with extra words",
    )
    summary = ProjectBoardSummary(project=project, underway=2)
    row = format_project_row(summary, name_width=12, max_width=32)
    lines = row.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("orchard-ui")
    assert "2 underway" in lines[0]
    assert lines[1].startswith("A fictional [dashboard]")
    assert lines[1].endswith("…")
    assert len(lines[1]) <= 32

    no_description = ProjectEntry(
        name="quiet-cli",
        mode="local-only",
        raw_mode="local-only",
        yolo=False,
        branch_prefix="fm/",
        forge="none",
        pr="auto",
        description="",
    )
    assert (
        format_project_row(ProjectBoardSummary(project=no_description), max_width=32) == "quiet-cli"
    )
