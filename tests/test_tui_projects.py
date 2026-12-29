"""Headless Textual tests for the Projects drawer and project ordering."""

from __future__ import annotations

import asyncio
import json

from textual.containers import Vertical
from textual.widgets import Button, Input, ListView, Static

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import projects_modal_min_size
from bearings_axi.tui.modals import CardDetailModal, ProjectsModal
from bearings_axi.tui.widgets import KanbanCard, KanbanColumn

from .conftest import StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def test_tui_projects_drawer_and_filter(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            await pilot.press("escape")
            await pilot.pause(0.1)

            # Filter with '/'
            await pilot.press("slash")
            await pilot.pause(0.05)
            inp = app.query_one("#filter-input", Input)
            inp.value = "bearings-axi-v1"
            await pilot.pause(0.1)
            underway = app.query_one("#col-underway", KanbanColumn)
            assert len(underway.cards) == 1
            assert underway.cards[0].card.id == "bearings-axi-v1"

    asyncio.run(_run())


def test_tui_filter_submit_blurs_input_and_keeps_query(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("slash")
            await pilot.pause(0.05)
            inp = app.query_one("#filter-input", Input)
            inp.value = "bearings-axi-v1"
            await pilot.pause(0.1)
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert inp.has_class("visible")
            assert not inp.has_focus
            assert app._query_filter == "bearings-axi-v1"
            assert isinstance(app.focused, KanbanCard)
            assert app.focused.card.id == "bearings-axi-v1"

            await pilot.press("j")
            await pilot.pause(0.05)
            assert inp.value == "bearings-axi-v1"
            assert app._query_filter == "bearings-axi-v1"
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardDetailModal)

            await pilot.press("escape")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)
            assert inp.has_class("visible")
            assert inp.value == "bearings-axi-v1"
            assert app._query_filter == "bearings-axi-v1"
            underway = app.query_one("#col-underway", KanbanColumn)
            assert [card.card.id for card in underway.cards] == ["bearings-axi-v1"]

    asyncio.run(_run())


def test_tui_project_filter_matches_normalized_project_exactly(stub_home: StubHome) -> None:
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
        ],
        "gates": [],
        "landed": [],
    }
    stub_home.configure(snapshot_raw=json.dumps(snap))
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0, initial_project="api")
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            underway = app.query_one("#col-underway", KanbanColumn)
            assert [card.card.id for card in underway.cards] == ["task-api"]

    asyncio.run(_run())


def test_tui_vim_motions_projects_modal_and_board(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            # Move to Underway column (4 cards) and test G/g
            await pilot.press("l")
            await pilot.pause(0.05)
            await pilot.press("G")
            await pilot.pause(0.05)
            focused = app.focused
            assert isinstance(focused, KanbanCard)
            assert focused.card_index == 3
            await pilot.press("g")
            await pilot.pause(0.05)
            focused = app.focused
            assert isinstance(focused, KanbanCard)
            assert focused.card_index == 0

            # Projects modal: j/k/G/g navigation and q to close
            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            lv = app.screen.query_one("#projects-list", ListView)
            assert lv.index == 0
            await pilot.press("j")
            await pilot.pause(0.05)
            assert lv.index == 1
            await pilot.press("k")
            await pilot.pause(0.05)
            assert lv.index == 0
            await pilot.press("G")
            await pilot.pause(0.05)
            assert lv.index == len(app.screen._choices) - 1
            await pilot.press("g")
            await pilot.pause(0.05)
            assert lv.index == 0
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, ProjectsModal)

    asyncio.run(_run())


