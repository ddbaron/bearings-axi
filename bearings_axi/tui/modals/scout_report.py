"""Read-only bounded scout report preview modal."""

from __future__ import annotations

from rich.markup import escape as _escape
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from ..layout import (
    format_too_small_message,
    is_below_min_size,
    scout_report_min_size,
)
from .helpers import _guard_check_action, _hide_dialog, _plain_label, _show_dialog


class ScoutReportModal(ModalScreen[None]):
    """Read-only bounded preview of a linked scout report."""

    BINDINGS = [
        Binding("escape", "dismiss_modal", "Close"),
        Binding("q", "dismiss_modal", "Close", show=False),
        Binding("j", "scroll_down", "Down", show=False),
        Binding("k", "scroll_up", "Up", show=False),
        Binding("down", "scroll_down", "Down", show=False),
        Binding("up", "scroll_up", "Up", show=False),
        Binding("g", "scroll_top", "Top", show=False),
        Binding("G", "scroll_bottom", "Bottom", show=False),
    ]

    _DISMISS_ACTIONS = frozenset({"dismiss_modal"})

    DEFAULT_CSS = """
    ScoutReportModal {
        align: center middle;
    }
    #report-dialog {
        width: 90%;
        height: 85%;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #report-scroll {
        height: 1fr;
        border: solid $panel;
        padding: 1;
        margin: 1 0;
    }
    #modal-too-small {
        display: none;
        width: 100%;
        height: 100%;
        content-align: center middle;
        text-align: center;
        background: $surface;
        padding: 1 2;
    }
    """

    def __init__(self, title: str, content: str, truncated: bool) -> None:
        super().__init__()
        self._title = title
        self._content = content
        self._truncated = truncated
        self._last_focus = None
        self._guard_active = False

    def compose(self) -> ComposeResult:
        with Vertical(id="report-dialog"):
            header = f"[bold]Scout Report: {_escape(self._title)}[/bold]"
            if self._truncated:
                header += "  [yellow](truncated at 256 KiB)[/yellow]"
            yield Static(header)
            with VerticalScroll(id="report-scroll"):
                yield Static(self._content, markup=False)
            yield Button(_plain_label("Close [q/Esc]"), id="close-report", variant="primary")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return _guard_check_action(self._guard_active, action, self._DISMISS_ACTIONS)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = scout_report_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._guard_active = too_small
        dialog = self.query_one("#report-dialog", Vertical)
        notice = self.query_one("#modal-too-small", Static)
        if too_small:
            if dialog.display:
                self._last_focus = _hide_dialog(dialog)
            notice.update(format_too_small_message(min_size, width, height, action="close"))
            notice.display = True
        else:
            was_hidden = not dialog.display
            notice.display = False
            if was_hidden:
                _show_dialog(dialog, self._last_focus)
                self._last_focus = None
            else:
                dialog.disabled = False
                dialog.display = True

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-report":
            self.dismiss(None)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)

    def action_scroll_down(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_up(animate=False)

    def action_scroll_top(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_home(animate=False)

    def action_scroll_bottom(self) -> None:
        self.query_one("#report-scroll", VerticalScroll).scroll_end(animate=False)
