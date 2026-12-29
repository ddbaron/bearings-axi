"""Headless Textual tests for project descriptions in the card detail modal."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Static

import bearings_axi.tui.modals.card_detail as card_detail_module
from bearings_axi.firstmate import resolve_home
from bearings_axi.tui.app import BearingsApp
from bearings_axi.tui.modals import CardDetailModal

from .conftest import FIXTURES_DIR, StubHome
from .tui_helpers import assert_inside, assert_widget_visible, wait_for_board


def _write_projects(stub_home: StubHome, description: str) -> None:
    (stub_home.data_dir / "projects.md").write_text(
        "# Registered Projects\n\n"
        f"- bearings-axi [no-mistakes +yolo] - {description} (added 2026-12-20)\n",
        encoding="utf-8",
    )


def test_tui_card_detail_description_in_initial_loading_and_live_detail(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    description = (
        "Long invented [bold]plain[/bold] project description that keeps its literal "
        "brackets and runs on for several hundred characters so wrapping is exercised "
        + ("word " * 40)
        + "END_MARKER"
    )
    _write_projects(stub_home, description)
    config = resolve_home(str(stub_home.root))
    started = threading.Event()
    release = threading.Event()
    original_fetch = card_detail_module.fetch_task_detail

    def _blocked_fetch(*args, **kwargs):
        started.set()
        release.wait(timeout=2.0)
        return original_fetch(*args, **kwargs)

    monkeypatch.setattr(card_detail_module, "fetch_task_detail", _blocked_fetch)

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardDetailModal)
            try:
                for _ in range(40):
                    if started.is_set():
                        break
                    await pilot.pause(0.02)
                assert started.is_set()

                desc_widget = app.screen.query_one("#project-description", Static)
                assert desc_widget.display is True
                assert desc_widget.content == description
                assert "[bold]" in str(desc_widget.render())
                assert "Loading task details..." in str(
                    app.screen.query_one("#card-body", Static).render()
                )
            finally:
                release.set()

            for _ in range(60):
                if app.screen._detail is not None:
                    break
                await pilot.pause(0.02)
            assert app.screen._detail is not None
            assert desc_widget.display is True
            assert desc_widget.content == description
            assert "[bold]" in str(desc_widget.render())
            body = str(app.screen.query_one("#card-body", Static).render())
            assert "State: open" in body
            assert "END_MARKER" in str(desc_widget.render())

            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())


def test_tui_card_detail_description_in_snapshot_fallback(stub_home: StubHome) -> None:
    description = "Invented fallback description with [literal] brackets"
    _write_projects(stub_home, description)
    snapshot = json.loads((FIXTURES_DIR / "active_fleet.json").read_text(encoding="utf-8"))
    snapshot["decisions_open"][0]["repo"] = "bearings-axi"
    stub_home.configure(
        snapshot_raw=json.dumps(snapshot),
        tasks_rc=1,
        tasks_stderr="task not found in this backlog",
    )
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.15)
            assert isinstance(app.screen, CardDetailModal)
            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(40):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.02)
            assert notice.has_class("visible")

            desc_widget = app.screen.query_one("#project-description", Static)
            assert desc_widget.display is True
            assert desc_widget.content == description
            assert "[literal]" in str(desc_widget.render())
            body = str(app.screen.query_one("#card-body", Static).render())
            assert "Question:" in body
            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())


def test_tui_card_detail_long_description_scrolls_without_displacing_actions(
    stub_home: StubHome,
) -> None:
    description = (
        "Long invented project description " + ("lorem ipsum dolor sit amet " * 50) + "END_MARKER"
    )
    _write_projects(stub_home, description)
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(120, 32)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("enter")
            await pilot.pause(0.15)
            assert isinstance(app.screen, CardDetailModal)
            for _ in range(60):
                if app.screen._detail is not None:
                    break
                await pilot.pause(0.02)
            assert app.screen._detail is not None

            dialog = app.screen.query_one("#card-dialog", Vertical)
            notice = app.screen.query_one("#modal-too-small", Static)
            assert dialog.display is True
            assert notice.display is False
            desc_widget = app.screen.query_one("#project-description", Static)
            assert desc_widget.display is True
            assert desc_widget.content == description
            assert "END_MARKER" in str(desc_widget.render())
            scroll = app.screen.query_one("#card-scroll", VerticalScroll)
            assert scroll.max_scroll_y > 0
            await pilot.press("G")
            await pilot.pause(0.05)
            assert scroll.scroll_y > 0
            await pilot.press("g")
            await pilot.pause(0.05)
            assert scroll.scroll_y == 0

            for selector in (
                "#card-title",
                "#card-meta",
                "#project-description",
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

    asyncio.run(_run())


@pytest.mark.parametrize(
    ("projects_text", "repo", "expected_name"),
    [
        ("# Registered Projects\n\n- nodesc [no-mistakes]\n", "nodesc", "nodesc"),
        (None, "mystery-repo", "mystery-repo"),
        (None, None, "Unassigned"),
    ],
)
def test_tui_card_detail_hides_description_when_unavailable(
    stub_home: StubHome,
    projects_text: str | None,
    repo: str | None,
    expected_name: str,
) -> None:
    if projects_text is not None:
        (stub_home.data_dir / "projects.md").write_text(projects_text, encoding="utf-8")
    card: dict[str, object] = {
        "id": "case-1",
        "kind": "ship",
        "state": "working",
        "name": "Invented case",
    }
    if repo is not None:
        card["repo"] = repo
    snapshot = json.loads((FIXTURES_DIR / "active_fleet.json").read_text(encoding="utf-8"))
    snapshot["decisions_open"] = []
    snapshot["contributions"]["captain"] = []
    snapshot["in_flight"] = [card]
    snapshot["gates"] = []
    snapshot["landed"] = []
    stub_home.configure(snapshot_raw=json.dumps(snapshot), tasks_rc=1, tasks_stderr="missing")
    config = resolve_home(str(stub_home.root))

    async def _run() -> None:
        app = BearingsApp(config, refresh_seconds=0)
        async with app.run_test(size=(140, 40)) as pilot:
            await wait_for_board(app, pilot)
            await pilot.press("l")
            await pilot.pause(0.05)
            await pilot.press("enter")
            await pilot.pause(0.15)
            assert isinstance(app.screen, CardDetailModal)
            notice = app.screen.query_one("#card-notice", Static)
            for _ in range(40):
                if notice.has_class("visible"):
                    break
                await pilot.pause(0.02)
            desc_widget = app.screen.query_one("#project-description", Static)
            assert desc_widget.display is False
            assert desc_widget.content == ""
            meta = str(app.screen.query_one("#card-meta", Static).render())
            assert f"Project: {expected_name}" in meta
            await pilot.press("q")
            await pilot.pause(0.1)

    asyncio.run(_run())
