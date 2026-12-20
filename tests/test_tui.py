"""Headless Textual Pilot tests for bearings-axi Kanban TUI (100% offline)."""

from __future__ import annotations

import asyncio
import json

from textual.containers import Vertical, VerticalScroll
from textual.widgets import Button, Input, ListView, Static, TextArea

from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import (
    board_min_size,
    card_detail_min_size,
    projects_modal_min_size,
)
from bearings_axi.tui.modals import CardDetailModal, DecisionModal, ProjectsModal, ScoutReportModal
from bearings_axi.tui.recurring_modals import RecurringDetailModal, RecurringModal
from bearings_axi.tui.widgets import KanbanCard, KanbanColumn

from .conftest import FIXTURES_DIR, StubHome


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


def test_tui_card_detail_real_show_output_full_title_and_vim_motions(stub_home: StubHome) -> None:
    snap = json.loads((FIXTURES_DIR / "active_fleet.json").read_text(encoding="utf-8"))
    snap["decisions_open"] = [
        {
            "id": "tp2604-infra-dev",
            "title": "TP-2604: Provision dev infrastructure...",
            "question": "Approve dev cluster sizing?",
            "hold_bucket": "live",
        }
    ]
    stub_home.configure(
        snapshot_raw=json.dumps(snap),
        task_detail_fixture="real_task_show_tp2604.toon",
        open_hold_ids=["tp2604-infra-dev"],
        reconcile_bound=True,
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(100, 28)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)

            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)

            title_text = str(app.screen.query_one("#card-title", Static).render())
            assert "—" not in title_text
            assert (
                "tp2604-infra-dev: TP-2604: Provision dev infrastructure cluster "
                "with automated staging rollout and health verification"
            ) in title_text

            body_text = str(app.screen.query_one("#card-body", Static).render())
            assert "Hold reason:" in body_text
            assert "Approve dev cluster sizing" in body_text
            assert "State: in_flight" in body_text
            assert "Held: yes (captain)" in body_text
            assert "Created: 2026-12-20" in body_text
            assert "state=-" not in body_text
            assert "state=" not in body_text

            # Vim scrolling in card detail modal (j/k/G/g)
            scroll = app.screen.query_one("#card-scroll", VerticalScroll)
            assert scroll.scroll_y == 0
            await pilot.press("j")
            await pilot.pause(0.05)
            assert scroll.scroll_y > 0
            await pilot.press("k")
            await pilot.pause(0.05)
            assert scroll.scroll_y == 0
            await pilot.press("G")
            await pilot.pause(0.05)
            assert scroll.scroll_y > 0
            await pilot.press("g")
            await pilot.pause(0.05)
            assert scroll.scroll_y == 0

            # Vim h/l moves focus between enabled buttons in #card-actions
            await pilot.press("l")
            await pilot.pause(0.05)
            first_btn = app.screen.focused
            assert isinstance(first_btn, Button)
            await pilot.press("l")
            await pilot.pause(0.05)
            second_btn = app.screen.focused
            assert isinstance(second_btn, Button)
            assert second_btn.id != first_btn.id
            await pilot.press("h")
            await pilot.pause(0.05)
            assert app.screen.focused is first_btn

            # q closes card detail modal
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


def test_tui_vim_motions_projects_modal_and_board(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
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
            await _wait_for_board(app, pilot)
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
            assert labels[1].startswith("alpha-service")
            assert "1 call · 1 underway · 1 next" in labels[1]
            assert labels[2].startswith("beta-cli")
            assert "2 call · 1 landed" in labels[2]
            assert labels[3].startswith("bearings-axi")
            assert "1 underway" in labels[3]
            assert labels[4].startswith("local-lab")
            assert "1 next" in labels[4]
            assert labels[5].startswith("manual-pr-repo")
            assert "1 landed" in labels[5]
            assert labels[6] == "legacy-proj"
            assert all("—" not in lbl for lbl in labels)

            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())

    # Single batched fm-tasks-axi.sh list call during board refresh
    task_calls = [c for c in stub_home.read_calls() if c["script"] == "fm-tasks-axi.sh"]
    assert len(task_calls) == 1
    assert task_calls[0]["argv"] == ["list", "--fields", "created,closed", "--limit", "1000"]


