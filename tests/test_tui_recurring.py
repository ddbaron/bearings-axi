"""Headless Textual tests for the read-only Recurring view."""

from __future__ import annotations

import asyncio

from textual.widgets import ListView, Static

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.recurring_modals import RecurringDetailModal, RecurringModal

from .conftest import StubHome
from .tui_helpers import wait_for_board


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
