"""Shared async helpers for headless Textual TUI tests."""

from __future__ import annotations

import asyncio

from bearings_axi.tui.app import BearingsApp


async def wait_for_board(app: BearingsApp, pilot, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while app._last_good_board is None or app._refresh_in_flight:
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("Timed out waiting for board refresh")
        await pilot.pause(0.05)