def test_tui_small_terminal_board_and_resize_recovery(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    need_w, need_h = board_min_size()

    async def _run() -> None:
        # Start below minimum width and height
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(80, 18)) as pilot:
            await _wait_for_board(app, pilot)
            board_main = app.query_one("#board-main", Vertical)
            notice = app.query_one("#too-small-view", Static)
            assert board_main.display is False
            assert notice.display is True
            msg = str(notice.render())
            assert f"need {need_w}x{need_h}, have 80x18" in msg
            assert "press q to quit" in msg

            # Width ok, height still too small
            await pilot.resize_terminal(need_w, need_h - 1)
            await pilot.pause(0.05)
            assert board_main.display is False
            assert notice.display is True
            assert f"have {need_w}x{need_h - 1}" in str(notice.render())

            # Resize to exact minimum -> board returns immediately
            await pilot.resize_terminal(need_w, need_h)
            await pilot.pause(0.05)
            assert board_main.display is True
            assert notice.display is False

            # Shrink below minimum width -> message returns immediately
            await pilot.resize_terminal(need_w - 1, need_h)
            await pilot.pause(0.05)
            assert board_main.display is False
            assert notice.display is True
            assert f"have {need_w - 1}x{need_h}" in str(notice.render())

    asyncio.run(_run())


def test_tui_small_terminal_card_detail_and_projects_modals(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    det_w, det_h = card_detail_min_size()
    proj_w, proj_h = projects_modal_min_size()

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(120, 32)) as pilot:
            await _wait_for_board(app, pilot)

            # Open CardDetailModal, shrink below its minimum, then restore
            await pilot.press("enter")
            await pilot.pause(0.15)
            assert isinstance(app.screen, CardDetailModal)
            assert app.screen.query_one("#card-dialog", Vertical).display is True
            assert app.screen.query_one("#modal-too-small", Static).display is False

            await pilot.resize_terminal(det_w - 10, det_h - 4)
            await pilot.pause(0.05)
            assert app.screen.query_one("#card-dialog", Vertical).display is False
            notice = app.screen.query_one("#modal-too-small", Static)
            assert notice.display is True
            assert f"need {det_w}x{det_h}, have {det_w - 10}x{det_h - 4}" in str(notice.render())
            assert "press q to close" in str(notice.render())

            await pilot.resize_terminal(det_w, det_h)
            await pilot.pause(0.05)
            assert app.screen.query_one("#card-dialog", Vertical).display is True
            assert notice.display is False

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

            # Restore full size, open ProjectsModal, shrink below its minimum, then restore
            await pilot.resize_terminal(120, 32)
            await pilot.pause(0.05)
            await pilot.press("p")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ProjectsModal)
            assert app.screen.query_one("#projects-dialog", Vertical).display is True

            await pilot.resize_terminal(proj_w - 5, proj_h - 3)
            await pilot.pause(0.05)
            assert app.screen.query_one("#projects-dialog", Vertical).display is False
            p_notice = app.screen.query_one("#modal-too-small", Static)
            assert p_notice.display is True
            assert f"need {proj_w}x{proj_h}, have {proj_w - 5}x{proj_h - 3}" in str(
                p_notice.render()
            )

            await pilot.resize_terminal(proj_w, proj_h)
            await pilot.pause(0.05)
            assert app.screen.query_one("#projects-dialog", Vertical).display is True
            assert p_notice.display is False

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, ProjectsModal)

    asyncio.run(_run())


def test_tui_underway_card_missing_backlog_note_header_dedup_and_close_only(
    stub_home: StubHome,
) -> None:
    snap = json.loads((FIXTURES_DIR / "real_shape_fleet.json").read_text(encoding="utf-8"))
    snap["decisions_open"] = []
    snap["in_flight"] = [
        {
            "id": "tp2604-v1-build",
            "kind": "ship",
            "state": "done",
            "repo": "alpha-service",
            "name": "tp2604-v1-build",
            "doing": "Awaiting local landing",
        }
    ]
    stub_home.configure(
        snapshot_raw=json.dumps(snap),
        tasks_rc=1,
        tasks_stderr='error: "Task \\"tp2604-v1-build\\" not found in this backlog"',
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)

            # Wait for live detail worker to finish applying fallback notice
            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(30):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.05)

            # 1) Calm note without raw error text or escaped quotes
            notice_text = str(notice.render())
            assert notice_text == "No backlog record for this task; showing board data."
            assert not notice.has_class("error")
            assert '\\"' not in notice_text
            assert "Could not load task" not in notice_text

            # 2) Header shows id once when title repeats id
            title_text = str(app.screen.query_one("#card-title", Static).render())
            assert title_text == "tp2604-v1-build"

            # 3) Non-decision Underway card shows only Close (no Answer/Release/Defer/Reconcile)
            action_buttons = [btn.id for btn in app.screen.query("#card-actions Button")]
            assert action_buttons == ["btn-close"]

            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())


