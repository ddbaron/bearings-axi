"""Headless Textual tests for live detail loading, hold checks, and retries."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from textual.widgets import Button, Static

import bearings_axi.tui.modals.card_detail as card_detail_module
from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.modals import CardDetailModal, DecisionModal

from .conftest import StubHome
from .tui_helpers import wait_for_board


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
