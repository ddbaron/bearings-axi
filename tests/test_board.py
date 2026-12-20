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
)
from bearings_axi.contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_CHARTED_NEXT,
    COLUMN_LANDED,
    COLUMN_UNDERWAY,
)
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
