"""Read-only modal screens for the Recurring jobs list and job detail panel."""

from __future__ import annotations

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, ListItem, ListView, Static

from ..contracts import HomeConfig
from ..recurring import (
    RecurringJob,
    RecurringLoadResult,
    load_recurring_jobs,
    read_recurring_report,
)
from .layout import (
    format_too_small_message,
    is_below_min_size,
    recurring_detail_min_size,
    recurring_modal_min_size,
)
from .modals.helpers import _guard_check_action, _hide_dialog, _plain_label, _show_dialog


def format_recurring_row(job: RecurringJob) -> str:
    """Format one RecurringModal list row with name, schedule, runner, project, last activity."""
    project_part = f"  [{job.project}]" if job.project else ""
    return f"{job.name}  ({job.runner}){project_part}  |  {job.last_activity}  |  {job.schedule}"


class RecurringDetailModal(ModalScreen[None]):
    """Read-only scrollable detail panel for one recurring job."""

    BINDINGS = [
        Binding("escape", "close_modal", "Close"),
        Binding("q", "close_modal", "Close", show=False),
        Binding("j", "scroll_down", "Down", show=False),
        Binding("k", "scroll_up", "Up", show=False),
        Binding("down", "scroll_down", "Down", show=False),
        Binding("up", "scroll_up", "Up", show=False),
        Binding("g", "scroll_top", "Top", show=False),
        Binding("G", "scroll_bottom", "Bottom", show=False),
    ]

    _DISMISS_ACTIONS = frozenset({"close_modal"})

    DEFAULT_CSS = """
    RecurringDetailModal {
        align: center middle;
    }
    #recurring-detail-dialog {
        width: 90%;
        height: 85%;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #recurring-detail-title {
        width: 100%;
        height: auto;
        text-style: bold;
        margin-bottom: 1;
    }
    #recurring-detail-meta {
        width: 100%;
        height: auto;
        color: $text-muted;
        margin-bottom: 1;
    }
    #recurring-detail-scroll {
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

    def __init__(self, config: HomeConfig, job: RecurringJob) -> None:
        super().__init__()
        self._config = config
        self._job = job
        self._last_focus = None
        self._guard_active = False

    def _build_body(self) -> str:
        j = self._job
        lines: list[str] = [
            f"Source: {j.source}",
            f"Schedule: {j.schedule}",
            f"Runner: {j.runner}",
            f"Project: {j.project or '-'}",
            f"Last activity: {j.last_activity}",
        ]
        if j.activity_path:
            lines.append(f"Activity path: {j.activity_path}")
        if j.notes:
            lines.append("")
            lines.append("Notes:")
            lines.append(j.notes)
        if j.report_path:
            lines.append("")
            content, truncated, err = read_recurring_report(self._config, j.report_path)
            header = f"Report ({j.report_path})"
            if truncated:
                header += " (truncated at 256 KiB)"
            lines.append(f"{header}:")
            if err:
                lines.append(err)
            elif content.strip():
                lines.append(content.rstrip())
            else:
                lines.append("(Report file is empty.)")
        return "\n".join(lines)

    def compose(self) -> ComposeResult:
        j = self._job
        title = j.name if j.name == j.id else f"{j.name} ({j.id})"
        meta = (
            f"Runner: {j.runner}  |  Project: {j.project or '-'}  |  "
            f"Last activity: {j.last_activity}"
        )
        with Vertical(id="recurring-detail-dialog"):
            yield Static(title, id="recurring-detail-title", markup=False)
            yield Static(meta, id="recurring-detail-meta", markup=False)
            with VerticalScroll(id="recurring-detail-scroll"):
                yield Static(self._build_body(), id="recurring-detail-body", markup=False)
            yield Button(_plain_label("Close [q/Esc]"), id="close-recurring-detail")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return _guard_check_action(self._guard_active, action, self._DISMISS_ACTIONS)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = recurring_detail_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._guard_active = too_small
        dialog = self.query_one("#recurring-detail-dialog", Vertical)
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
        if event.button.id == "close-recurring-detail":
            self.dismiss(None)

    def action_close_modal(self) -> None:
        self.dismiss(None)

    def action_scroll_down(self) -> None:
        self.query_one("#recurring-detail-scroll", VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one("#recurring-detail-scroll", VerticalScroll).scroll_up(animate=False)

    def action_scroll_top(self) -> None:
        self.query_one("#recurring-detail-scroll", VerticalScroll).scroll_home(animate=False)

    def action_scroll_bottom(self) -> None:
        self.query_one("#recurring-detail-scroll", VerticalScroll).scroll_end(animate=False)


class RecurringModal(ModalScreen[None]):
    """Read-only list of recurring jobs loaded from data/recurring.toml."""

    BINDINGS = [
        Binding("escape", "close_modal", "Close"),
        Binding("q", "close_modal", "Close", show=False),
        Binding("R", "close_modal", "Close", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("up", "cursor_up", "Up", show=False),
        Binding("g", "cursor_top", "Top", show=False),
        Binding("G", "cursor_bottom", "Bottom", show=False),
    ]

    _DISMISS_ACTIONS = frozenset({"close_modal"})

    DEFAULT_CSS = """
    RecurringModal {
        align: center middle;
    }
    #recurring-dialog {
        width: 92;
        max-width: 94%;
        height: 78%;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #recurring-notice {
        display: none;
        color: $text-muted;
        margin: 1 0;
    }
    #recurring-notice.visible {
        display: block;
    }
    #recurring-list {
        height: 1fr;
        margin: 1 0;
        border: solid $panel;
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

    def __init__(
        self,
        config: HomeConfig,
        result: RecurringLoadResult | None = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._result = result if result is not None else load_recurring_jobs(config)
        self._jobs: list[RecurringJob] = list(self._result.jobs)
        self._last_focus = None
        self._guard_active = False

    def compose(self) -> ComposeResult:
        with Vertical(id="recurring-dialog"):
            yield Static("[bold]Recurring Jobs[/bold]  (Enter for details, q/Esc to close)")
            notice = Static(self._result.notice, id="recurring-notice", markup=False)
            if self._result.notice:
                notice.add_class("visible")
            yield notice
            items = [ListItem(Label(format_recurring_row(job), markup=False)) for job in self._jobs]
            yield ListView(*items, id="recurring-list")
            yield Button(_plain_label("Close [q/Esc]"), id="close-recurring")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)
        if self.query_one("#recurring-dialog", Vertical).display:
            if self._jobs:
                self.query_one("#recurring-list", ListView).focus()
            else:
                self.query_one("#close-recurring", Button).focus()

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return _guard_check_action(self._guard_active, action, self._DISMISS_ACTIONS)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = recurring_modal_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._guard_active = too_small
        dialog = self.query_one("#recurring-dialog", Vertical)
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
                fallback = (
                    self.query_one("#recurring-list", ListView)
                    if self._jobs
                    else self.query_one("#close-recurring", Button)
                )
                _show_dialog(dialog, self._last_focus, fallback=fallback)
                self._last_focus = None
            else:
                dialog.disabled = False
                dialog.display = True

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        idx = event.list_view.index
        if idx is not None and 0 <= idx < len(self._jobs):
            self.app.push_screen(RecurringDetailModal(self._config, self._jobs[idx]))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-recurring":
            self.dismiss(None)

    def action_close_modal(self) -> None:
        self.dismiss(None)

    def action_cursor_down(self) -> None:
        if not self._jobs:
            return
        lv = self.query_one("#recurring-list", ListView)
        cur = 0 if lv.index is None else lv.index
        lv.index = min(cur + 1, len(self._jobs) - 1)

    def action_cursor_up(self) -> None:
        if not self._jobs:
            return
        lv = self.query_one("#recurring-list", ListView)
        cur = 0 if lv.index is None else lv.index
        lv.index = max(cur - 1, 0)

    def action_cursor_top(self) -> None:
        if self._jobs:
            self.query_one("#recurring-list", ListView).index = 0

    def action_cursor_bottom(self) -> None:
        if self._jobs:
            self.query_one("#recurring-list", ListView).index = len(self._jobs) - 1
