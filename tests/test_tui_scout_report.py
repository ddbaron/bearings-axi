"""Headless Textual tests for the read-only scout report modal."""

from __future__ import annotations

import asyncio

from textual.containers import Vertical, VerticalScroll
from textual.widgets import Button, Static

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import scout_report_min_size
from bearings_axi.tui.modals import CardDetailModal, ScoutReportModal

from .conftest import StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def test_tui_small_terminal_scout_report_modal_and_resize_recovery(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    need_w, need_h = scout_report_min_size()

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

            await pilot.press("v")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ScoutReportModal)
            dialog = app.screen.query_one("#report-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            assert dialog.display is True
            assert notice.display is False

            await pilot.resize_terminal(need_w - 1, need_h + 10)
            await pilot.pause(0.05)
            assert dialog.display is False
            assert dialog.disabled is True
            assert app.screen.focused is None
            assert notice.display is True
            assert f"need {need_w}x{need_h}, have {need_w - 1}x{need_h + 10}" in str(
                notice.render()
            )
            assert "press q to close" in str(notice.render())

            await pilot.resize_terminal(need_w + 10, need_h - 1)
            await pilot.pause(0.05)
            assert dialog.display is False
            assert notice.display is True
            assert f"need {need_w}x{need_h}, have {need_w + 10}x{need_h - 1}" in str(
                notice.render()
            )

            await pilot.resize_terminal(need_w, need_h)
            await pilot.pause(0.1)
            assert dialog.display is True
            assert dialog.disabled is False
            assert notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert dialog in focused.ancestors_with_self
            assert_widget_visible(dialog)
            scroll = app.screen.query_one("#report-scroll", VerticalScroll)
            assert_widget_visible(scroll)
            assert scroll.scrollable_content_region.height >= 3
            close = app.screen.query_one("#close-report", Button)
            assert_widget_visible(close)
            assert_inside(dialog, close)
            header = list(app.screen.query("#report-dialog Static"))[0]
            assert_widget_visible(header)
            assert_inside(dialog, header)

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, ScoutReportModal)

    asyncio.run(_run())


def test_tui_scout_report_title_escapes_markup(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            app.push_screen(ScoutReportModal("report[/] [red]", "body", False))
            await pilot.pause(0.1)
            assert isinstance(app.screen, ScoutReportModal)
            header = list(app.screen.query("#report-dialog Static"))[0]
            header_text = str(header.render())
            assert "Scout Report: report[/] [red]" in header_text

    asyncio.run(_run())
