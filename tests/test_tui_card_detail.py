"""Headless Textual tests for the card detail modal and Answer flows."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Button, Static, TextArea

import bearings_axi.tui.modals.card_detail as card_detail_module
from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import card_detail_min_size
from bearings_axi.tui.modals import CardDetailModal, DecisionModal, ScoutReportModal

from .conftest import FIXTURES_DIR, StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def test_tui_open_card_preview_report_and_submit_answer(stub_home: StubHome) -> None:
    stub_home.configure(reconcile_bound=True)
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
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
            assert str(app.screen.query_one("#btn-answer", Button).label) == "Answer & Close [a]"
            assert str(app.screen.query_one("#btn-defer", Button).label) == "Defer [d]"
            assert (
                str(app.screen.query_one("#btn-reconcile", Button).label) == "Request Reconcile [c]"
            )
            assert str(app.screen.query_one("#btn-report", Button).label) == "View Report [v]"
            assert str(app.screen.query_one("#btn-close", Button).label) == "Close [q/Esc]"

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
            await wait_for_board(app, pilot)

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


def test_tui_card_detail_dismiss_ignores_late_live_detail_callback(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    captured: list[tuple[object, tuple[object, ...], dict[str, object]]] = []
    original_call = BearingsApp.call_from_thread

    def _capture(self, callback, *args, **kwargs):
        if isinstance(getattr(callback, "__self__", None), CardDetailModal):
            captured.append((callback, args, kwargs))
            return None
        return original_call(self, callback, *args, **kwargs)

    monkeypatch.setattr(BearingsApp, "call_from_thread", _capture)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(30):
                if captured:
                    break
                await pilot.pause(0.05)
            assert len(captured) == 1

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

            callback, args, kwargs = captured[0]
            assert callable(callback)
            callback(*args, **kwargs)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


def test_tui_card_detail_dismiss_during_slow_live_load(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    original_fetch = card_detail_module.fetch_task_detail

    def _slow_fetch(*args, **kwargs):
        time.sleep(0.3)
        return original_fetch(*args, **kwargs)

    monkeypatch.setattr(card_detail_module, "fetch_task_detail", _slow_fetch)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.05)
            assert isinstance(app.screen, CardDetailModal)
            await pilot.press("q")
            await pilot.pause(0.45)
            assert not isinstance(app.screen, CardDetailModal)
            await pilot.press("r")
            await wait_for_board(app, pilot)

    asyncio.run(_run())


def test_tui_card_detail_dismissed_worker_skips_followup_queries(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    started = threading.Event()
    release = threading.Event()
    followup = threading.Event()

    def _blocked_fetch(*args, **kwargs):
        started.set()
        release.wait(timeout=2.0)
        return None

    original_check_hold_open = card_detail_module.check_hold_open

    def _track_check_hold_open(*args, **kwargs):
        followup.set()
        return original_check_hold_open(*args, **kwargs)

    monkeypatch.setattr(card_detail_module, "fetch_task_detail", _blocked_fetch)
    monkeypatch.setattr(card_detail_module, "check_hold_open", _track_check_hold_open)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.05)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(40):
                if started.is_set():
                    break
                await pilot.pause(0.05)
            assert started.is_set()
            stub_home.clear_calls()
            try:
                await pilot.press("q")
                await pilot.pause(0.1)
                assert not isinstance(app.screen, CardDetailModal)
            finally:
                release.set()
            deadline = asyncio.get_running_loop().time() + 0.5
            while not followup.is_set() and asyncio.get_running_loop().time() < deadline:
                await pilot.pause(0.02)
            assert not followup.is_set()
            hold_calls = [c for c in stub_home.read_calls() if c["script"] == "fm-captain-hold.sh"]
            assert hold_calls == []

    asyncio.run(_run())


def test_tui_card_detail_unexpected_detail_error_shows_notice(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))

    def _boom_fetch(*args, **kwargs):
        raise PermissionError("script permission denied")

    def _boom_hold(*args, **kwargs):
        raise PermissionError("hold permission denied")

    monkeypatch.setattr(card_detail_module, "fetch_task_detail", _boom_fetch)
    monkeypatch.setattr(card_detail_module, "check_hold_open", _boom_hold)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(50):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.02)
            assert notice.has_class("visible")
            assert notice.has_class("error")
            assert "script permission denied" in str(notice.render())
            visible_buttons = [
                btn.id for btn in app.screen.query("#card-actions Button") if btn.display
            ]
            assert visible_buttons == ["btn-report", "btn-close"]
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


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


def test_tui_card_detail_decision_buttons_hidden_until_hold_confirmed(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    started = threading.Event()
    release = threading.Event()
    original_check_hold_open = card_detail_module.check_hold_open

    def _blocked_check_hold_open(*args, **kwargs):
        started.set()
        release.wait(timeout=2.0)
        return original_check_hold_open(*args, **kwargs)

    monkeypatch.setattr(card_detail_module, "check_hold_open", _blocked_check_hold_open)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(60):
                if started.is_set():
                    break
                await pilot.pause(0.02)
            assert started.is_set()
            try:
                for bid in ("#btn-answer", "#btn-defer", "#btn-reconcile"):
                    assert app.screen.query_one(bid, Button).display is False
                await pilot.press("a")
                await pilot.pause(0.05)
                assert isinstance(app.screen, CardDetailModal)
            finally:
                release.set()
            for _ in range(60):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.02)
            assert app.screen.query_one("#btn-answer", Button).display is True
            assert app.screen.query_one("#btn-defer", Button).display is True
            assert app.screen.query_one("#btn-reconcile", Button).display is True
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


def test_tui_unavailable_live_state_blocks_answer_but_allows_defer(
    stub_home: StubHome,
) -> None:
    stub_home.configure(
        tasks_rc=1,
        tasks_stderr="timed out waiting for backlog",
        open_hold_ids=["call-design-1"],
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            answer = app.screen.query_one("#btn-answer", Button)
            for _ in range(60):
                if answer.display:
                    break
                await pilot.pause(0.02)
            assert answer.display is True
            assert answer.disabled is True
            assert str(answer.label) == "Answer unavailable [a]"
            defer = app.screen.query_one("#btn-defer", Button)
            assert defer.display is True
            assert defer.disabled is False
            hint = app.screen.query_one("#reconcile-hint", Static)
            assert hint.has_class("visible")
            assert str(hint.render()) == "Live state unavailable - press r to retry"
            assert app.screen.query_one("#card-notice", Static).has_class("error")

            await pilot.press("a")
            await pilot.pause(0.05)
            assert isinstance(app.screen, CardDetailModal)
            await pilot.press("d")
            await pilot.pause(0.05)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "defer"

    asyncio.run(_run())


def test_tui_live_state_retry_with_r_reloads_detail(stub_home: StubHome) -> None:
    stub_home.configure(
        tasks_rc=1,
        tasks_stderr="timed out waiting for backlog",
        open_hold_ids=["call-design-1"],
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            answer = app.screen.query_one("#btn-answer", Button)
            for _ in range(60):
                if answer.display:
                    break
                await pilot.pause(0.02)
            assert answer.disabled is True
            assert str(answer.label) == "Answer unavailable [a]"

            stub_home.configure(tasks_rc=0, task_detail_fixture="sample_task_detail.toon")
            await pilot.press("r")
            await pilot.pause(0.05)
            for _ in range(60):
                if not answer.disabled:
                    break
                await pilot.pause(0.02)
            assert not answer.disabled
            assert str(answer.label) == "Answer & Close [a]"
            assert not app.screen.query_one("#card-notice", Static).has_class("visible")
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "answer"

    asyncio.run(_run())


def test_tui_card_detail_retry_is_single_flight(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    started = threading.Event()
    release = threading.Event()
    fetch_calls: list[int] = []
    original_fetch = card_detail_module.fetch_task_detail

    def _blocked_first_fetch(*args, **kwargs):
        fetch_calls.append(1)
        if len(fetch_calls) == 1:
            started.set()
            release.wait(timeout=2.0)
        return original_fetch(*args, **kwargs)

    monkeypatch.setattr(card_detail_module, "fetch_task_detail", _blocked_first_fetch)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.05)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(50):
                if started.is_set():
                    break
                await pilot.pause(0.02)
            assert started.is_set()
            assert len(fetch_calls) == 1
            try:
                await pilot.press("r")
                await pilot.pause(0.02)
                await pilot.press("r")
                await pilot.pause(0.1)
                assert len(fetch_calls) == 1
            finally:
                release.set()
            answer = app.screen.query_one("#btn-answer", Button)
            for _ in range(80):
                if not answer.disabled:
                    break
                await pilot.pause(0.02)
            assert not answer.disabled
            await pilot.press("r")
            await pilot.pause(0.05)
            for _ in range(80):
                if (
                    len(fetch_calls) == 2
                    and not app.screen.query_one("#btn-answer", Button).disabled
                ):
                    break
                await pilot.pause(0.02)
            assert len(fetch_calls) == 2
            assert isinstance(app.screen, CardDetailModal)
            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())


def test_tui_hold_query_failure_surfaces_error(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))

    def _fail_hold(*args, **kwargs):
        raise OSError("hold query timed out")

    monkeypatch.setattr(card_detail_module, "check_hold_open", _fail_hold)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(60):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.02)
            assert notice.has_class("error")
            notice_text = str(notice.render())
            assert "Hold state unavailable" in notice_text
            assert "hold query timed out" in notice_text
            assert "press r to retry" in notice_text
            visible_buttons = [
                btn.id for btn in app.screen.query("#card-actions Button") if btn.display
            ]
            assert "btn-answer" not in visible_buttons
            assert "btn-defer" not in visible_buttons
            assert "btn-reconcile" not in visible_buttons
            assert "btn-close" in visible_buttons
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


def test_tui_binding_query_failure_surfaces_error_hint(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))

    def _fail_binding(*args, **kwargs):
        raise OSError("binding query timed out")

    monkeypatch.setattr(card_detail_module, "check_binding", _fail_binding)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(60):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.02)
            assert notice.has_class("error")
            assert "Reconcile binding unavailable" in str(notice.render())
            assert "binding query timed out" in str(notice.render())
            hint = app.screen.query_one("#reconcile-hint", Static)
            assert hint.has_class("visible")
            hint_text = str(hint.render())
            assert "Reconcile binding unavailable" in hint_text
            assert "bind once" not in hint_text
            answer = app.screen.query_one("#btn-answer", Button)
            assert answer.display is True
            assert answer.disabled is False
            reconcile = app.screen.query_one("#btn-reconcile", Button)
            assert reconcile.display is True
            assert reconcile.disabled is True
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

    asyncio.run(_run())


def test_tui_card_detail_retry_works_for_non_decision_card(stub_home: StubHome) -> None:
    snap = json.loads((FIXTURES_DIR / "active_fleet.json").read_text(encoding="utf-8"))
    snap["decisions_open"] = []
    snap["contributions"]["captain"] = []
    stub_home.configure(snapshot_raw=json.dumps(snap))
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            body = app.screen.query_one("#card-body", Static)
            for _ in range(40):
                if "State:" in str(body.render()):
                    break
                await pilot.pause(0.02)
            assert "State:" in str(body.render())
            stub_home.clear_calls()

            await pilot.press("r")
            await pilot.pause(0.05)
            for _ in range(60):
                if any(
                    call["script"] == "fm-tasks-axi.sh"
                    and call["argv"][:2] == ["show", "bearings-axi-v1"]
                    for call in stub_home.read_calls()
                ):
                    break
                await pilot.pause(0.02)
            assert any(
                call["script"] == "fm-tasks-axi.sh"
                and call["argv"][:2] == ["show", "bearings-axi-v1"]
                for call in stub_home.read_calls()
            )
            assert isinstance(app.screen, CardDetailModal)
            assert "State:" in str(body.render())
            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, CardDetailModal)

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
        async with app.run_test(size=(120, 32)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)

            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)

            title_text = str(app.screen.query_one("#card-title", Static).render())
            assert "\u2014" not in title_text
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
            await wait_for_board(app, pilot)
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
            await wait_for_board(app, pilot)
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
            await wait_for_board(app, pilot)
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
            assert str(btn.label) == "Answer & Resume Work [a]"

            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "release"
            ta = app.screen.query_one("#decision-textarea", TextArea)
            ta.load_text("Approved for dev rollout")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await wait_for_board(app, pilot)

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
        task_detail_fixture="sample_task_detail.toon",
        open_hold_ids=["call-design-1"],
    )

    async def _run_meta_worker() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            assert not app.screen.query_one("#btn-answer", Button).disabled
            notice = app.screen.query_one("#card-notice", Static)
            assert not notice.has_class("visible")
            body_text = str(app.screen.query_one("#card-body", Static).render())
            assert "State: open" in body_text
            assert "Hold reason:" in body_text
            assert "Captain hold set: 2026-12-19T10:00:00Z" in body_text
            assert (
                "Captain hold set: 2026-12-19T10:00:00Z\nCaptain hold origin: bearings-axi-design"
            ) in body_text
            assert 'Hold until: ""' not in body_text
            assert "Blocked:" not in body_text
            assert "Deps:" not in body_text
            assert "Links: https://github.com/ddbaron/bearings-axi" in body_text
            assert (
                str(app.screen.query_one("#btn-answer", Button).label) == "Answer & Resume Work [a]"
            )
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "release"
            app.screen.query_one("#decision-textarea", TextArea).load_text("Continue build")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await wait_for_board(app, pilot)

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
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            assert not app.screen.query_one("#btn-answer", Button).disabled
            notice = app.screen.query_one("#card-notice", Static)
            assert not notice.has_class("visible")
            body_text = str(app.screen.query_one("#card-body", Static).render())
            assert "State: open" in body_text
            assert "Hold reason:" in body_text
            assert "Please pick Option A or Option B." in body_text
            assert 'Hold until: ""' not in body_text
            assert "Blocked:" not in body_text
            assert "Deps:" not in body_text
            assert "Links: https://github.com/ddbaron/bearings-axi" in body_text
            assert str(app.screen.query_one("#btn-answer", Button).label) == "Answer & Close [a]"
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen._mode == "answer"
            app.screen.query_one("#decision-textarea", TextArea).load_text("Option A: Textual")
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await wait_for_board(app, pilot)

    asyncio.run(_run_decision_only())
    close_calls = [
        c
        for c in stub_home.read_calls()
        if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "answers"
    ]
    assert len(close_calls) == 1
    assert close_calls[0]["stdin"] == "call-design-1\tOption A: Textual\t\tdone\n"
