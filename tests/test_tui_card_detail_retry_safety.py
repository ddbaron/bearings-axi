"""Headless Textual tests for card detail retry and query failure handling."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from textual.widgets import Button, Static

import bearings_axi.tui.modals.card_detail as card_detail_module
from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.modals import CardDetailModal

from .conftest import FIXTURES_DIR, StubHome
from .tui_helpers import wait_for_board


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


def test_tui_binding_error_with_markup_path_renders_literally(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    error_text = "Required Firstmate script not found: /tmp/[/]/[bold]/fm/bin/fm-captain-hold.sh"

    def _fail_binding(*args, **kwargs):
        raise OSError(error_text)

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
            assert error_text in str(notice.render())
            hint = app.screen.query_one("#reconcile-hint", Static)
            assert hint.has_class("visible")
            hint_text = str(hint.render())
            assert error_text in hint_text
            assert "Reconcile binding unavailable" in hint_text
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
