"""Projects drawer/picker modal and project row formatting."""

from __future__ import annotations

from collections.abc import Sequence

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label, ListItem, ListView, Static

from ...contracts import ProjectBoardSummary
from ..layout import (
    format_too_small_message,
    is_below_min_size,
    projects_modal_min_size,
)
from .helpers import _guard_check_action, _hide_dialog, _plain_label, _show_dialog


def _truncate_line(text: str, max_width: int) -> str:
    if max_width > 0 and len(text) > max_width:
        if max_width <= 1:
            return text[:max_width]
        return text[: max_width - 1].rstrip() + "…"
    return text


def format_project_row(
    summary: ProjectBoardSummary,
    *,
    is_current: bool = False,
    name_width: int = 0,
    max_width: int = 72,
) -> str:
    """Format one ProjectsModal row with description on a second truncated line."""
    name_part = f"{summary.project.name} *" if is_current else summary.project.name
    breakdown = summary.breakdown
    description = " ".join(summary.project.description.split())

    if max_width > 0 and len(name_part) > max_width:
        line = _truncate_line(name_part, max_width)
    elif not breakdown:
        line = name_part
    else:
        aligned_gap = max(3, (name_width - len(name_part)) + 3)
        if max_width <= 0 or len(name_part) + aligned_gap + len(breakdown) <= max_width:
            line = f"{name_part}{' ' * aligned_gap}{breakdown}"
        else:
            min_gap = 2
            avail = max_width - len(name_part) - min_gap
            if avail >= len(breakdown):
                line = f"{name_part}{' ' * min_gap}{breakdown}"
            elif avail >= 4:
                truncated = breakdown[: avail - 1].rstrip(" ·") + "…"
                line = f"{name_part}{' ' * min_gap}{truncated}"
            else:
                line = name_part

    if not description:
        return line
    return f"{line}\n{_truncate_line(description, max_width)}"


class ProjectsModal(ModalScreen[str | None]):
    """Projects drawer/picker listing registered projects and per-status breakdown."""

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        Binding("q", "cancel", "Close", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("up", "cursor_up", "Up", show=False),
        Binding("g", "cursor_top", "Top", show=False),
        Binding("G", "cursor_bottom", "Bottom", show=False),
    ]

    _DISMISS_ACTIONS = frozenset({"cancel"})

    DEFAULT_CSS = """
    ProjectsModal {
        align: center middle;
    }
    #projects-dialog {
        width: 82;
        max-width: 92%;
        height: 75%;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #projects-list {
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
        summaries: Sequence[ProjectBoardSummary],
        current_project: str | None,
    ) -> None:
        super().__init__()
        self._summaries = list(summaries)
        self._current = current_project
        self._choices: list[str | None] = [None] + [s.project.name for s in self._summaries]
        self._last_focus = None
        self._guard_active = False

    def _row_budget(self, width: int) -> tuple[int, int]:
        max_w = max(20, min(82, int(width * 0.92)) - 10)
        longest_name = max(
            (
                len(s.project.name) + (2 if s.project.name == self._current else 0)
                for s in self._summaries
            ),
            default=0,
        )
        name_w = min(longest_name, max(12, max_w // 2))
        return max_w, name_w

    def _format_rows(self, width: int) -> list[str]:
        max_w, name_w = self._row_budget(width)
        return [
            format_project_row(
                summary,
                is_current=(summary.project.name == self._current),
                name_width=name_w,
                max_width=max_w,
            )
            for summary in self._summaries
        ]

    def _refresh_row_labels(self, width: int) -> None:
        labels = list(self.query("#projects-list Label"))
        formatted = self._format_rows(width)
        for lbl, text in zip(labels[1:], formatted, strict=False):
            lbl.update(text)

    def compose(self) -> ComposeResult:
        with Vertical(id="projects-dialog"):
            yield Static("[bold]Projects[/bold]  (Enter to filter, Esc to cancel)")
            items: list[ListItem] = [ListItem(Label("All projects (clear filter)"))]
            for text in self._format_rows(82):
                items.append(ListItem(Label(text, markup=False)))
            yield ListView(*items, id="projects-list")
            yield Button(_plain_label("Close [q/Esc]"), id="close-projects")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)
        self._refresh_row_labels(self.size.width)
        if self.query_one("#projects-dialog", Vertical).display:
            self.query_one("#projects-list", ListView).focus()

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)
        self._refresh_row_labels(event.size.width)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return _guard_check_action(self._guard_active, action, self._DISMISS_ACTIONS)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = projects_modal_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._guard_active = too_small
        dialog = self.query_one("#projects-dialog", Vertical)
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
                _show_dialog(
                    dialog,
                    self._last_focus,
                    fallback=self.query_one("#projects-list", ListView),
                )
                self._last_focus = None
            else:
                dialog.disabled = False
                dialog.display = True

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        idx = event.list_view.index
        if idx is not None and 0 <= idx < len(self._choices):
            self.dismiss(self._choices[idx])

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-projects":
            self.dismiss(self._current)

    def action_cancel(self) -> None:
        self.dismiss(self._current)

    def action_cursor_down(self) -> None:
        lv = self.query_one("#projects-list", ListView)
        if not self._choices:
            return
        cur = 0 if lv.index is None else lv.index
        lv.index = min(cur + 1, len(self._choices) - 1)

    def action_cursor_up(self) -> None:
        lv = self.query_one("#projects-list", ListView)
        if not self._choices:
            return
        cur = 0 if lv.index is None else lv.index
        lv.index = max(cur - 1, 0)

    def action_cursor_top(self) -> None:
        lv = self.query_one("#projects-list", ListView)
        if self._choices:
            lv.index = 0

    def action_cursor_bottom(self) -> None:
        lv = self.query_one("#projects-list", ListView)
        if self._choices:
            lv.index = len(self._choices) - 1
