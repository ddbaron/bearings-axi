"""Headless Textual tests for the decision modal."""

from __future__ import annotations

import asyncio
import threading

import pytest
from textual.containers import Vertical
from textual.widgets import Button, Input, Static, TextArea

import bearings_axi.tui.modals.decision as decision_module
from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.layout import decision_modal_min_size
from bearings_axi.tui.modals import CardDetailModal, DecisionModal

from .conftest import StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def test_tui_defer_and_reconcile_flows(stub_home: StubHome) -> None:
    stub_home.configure(reconcile_bound=True)
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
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
            assert str(app.screen.query_one("#submit-decision", Button).label) == "Submit"
            assert str(app.screen.query_one("#cancel-decision", Button).label) == "Cancel [Esc]"
            app.screen.query_one("#defer-until", Input).value = "2026-12-31"
            await pilot.click("#submit-decision")
            await pilot.pause(0.2)
            await wait_for_board(app, pilot)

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
            await wait_for_board(app, pilot)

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


def test_tui_small_terminal_decision_modal_and_resize_recovery(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    need_w, need_h = decision_modal_min_size()

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 28)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)

            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            dialog = app.screen.query_one("#decision-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            assert dialog.display is False
            assert dialog.disabled is True
            assert app.screen.focused is None
            assert notice.display is True
            assert f"need {need_w}x{need_h}, have 140x28" in str(notice.render())
            assert "press q to close" in str(notice.render())
            for key in ("h", "l", "left", "right"):
                await pilot.press(key)
                await pilot.pause(0.02)
                assert app.screen.focused is None
                assert isinstance(app.screen, DecisionModal)

            await pilot.resize_terminal(need_w, need_h)
            await pilot.pause(0.1)
            assert dialog.display is True
            assert dialog.disabled is False
            assert notice.display is False
            focused = app.screen.focused
            assert focused is not None
            assert dialog in focused.ancestors_with_self
            assert_widget_visible(dialog)
            assert app.screen.query_one("#decision-textarea", TextArea).region.height >= 8
            for selector in (
                "#decision-note",
                "#decision-textarea",
                "#submit-decision",
                "#cancel-decision",
            ):
                child = app.screen.query_one(selector)
                assert_widget_visible(child)
                assert_inside(dialog, child)

            await pilot.resize_terminal(need_w - 1, need_h - 1)
            await pilot.pause(0.05)
            assert dialog.display is False
            assert dialog.disabled is True
            assert notice.display is True

            await pilot.press("q")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, DecisionModal)

    asyncio.run(_run())


def test_tui_decision_submit_runs_off_event_loop(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    started = threading.Event()
    release = threading.Event()
    original_submit = decision_module.submit_answer

    def _slow_submit(*args, **kwargs):
        started.set()
        release.wait(timeout=2.0)
        return original_submit(*args, **kwargs)

    monkeypatch.setattr(decision_module, "submit_answer", _slow_submit)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            app.screen.query_one("#decision-textarea", TextArea).load_text("Option A: Textual")
            started_at = asyncio.get_running_loop().time()
            try:
                await pilot.click("#submit-decision")
                elapsed = asyncio.get_running_loop().time() - started_at
                assert elapsed < 0.5
                await pilot.pause(0.05)
                assert isinstance(app.screen, DecisionModal)
                assert app.screen.query_one("#submit-decision", Button).disabled
                assert app.screen.query_one("#cancel-decision", Button).disabled
                for _ in range(40):
                    if started.is_set():
                        break
                    await pilot.pause(0.02)
                assert started.is_set()
                await pilot.press("escape")
                await pilot.pause(0.05)
                assert isinstance(app.screen, DecisionModal)
                await pilot.press("q")
                await pilot.pause(0.05)
                assert isinstance(app.screen, DecisionModal)
            finally:
                release.set()
            for _ in range(100):
                if not isinstance(app.screen, DecisionModal):
                    break
                await pilot.pause(0.02)
            assert not isinstance(app.screen, DecisionModal)
            await pilot.pause(0.2)
            await wait_for_board(app, pilot)
            hold_calls = [
                c
                for c in stub_home.read_calls()
                if c["script"] == "fm-captain-hold.sh" and c["argv"][0] == "answers"
            ]
            assert len(hold_calls) == 1
            assert "Option A: Textual" in str(hold_calls[0]["stdin"])

    asyncio.run(_run())


def test_tui_decision_modal_keeps_focus_when_board_too_small(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            textarea = app.screen.query_one("#decision-textarea", TextArea)
            assert app.screen.focused is textarea

            await pilot.resize_terminal(90, 40)
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            assert app.screen.focused is textarea
            assert textarea.has_focus

            await pilot.resize_terminal(140, 40)
            await pilot.pause(0.05)
            assert app.screen.focused is textarea

    asyncio.run(_run())


def test_tui_decision_submit_unexpected_error_resets_form(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))

    def _fail_submit(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(decision_module, "submit_answer", _fail_submit)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.2)
            for _ in range(30):
                if not app.screen.query_one("#btn-answer", Button).disabled:
                    break
                await pilot.pause(0.05)
            await pilot.press("a")
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            app.screen.query_one("#decision-textarea", TextArea).load_text("Option A: Textual")
            await pilot.click("#submit-decision")
            error = app.screen.query_one("#decision-error", Static)
            for _ in range(50):
                if "disk full" in str(error.render()):
                    break
                await pilot.pause(0.02)
            assert "disk full" in str(error.render())
            assert isinstance(app.screen, DecisionModal)
            assert not app.screen.query_one("#submit-decision", Button).disabled
            assert not app.screen.query_one("#cancel-decision", Button).disabled
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert not isinstance(app.screen, DecisionModal)

    asyncio.run(_run())


def test_tui_decision_modal_title_escapes_markup(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            app.push_screen(DecisionModal(config, "task[/] [bold]id", "reconcile"))
            await pilot.pause(0.1)
            assert isinstance(app.screen, DecisionModal)
            title = list(app.screen.query("#decision-dialog Static"))[0]
            assert "Request Reconcile: task[/] [bold]id" in str(title.render())

    asyncio.run(_run())
