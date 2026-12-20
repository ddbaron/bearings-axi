"""Headless Textual tests for the bearings-axi board, refresh, and status bar."""

from __future__ import annotations

import asyncio
import json

import pytest
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import board_min_size
from bearings_axi.tui.widgets import FleetStatusBar, KanbanColumn

from .conftest import FIXTURES_DIR, StubHome
from .tui_helpers import assert_widget_visible, wait_for_board


def test_tui_renders_board_and_warnings(stub_home: StubHome) -> None:
    stub_home.configure(snapshot_fixture="warnings_fleet.json")
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            charted = app.query_one("#col-charted_next", KanbanColumn)
            assert len(charted.cards) == 4  # 3 warnings + 1 queued
            assert charted.cards[0].card.is_warning is True
            assert charted.cards[-1].card.id == "queued-normal"

    asyncio.run(_run())


def test_tui_refresh_failure_retains_last_good_board(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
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
            await wait_for_board(app, pilot, timeout=4.0)
            # Wait for coalesced follow-up refresh to finish
            await pilot.pause(0.35)
            await wait_for_board(app, pilot, timeout=4.0)

            snap_calls = [
                c for c in stub_home.read_calls() if c["script"] == "fm-bearings-snapshot.sh"
            ]
            # Initial + 1 coalesced follow-up = 2 (never 5 stacked!)
            assert len(snap_calls) == 2

    asyncio.run(_run())


def test_tui_refresh_worker_does_not_dispatch_after_quit(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    posted: list[str] = []
    original_call = BearingsApp.call_from_thread

    def _capture(self, callback, *args, **kwargs):
        name = getattr(callback, "__name__", "")
        if self._exit and name in {"_on_refresh_success", "_on_refresh_failure"}:
            posted.append(name)
            return None
        return original_call(self, callback, *args, **kwargs)

    monkeypatch.setattr(BearingsApp, "call_from_thread", _capture)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            stub_home.configure(snapshot_delay=0.2)
            stub_home.clear_calls()
            app.trigger_refresh()
            for _ in range(50):
                if any(
                    call["script"] == "fm-bearings-snapshot.sh" for call in stub_home.read_calls()
                ):
                    break
                await pilot.pause(0.02)
            assert any(
                call["script"] == "fm-bearings-snapshot.sh" for call in stub_home.read_calls()
            )
            app.action_quit_app()
            await asyncio.sleep(0.5)
            assert posted == []

    asyncio.run(_run())


def test_tui_small_terminal_board_and_resize_recovery(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    need_w, need_h = board_min_size()

    async def _run() -> None:
        # Start below minimum width and height
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(80, 18)) as pilot:
            await wait_for_board(app, pilot)
            board_main = app.query_one("#board-main", Vertical)
            notice = app.query_one("#too-small-view", Static)
            assert board_main.display is False
            assert board_main.disabled is True
            assert app.screen.focused is None
            assert notice.display is True
            msg = str(notice.render())
            assert f"need {need_w}x{need_h}, have 80x18" in msg
            assert "press q to quit" in msg

            stub_home.clear_calls()
            for key in ("p", "R", "r", "a", "slash", "H", "j", "l", "enter"):
                await pilot.press(key)
                await pilot.pause(0.02)
            assert not isinstance(app.screen, ModalScreen)
            assert app._all_decisions is False
            assert app._project_filter is None
            assert app._owner_filter is None
            assert app._query_filter == ""
            assert not app.query_one("#filter-input", Input).has_class("visible")
            assert stub_home.read_calls() == []

            # Width ok, height still too small
            await pilot.resize_terminal(need_w, need_h - 1)
            await pilot.pause(0.05)
            assert board_main.display is False
            assert notice.display is True
            assert f"have {need_w}x{need_h - 1}" in str(notice.render())

            # Resize to exact minimum -> board returns immediately
            await pilot.resize_terminal(need_w, need_h)
            await pilot.pause(0.1)
            assert board_main.display is True
            assert board_main.disabled is False
            assert notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert board_main in focused.ancestors_with_self
            assert_widget_visible(board_main)
            columns = list(app.query(KanbanColumn))
            assert len(columns) == 4
            for col in columns:
                assert_widget_visible(col)
            underway = app.query_one("#col-underway", KanbanColumn)
            assert len(underway.cards) >= 1
            assert_widget_visible(underway.cards[0], min_height=5)
            assert_widget_visible(app.query_one("#fleet-status", FleetStatusBar))

            # Shrink below minimum width -> message returns immediately
            await pilot.resize_terminal(need_w - 1, need_h)
            await pilot.pause(0.05)
            assert board_main.display is False
            assert board_main.disabled is True
            assert notice.display is True
            assert f"have {need_w - 1}x{need_h}" in str(notice.render())

    asyncio.run(_run())


def test_tui_filtered_columns_show_filtered_empty_state(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("slash")
            await pilot.pause(0.05)
            inp = app.query_one("#filter-input", Input)
            inp.value = "Kanban"
            await pilot.pause(0.1)

            captain = app.query_one("#col-captains_call", KanbanColumn)
            assert captain.cards == []
            captain_empty = captain.query_one(".col-empty", Static)
            assert str(captain_empty.render()) == "No cards match the current filters"
            charted = app.query_one("#col-charted_next", KanbanColumn)
            assert charted.cards == []
            assert str(charted.query_one(".col-empty", Static).render()) == (
                "No cards match the current filters"
            )
            underway = app.query_one("#col-underway", KanbanColumn)
            assert len(underway.cards) == 1

            await pilot.press("escape")
            await pilot.pause(0.1)
            assert len(captain.cards) == 3

    asyncio.run(_run())


def test_tui_status_bar_escapes_dynamic_markup(stub_home: StubHome) -> None:
    snap = json.loads((FIXTURES_DIR / "active_fleet.json").read_text(encoding="utf-8"))
    snap["home"] = "fleet[/] [bold]home"
    snap["generated"] = "2026[/] [red]generated"
    snap["secondmates"] = [
        {"id": "mate[/]", "state": "live", "source": "live", "freshness": "live[/]"}
    ]
    stub_home.configure(snapshot_raw=json.dumps(snap))
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(
            config,
            refresh_seconds=0,
            initial_project="proj[/] [green]",
        )
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("H")
            await pilot.pause(0.05)
            await pilot.press("H")
            await pilot.pause(0.05)
            await pilot.press("slash")
            await pilot.pause(0.05)
            inp = app.query_one("#filter-input", Input)
            inp.value = "[/cyan] [bold]query"
            await pilot.pause(0.1)

            bar = app.query_one("#fleet-status", FleetStatusBar)
            status_text = str(bar.render())
            assert "fleet[/] [bold]home" in status_text
            assert "2026[/] [red]generated" in status_text
            assert "mate[/]:live[/]" in status_text
            assert "project=proj[/] [green]" in status_text
            assert "home=mate[/]" in status_text
            assert "/[/cyan] [bold]query" in status_text

    asyncio.run(_run())
