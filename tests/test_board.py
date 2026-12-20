"""Tests for Kanban board projection, filtering, empty states, and TOON output."""

from __future__ import annotations

from pathlib import Path

import toon_format

from bearings_axi.board import (
    board_to_document,
    build_board,
    empty_state_message,
    filter_board,
    project_card_counts,
    sorted_projects_for_board,
)
from bearings_axi.contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_CHARTED_NEXT,
    COLUMN_LANDED,
    COLUMN_UNDERWAY,
)
from bearings_axi.firstmate import _parse_task_list_output
from bearings_axi.output import encode_document
from bearings_axi.projects import parse_projects_text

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
    counts = project_card_counts(board)
    assert counts["alpha-service"] == 1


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
    # 2026-12-20 tie breaks alphabetically: alpha-service, bearings-axi, manual-pr-repo
    # then 2026-12-19 (local-lab), 2026-12-18 (beta-cli), then 0-card projects (legacy-proj)
    assert [p.name for p, _, _ in ordered] == [
        "alpha-service",
        "bearings-axi",
        "manual-pr-repo",
        "local-lab",
        "beta-cli",
        "legacy-proj",
    ]
    by_name = {p.name: (cnt, ts) for p, cnt, ts in ordered}
    assert by_name == {
        "alpha-service": (3, "2026-12-20"),
        "bearings-axi": (1, "2026-12-20"),
        "manual-pr-repo": (1, "2026-12-20"),
        "local-lab": (1, "2026-12-19"),
        "beta-cli": (3, "2026-12-18"),
        "legacy-proj": (0, None),
    }
    # Project counts equal exact number of assigned board cards across all 4 columns
    assigned_cards = sum(
        1
        for col in (COLUMN_CAPTAINS_CALL, COLUMN_UNDERWAY, COLUMN_CHARTED_NEXT, COLUMN_LANDED)
        for card in board.columns[col]
        if card.project is not None
    )
    assert sum(cnt for _, cnt, _ in ordered) == assigned_cards == 9
