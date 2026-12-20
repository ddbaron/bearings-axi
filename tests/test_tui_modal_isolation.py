"""Headless Textual tests for modal keybinding isolation from board actions."""

from __future__ import annotations

import asyncio

from textual.widgets import Button, Input

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.modals import (
    CardDetailModal,
    DecisionModal,
    ProjectsModal,
    ScoutReportModal,
)
from bearings_axi.tui.recurring_modals import RecurringDetailModal, RecurringModal
from bearings_axi.tui.widgets import KanbanCard

from .conftest import StubHome
from .tui_helpers import wait_for_board


def _assert_board_untouched(app: BearingsApp) -> None:
    assert app._project_filter is None
    assert app._owner_filter is None
    assert app._all_decisions is False
    assert app._query_filter == ""
    assert not app.query_one("#filter-input", Input).has_class("visible")
    assert not isinstance(app.focused, KanbanCard)


def test_tui_modal_keybindings_do_not_leak_to_board(stub_home: StubHome) -> None:
    (stub_home.root / "data" / "recurring.toml").write_text(
        """
[[job]]
id = "job-1"
name = "Job One"
schedule = "Daily"
runner = "launchd"
source = "com.example.job"
""",
        encoding="utf-8",
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            stub_home.clear_calls()

            await pilot.press("p", "r", "R", "H", "slash")
            await pilot.pause(0.15)
            assert isinstance(app.screen, CardDetailModal)
            _assert_board_untouched(app)
            for _ in range(40):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.02)
            calls = stub_home.read_calls()
            assert not any(c["script"] == "fm-bearings-snapshot.sh" for c in calls)
            assert not any(
                c["script"] == "fm-captain-hold.sh"
                and c["argv"][0] in {"answers", "hold", "reconcile-requests"}
                for c in calls
            )
            stub_home.clear_calls()

            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            await pilot.press("p", "r", "R", "H", "slash")
            await pilot.pause(0.15)
            assert isinstance(app.screen, DecisionModal)
            _assert_board_untouched(app)
            assert stub_home.read_calls() == []
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardDetailModal)

            await pilot.press("v")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ScoutReportModal)
            await pilot.press("p", "r", "R", "H", "a", "slash")
            await pilot.pause(0.15)
            assert isinstance(app.screen, ScoutReportModal)
            _assert_board_untouched(app)
            assert stub_home.read_calls() == []
            await pilot.press("escape")
            await pilot.pause(0.05)
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            await pilot.press("p", "r", "R", "H", "a", "slash", "h", "l")
            await pilot.pause(0.15)
            assert isinstance(app.screen, ProjectsModal)
            _assert_board_untouched(app)
            assert stub_home.read_calls() == []
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, ProjectsModal)

            await pilot.press("R")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringModal)
            await pilot.press("p", "r", "H", "a", "slash", "h", "l")
            await pilot.pause(0.15)
            assert isinstance(app.screen, RecurringModal)
            _assert_board_untouched(app)
            assert stub_home.read_calls() == []

            await pilot.press("enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringDetailModal)
            await pilot.press("p", "r", "H", "a", "slash", "h", "l")
            await pilot.pause(0.15)
            assert isinstance(app.screen, RecurringDetailModal)
            _assert_board_untouched(app)
            assert stub_home.read_calls() == []

            await pilot.press("q")
            await pilot.pause(0.05)
            assert isinstance(app.screen, RecurringModal)
            await pilot.press("q")
            await pilot.pause(0.05)
            assert not isinstance(app.screen, RecurringModal)

    asyncio.run(_run())