def test_tui_card_detail_unexpected_error_preserves_message_and_closed_hold_hides_actions(
    stub_home: StubHome,
) -> None:
    snap = json.loads((FIXTURES_DIR / "real_shape_fleet.json").read_text(encoding="utf-8"))
    snap["decisions_open"] = [
        {
            "id": "call-alpha-1",
            "key": "call-alpha-1",
            "verb": "decide",
            "summary": "Confirm alpha rollout window",
            "question": "Ship tonight?",
            "owner": "(main)",
        }
    ]
    stub_home.configure(
        snapshot_raw=json.dumps(snap),
        tasks_rc=1,
        tasks_stderr="database lock timeout",
        open_hold_ids=[],
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)

            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(30):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.05)

            # Unexpected error keeps real error text and error styling
            notice_text = str(notice.render())
            assert notice.has_class("error")
            assert "database lock timeout" in notice_text

            # When hold is no longer open, decision buttons are hidden and only Close stays visible
            visible_buttons = [
                btn.id for btn in app.screen.query("#card-actions Button") if btn.display
            ]
            assert visible_buttons == ["btn-close"]

            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())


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
            await _wait_for_board(app, pilot)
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


def test_tui_unified_answer_releases_in_flight_work_and_closes_decision_only(
    stub_home: StubHome,
) -> None:
    """Regression: answering an in-flight/live work item releases it; decision-only closes it."""
    # Case 1: in_flight work item (tp2604-infra-dev) -> Answer & Resume Work -> release mode
    snap = json.loads((FIXTURES_DIR / "active_fleet.json").read_text(encoding="utf-8"))
    snap["decisions_open"] = [
        {
            "id": "tp2604-infra-dev",
            "title": "TP-2604: Provision dev infrastructure",
            "question": "Approve dev cluster sizing?",
            "hold_bucket": "live",
        }
    ]
    stub_home.configure(
        snapshot_raw=json.dumps(snap),
        task_detail_fixture="real_task_show_tp2604.toon",
        open_hold_ids=["tp2604-infra-dev"],
    )
    config = resolve_home(str(stub_home.root))

    async def _run_in_flight() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)

            for _ in range(30):
                btn = app.screen.query_one("#btn-answer", Button)
                if not btn.disabled:
                    break
                await pilot.pause(0.05)

            # Only one Answer button exists (no separate #btn-release)
            action_ids = [b.id for b in app.screen.query("#card-actions Button")]
            assert "btn-release" not in action_ids
            assert "btn-answer" in action_ids
            assert "btn-defer" in action_ids
            assert "btn-close" in action_ids

            btn = app.screen.query_one("#btn-answer", Button)
            assert "Resume Work" in str(btn.label)

            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "release"
            ta = app.screen.query_one("#decision-textarea", TextArea)
            ta.load_text("Approved for dev rollout")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await _wait_for_board(app, pilot)

    asyncio.run(_run_in_flight())

    in_flight_calls = [
        c
        for c in stub_home.read_calls()
        if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "answers"
    ]
    assert len(in_flight_calls) == 1
    assert in_flight_calls[0]["stdin"] == "tp2604-infra-dev\tApproved for dev rollout\t\trelease\n"

    # Case 2: open task with state/<id>.meta live worker record -> also releases
    stub_home.clear_calls()
    meta_file = stub_home.root / "state" / "call-design-1.meta"
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    meta_file.write_text("worker=live\n", encoding="utf-8")
    stub_home.configure(
        snapshot_raw=None,
        snapshot_fixture="active_fleet.json",
        task_detail_fixture="task_detail_call.toon",
        open_hold_ids=["call-design-1"],
    )

    async def _run_meta_worker() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            assert "Resume Work" in str(app.screen.query_one("#btn-answer", Button).label)
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "release"
            app.screen.query_one("#decision-textarea", TextArea).load_text("Continue build")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await _wait_for_board(app, pilot)

    asyncio.run(_run_meta_worker())
    meta_calls = [
        c
        for c in stub_home.read_calls()
        if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "answers"
    ]
    assert len(meta_calls) == 1
    assert meta_calls[0]["stdin"] == "call-design-1\tContinue build\t\trelease\n"

    # Case 3: decision-only task (no .meta, state=open) -> Answer & Close -> done mode
    meta_file.unlink()
    stub_home.clear_calls()

    async def _run_decision_only() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await _wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            assert "Close" in str(app.screen.query_one("#btn-answer", Button).label)
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "answer"
            app.screen.query_one("#decision-textarea", TextArea).load_text("Option A: Textual")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await _wait_for_board(app, pilot)

    asyncio.run(_run_decision_only())
    close_calls = [
        c
        for c in stub_home.read_calls()
        if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "answers"
    ]
    assert len(close_calls) == 1
    assert close_calls[0]["stdin"] == "call-design-1\tOption A: Textual\t\tdone\n"