def test_tui_projects_modal_sorted_by_latest_activity_and_count_beside_name(
    stub_home: StubHome,
) -> None:
    stub_home.configure(
        snapshot_fixture="real_shape_fleet.json",
        task_list_fixture="real_shape_task_list.toon",
    )
    stub_home.clear_calls()
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            # _choices[0] is None ("All projects"), followed by tier-sorted project names
            project_order = app.screen._choices[1:]
            assert project_order == [
                "alpha-service",
                "beta-cli",
                "bearings-axi",
                "local-lab",
                "manual-pr-repo",
                "legacy-proj",
            ]

            labels = [str(lbl.render()) for lbl in app.screen.query("#projects-list Label")]
            # Per-status breakdown shown beside project name (zero statuses omitted, no em dashes)
            rows = [lbl.splitlines() for lbl in labels[1:]]
            expected = [
                ("alpha-service", "1 call · 1 underway · 1 next", "Core backend service"),
                ("beta-cli", "2 call · 1 landed", "Utility CLI tool"),
                ("bearings-axi", "1 underway", "Terminal Kanban TUI for Firstmate"),
                ("local-lab", "1 next", "Local experiments"),
                ("manual-pr-repo", "1 landed", "Hand-written PR descriptions"),
                ("legacy-proj", None, "Plain legacy entry without brackets"),
            ]
            assert len(rows) == len(expected)
            for row, (name, breakdown, description) in zip(rows, expected, strict=True):
                assert len(row) == 2
                assert row[0].startswith(name)
                if breakdown is None:
                    assert row[0] == name
                else:
                    assert breakdown in row[0]
                assert row[1] == description
            assert all("\u2014" not in lbl for lbl in labels)

            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())

    # Single batched fm-tasks-axi.sh list call during board refresh
    task_calls = [c for c in stub_home.read_calls() if c["script"] == "fm-tasks-axi.sh"]
    assert len(task_calls) == 1
    assert task_calls[0]["argv"] == ["list", "--fields", "created,closed", "--limit", "1000"]


def test_tui_small_terminal_projects_modal_and_resize_recovery(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    proj_w, proj_h = projects_modal_min_size()

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(120, 32)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            dialog = app.screen.query_one("#projects-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            assert dialog.display is True
            assert notice.display is False
            lv = app.screen.query_one("#projects-list", ListView)
            assert lv.index == 0

            await pilot.resize_terminal(proj_w - 5, proj_h - 3)
            await pilot.pause(0.05)
            assert dialog.display is False
            assert dialog.disabled is True
            assert app.screen.focused is None
            assert notice.display is True
            assert f"need {proj_w}x{proj_h}, have {proj_w - 5}x{proj_h - 3}" in str(notice.render())
            for key in ("j", "k", "G", "g", "enter"):
                await pilot.press(key)
                await pilot.pause(0.02)
            assert lv.index == 0
            assert isinstance(app.screen, ProjectsModal)

            await pilot.resize_terminal(proj_w, proj_h)
            await pilot.pause(0.1)
            assert dialog.display is True
            assert dialog.disabled is False
            assert notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert dialog in focused.ancestors_with_self
            assert_widget_visible(dialog)
            lv = app.screen.query_one("#projects-list", ListView)
            assert_widget_visible(lv)
            assert lv.scrollable_content_region.height >= 3
            close = app.screen.query_one("#close-projects", Button)
            assert_widget_visible(close)
            assert_inside(dialog, close)

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, ProjectsModal)

    asyncio.run(_run())


def test_tui_projects_descriptions_plain_text_truncated_and_narrow_navigation(
    stub_home: StubHome,
) -> None:
    (stub_home.data_dir / "projects.md").write_text(
        "# Registered Projects\n\n"
        "- orchard-ui [no-mistakes +yolo] - A fictional dashboard [beta] for tending "
        "orchard schedules and long-running inventory notes that shorten cleanly "
        "(added 2026-12-01)\n"
        "- quiet-cli [local-only]\n",
        encoding="utf-8",
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            labels = {
                str(lbl.render()).splitlines()[0].split()[0]: str(lbl.render())
                for lbl in app.screen.query("#projects-list Label")
            }
            orchard = labels["orchard-ui"].splitlines()
            assert len(orchard) == 2
            assert "[beta]" in orchard[1]
            assert len(orchard[1]) <= 72
            assert orchard[1].endswith("…")
            assert labels["quiet-cli"] == "quiet-cli"

            await pilot.resize_terminal(60, 24)
            await pilot.pause(0.1)
            dialog = app.screen.query_one("#projects-dialog", Vertical)
            assert dialog.display is True
            labels = {
                str(lbl.render()).splitlines()[0].split()[0]: str(lbl.render())
                for lbl in app.screen.query("#projects-list Label")
            }
            orchard = labels["orchard-ui"].splitlines()
            assert len(orchard) == 2
            assert all(len(line) <= 45 for line in orchard)
            assert "[beta]" in orchard[1]
            assert orchard[1].endswith("…")
            assert labels["quiet-cli"] == "quiet-cli"

            lv = app.screen.query_one("#projects-list", ListView)
            await pilot.press("j")
            await pilot.pause(0.05)
            assert lv.index == 1
            await pilot.press("G")
            await pilot.pause(0.05)
            assert lv.index == len(app.screen._choices) - 1
            await pilot.press("g")
            await pilot.pause(0.05)
            assert lv.index == 0
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, ProjectsModal)

    asyncio.run(_run())
