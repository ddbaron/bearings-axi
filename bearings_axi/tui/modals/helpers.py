"""Shared helpers for bearings-axi modal screens."""

from __future__ import annotations

from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button


def _plain_label(text: str) -> Content:
    return Content.from_text(text, markup=False)


def _screen_is_attached(screen: ModalScreen[object]) -> bool:
    return not (screen._closing or screen._closed or screen._pruning) and screen.is_attached


def _move_button_focus(screen: ModalScreen[object], container_id: str, delta: int) -> None:
    """Move focus between visible, enabled Button widgets inside container_id."""
    buttons = [
        btn
        for btn in screen.query_one(f"#{container_id}").query(Button)
        if not btn.disabled and btn.display
    ]
    if not buttons:
        return
    focused = screen.focused
    if isinstance(focused, Button) and focused in buttons:
        idx = buttons.index(focused)
        buttons[(idx + delta) % len(buttons)].focus()
    else:
        buttons[0 if delta >= 0 else -1].focus()


def _format_card_header(task_id: str, title: str | None) -> str:
    """Format the card detail header without duplicating task_id as title."""
    clean_title = (title or "").strip()
    if not clean_title or clean_title == task_id:
        return task_id
    return f"{task_id}: {clean_title}"


def _is_missing_task_error(message: str) -> bool:
    """Return True when a live task detail error indicates a missing backlog row."""
    lower = message.lower()
    if "script not found" in lower:
        return False
    return (
        "not found in this backlog" in lower
        or "task not found" in lower
        or "no such task" in lower
        or ("could not load task" in lower and "not found" in lower)
    )
