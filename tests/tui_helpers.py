"""Shared async helpers for headless Textual TUI tests."""

from __future__ import annotations

import asyncio

from textual.widget import Widget

from bearings_axi.tui.app import BearingsApp


async def wait_for_board(app: BearingsApp, pilot, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while app._last_good_board is None or app._refresh_in_flight:
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("Timed out waiting for board refresh")
        await pilot.pause(0.05)


def assert_widget_visible(
    widget: Widget,
    *,
    min_width: int = 1,
    min_height: int = 1,
) -> None:
    assert widget.display, widget
    region = widget.region
    assert region.width >= min_width, (widget, region)
    assert region.height >= min_height, (widget, region)
    screen = widget.screen
    assert region.x >= 0 and region.y >= 0, (widget, region)
    assert region.right <= screen.size.width, (widget, region, screen.size)
    assert region.bottom <= screen.size.height, (widget, region, screen.size)


def assert_inside(container: Widget, child: Widget) -> None:
    assert container.region.contains_region(child.region), (
        container,
        container.region,
        child,
        child.region,
    )
