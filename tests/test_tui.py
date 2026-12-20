"""Headless Textual Pilot tests for bearings-axi Kanban TUI (100% offline)."""

from __future__ import annotations

import asyncio

from textual.widgets import Button, Input, Static, TextArea

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.modals import CardDetailModal, DecisionModal, ProjectsModal, ScoutReportModal
from bearings_axi.tui.widgets import KanbanColumn

from .conftest import StubHome


async def _wait_for_board(app: BearingsApp, pilot, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while app._last_good_board is None or app._refresh_in_flight:
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("Timed out waiting for board refresh")
        await pilot.pause(0.05)


def test_tui_renders_board_and_warnings(stub_home: StubHome) -> None:
    stub_home.configure(snapshot_fixture="warnings_fleet.json")
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            charted = app.query_one("#col-charted_next", KanbanColumn)
            assert len(charted.cards) == 4  # 3 warnings + 1 queued
            assert charted.cards[0].card.is_warning is True
            assert charted.cards[-1].card.id == "queued-normal"

    asyncio.run(_run())


def test_tui_open_card_preview_report_and_submit_answer(stub_home: StubHome) -> None:
    stub_home.configure(reconcile_bound=True)
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            # First focused card is call-design-1 in Captain's Call
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)

            # Wait for live detail worker to enable buttons
            for _ in range(30):
                btn = app.screen.query_one("#btn-answer", Button)
                if not btn.disabled:
                    break
                await pilot.pause(0.05)
            assert not app.screen.query_one("#btn-answer", Button).disabled
            assert not app.screen.query_one("#btn-reconcile", Button).disabled

            # Preview linked scout report
            await pilot.press("v")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ScoutReportModal)
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardDetailModal)

            # Open Answer decision modal and submit
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            ta = app.screen.query_one("#decision-textarea", TextArea)
            ta.load_text("Option A: Python + Textual")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await _wait_for_board(app, pilot)

            # Modal dismissed and answer recorded via fm-captain-hold.sh
            assert not isinstance(app.screen, DecisionModal)
            calls = stub_home.read_calls()
            hold_calls = [
                c
                for c in calls
                if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "answers"
            ]
            assert len(hold_calls) == 1
            assert "Option A: Python + Textual" in str(hold_calls[0]["stdin"])

    asyncio.run(_run())


def test_tui_defer_and_reconcile_flows(stub_home: StubHome) -> None:
    stub_home.configure(reconcile_bound=True)
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-defer", Button).disabled:
                    break
                await pilot.pause(0.05)

            # Defer flow
            await pilot.press("d")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            app.screen.query_one("#defer-until", Input).value = "2026-12-31"
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await _wait_for_board(app, pilot)

            # Re-open and test Reconcile flow
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-reconcile", Button).disabled:
                    break
                await pilot.pause(0.05)
            await pilot.press("c")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            app.screen.query_one("#reconcile-note", Input).value = "Re-check PR"
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await _wait_for_board(app, pilot)

            calls = stub_home.read_calls()
            defer_calls = [
                c for c in calls if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "hold"
            ]
            rec_calls = [
                c
                for c in calls
                if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "reconcile-requests"
            ]
            assert len(defer_calls) == 1
            assert "--until" in defer_calls[0]["argv"]
            assert len(rec_calls) == 1
            assert "Re-check PR" in str(rec_calls[0]["stdin"])

    asyncio.run(_run())


def test_tui_projects_drawer_and_filter(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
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


def test_tui_refresh_failure_retains_last_good_board(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            underway = app.query_one("#col-underway", KanbanColumn)
            assert len(underway.cards) == 4

            # Simulate away window / snapshot failure on next refresh
            stub_home.configure(snapshot_rc=1, snapshot_stderr="away window active")
            await pilot.press("r")
            await pilot.pause(0.2)
            while app._refresh_in_flight:
                await pilot.pause(0.05)

            banner = app.query_one("#error-banner", Static)
            assert banner.has_class("visible")
            assert "away window active" in str(banner.render())
            # Last-good board is retained, never wiped!
            assert len(app.query_one("#col-underway", KanbanColumn).cards) == 4

    asyncio.run(_run())


def test_tui_single_flight_coalesces_overlapping_refreshes(stub_home: StubHome) -> None:
    stub_home.configure(snapshot_delay=0.25)
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            # Fire 4 extra refreshes while the initial one is in flight
            await pilot.pause(0.05)
            for _ in range(4):
                app.trigger_refresh()
            await _wait_for_board(app, pilot, timeout=4.0)
            # Wait for coalesced follow-up refresh to finish
            await pilot.pause(0.35)
            await _wait_for_board(app, pilot, timeout=4.0)

            snap_calls = [
                c for c in stub_home.read_calls() if c["script"] == "fm-bearings-snapshot.sh"
            ]
            # Initial + 1 coalesced follow-up = 2 (never 5 stacked!)
            assert len(snap_calls) == 2

    asyncio.run(_run())
