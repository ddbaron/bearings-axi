"""Headless Textual tests for the read-only Recurring view."""

from __future__ import annotations

import asyncio

from textual.containers import Vertical, VerticalScroll
from textual.widgets import Button, ListView, Static

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import recurring_detail_min_size, recurring_modal_min_size
from bearings_axi.tui.recurring_modals import RecurringDetailModal, RecurringModal

from .conftest import StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def test_tui_recurring_modal_list_detail_report_and_missing_file(stub_home: StubHome) -> None:
    act_file = stub_home.root / "state" / "oss.stamp"
    act_file.parent.mkdir(parents=True, exist_ok=True)
    act_file.write_text("ok\n", encoding="utf-8")
    report_file = stub_home.root / "data" / "oss-report.md"
    report_file.write_text("# OSS Weekly\nAll clear on bearings-axi.\n", encoding="utf-8")

    toml_path = stub_home.root / "data" / "recurring.toml"
    toml_path.write_text(
        """
[[job]]
id = "oss-maint"
name = "OSS Weekly Maintenance"
schedule = "Mondays 09:00"
runner = "firstmate"
source = "bin/fm-oss-maint.sh"
project = "bearings-axi"
activity = "state/oss.stamp"
report = "data/oss-report.md"
notes = "Reviews open PRs and releases."

[[job]]
id = "nightly-sync"
name = "Nightly Sync"
schedule = "Daily 03:00"
runner = "launchd"
source = "com.example.sync.plist"
activity = "state/missing.stamp"
notes = "Syncs local mirrors."
""",
        encoding="utf-8",
    )

    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            stub_home.clear_calls()

            # Open Recurring modal with R
            await pilot.press("R")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringModal)

            labels = [str(lbl.render()) for lbl in app.screen.query("#recurring-list Label")]
            assert len(labels) == 2
            assert "OSS Weekly Maintenance" in labels[0]
            assert "(firstmate)" in labels[0]
            assert "[bearings-axi]" in labels[0]
            assert "just now" in labels[0]
            assert "Mondays 09:00" in labels[0]
            assert "Nightly Sync" in labels[1]
            assert "(launchd)" in labels[1]
            assert "|  -  |" in labels[1]

            # Vim navigation j/k/G/g
            lv = app.screen.query_one("#recurring-list", ListView)
            await pilot.press("j")
            await pilot.pause(0.05)
            assert lv.index == 1
            await pilot.press("k")
            await pilot.pause(0.05)
            assert lv.index == 0
            await pilot.press("G")
            await pilot.pause(0.05)
            assert lv.index == 1
            await pilot.press("g")
            await pilot.pause(0.05)
            assert lv.index == 0

            # Enter opens read-only detail panel with notes, source, and report contents
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringDetailModal)
            body_text = str(app.screen.query_one("#recurring-detail-body", Static).render())
            assert "Source: bin/fm-oss-maint.sh" in body_text
            assert "Reviews open PRs and releases." in body_text
            assert "All clear on bearings-axi." in body_text

            # Vim scroll and q closes detail panel back to RecurringModal
            await pilot.press("j", "k", "G", "g", "q")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringModal)

            # R closes RecurringModal back to board
            await pilot.press("R")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, RecurringModal)

            # Missing recurring.toml shows calm notice and does not crash
            toml_path.unlink()
            await pilot.press("R")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringModal)
            notice = app.screen.query_one("#recurring-notice", Static)
            assert notice.has_class("visible")
            assert "No recurring jobs file found" in str(notice.render())
            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())
    # Strictly read-only: opening Recurring view never invokes firstmate scripts
    assert stub_home.read_calls() == []


def test_tui_small_terminal_recurring_modals_and_resize_recovery(stub_home: StubHome) -> None:
    (stub_home.root / "data" / "recurring.toml").write_text(
        """
[[job]]
id = "job-1"
name = "Job One"
schedule = "Daily"
runner = "launchd"
source = "com.example.job"
notes = "Notes line"
""",
        encoding="utf-8",
    )
    config = resolve_home(str(stub_home.root))
    modal_w, modal_h = recurring_modal_min_size()
    detail_w, detail_h = recurring_detail_min_size()

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("R")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringModal)
            dialog = app.screen.query_one("#recurring-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            lv = app.screen.query_one("#recurring-list", ListView)
            assert lv.index == 0

            await pilot.resize_terminal(modal_w - 1, modal_h - 1)
            await pilot.pause(0.05)
            assert dialog.display is False
            assert dialog.disabled is True
            assert app.screen.focused is None
            assert notice.display is True
            assert f"need {modal_w}x{modal_h}, have {modal_w - 1}x{modal_h - 1}" in str(
                notice.render()
            )
            for key in ("j", "k", "G", "g", "enter"):
                await pilot.press(key)
                await pilot.pause(0.02)
            assert lv.index == 0
            assert isinstance(app.screen, RecurringModal)

            await pilot.resize_terminal(modal_w, modal_h)
            await pilot.pause(0.1)
            assert dialog.display is True
            assert dialog.disabled is False
            assert notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert dialog in focused.ancestors_with_self
            assert_widget_visible(dialog)
            lv = app.screen.query_one("#recurring-list", ListView)
            assert_widget_visible(lv)
            assert lv.scrollable_content_region.height >= 3
            close = app.screen.query_one("#close-recurring", Button)
            assert_widget_visible(close)
            assert_inside(dialog, close)

            await pilot.resize_terminal(140, 40)
            await pilot.pause(0.1)
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, RecurringDetailModal)
            detail_dialog = app.screen.query_one("#recurring-detail-dialog", Vertical)
            detail_notice = app.screen.query_one("#modal-too-small", Static)

            await pilot.resize_terminal(detail_w - 1, detail_h - 1)
            await pilot.pause(0.05)
            assert detail_dialog.display is False
            assert detail_dialog.disabled is True
            assert app.screen.focused is None
            assert detail_notice.display is True
            assert f"need {detail_w}x{detail_h}, have {detail_w - 1}x{detail_h - 1}" in str(
                detail_notice.render()
            )

            await pilot.resize_terminal(detail_w, detail_h)
            await pilot.pause(0.1)
            assert detail_dialog.display is True
            assert detail_dialog.disabled is False
            assert detail_notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert detail_dialog in focused.ancestors_with_self
            assert_widget_visible(detail_dialog)
            title = app.screen.query_one("#recurring-detail-title", Static)
            assert_widget_visible(title)
            assert_inside(detail_dialog, title)
            scroll = app.screen.query_one("#recurring-detail-scroll", VerticalScroll)
            assert_widget_visible(scroll)
            assert scroll.scrollable_content_region.height >= 3
            detail_close = app.screen.query_one("#close-recurring-detail", Button)
            assert_widget_visible(detail_close)
            assert_inside(detail_dialog, detail_close)

            await pilot.press("q")
            await pilot.pause(0.05)
            assert isinstance(app.screen, RecurringModal)
            await pilot.press("q")
            await pilot.pause(0.05)
            assert not isinstance(app.screen, RecurringModal)

    asyncio.run(_run())
