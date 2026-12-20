"""Headless Textual tests for card detail small-terminal guards."""

from __future__ import annotations

import asyncio

from textual.containers import Vertical, VerticalScroll
from textual.widgets import Button, Static

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import card_detail_min_size
from bearings_axi.tui.modals import CardDetailModal

from .conftest import StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def test_tui_card_detail_size_guard_blocks_non_dismiss_actions(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(110, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            dialog = app.screen.query_one("#card-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            assert dialog.display is False
            assert notice.display is True
            for _ in range(60):
                if app.screen._detail is not None:
                    break
                await pilot.pause(0.02)
            assert app.screen._detail is not None
            stub_home.clear_calls()
            scroll = app.screen.query_one("#card-scroll", VerticalScroll)
            assert scroll.scroll_y == 0

            for key in ("a", "d", "c", "v", "j", "k", "g", "G", "h", "l"):
                await pilot.press(key)
                await pilot.pause(0.03)
                assert isinstance(app.screen, CardDetailModal)
            assert scroll.scroll_y == 0
            assert stub_home.read_calls() == []

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


def test_tui_small_terminal_card_detail_modal_and_resize_recovery(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    det_w, det_h = card_detail_min_size()

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(120, 32)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.15)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            dialog = app.screen.query_one("#card-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            assert dialog.display is True
            assert notice.display is False

            await pilot.resize_terminal(det_w - 10, det_h - 4)
            await pilot.pause(0.05)
            assert dialog.display is False
            assert dialog.disabled is True
            assert app.screen.focused is None
            assert notice.display is True
            assert f"need {det_w}x{det_h}, have {det_w - 10}x{det_h - 4}" in str(notice.render())
            assert "press q to close" in str(notice.render())

            await pilot.resize_terminal(det_w, det_h)
            await pilot.pause(0.1)
            assert dialog.display is True
            assert dialog.disabled is False
            assert notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert dialog in focused.ancestors_with_self
            assert_widget_visible(dialog)
            scroll = app.screen.query_one("#card-scroll", VerticalScroll)
            assert_widget_visible(scroll)
            assert scroll.scrollable_content_region.height >= 3
            for selector in (
                "#card-title",
                "#card-meta",
                "#btn-answer",
                "#btn-defer",
                "#btn-reconcile",
                "#btn-report",
                "#btn-close",
            ):
                child = app.screen.query_one(selector)
                assert_widget_visible(child)
                assert_inside(dialog, child)

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())
