"""Main Textual Kanban application for bearings-axi."""

from __future__ import annotations

import datetime as _dt
from collections.abc import Callable

from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Header, Input, Static

from ..board import build_board, filter_board, sorted_projects_for_board
from ..contracts import (
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    VALID_COLUMNS,
    BoardView,
    CliError,
    ExitCode,
    HomeConfig,
)
from ..firstmate import ProcessTracker, fetch_snapshot, fetch_task_metadata
from ..projects import load_projects
from .layout import board_min_size, format_too_small_message, is_below_min_size
from .modals import CardDetailModal, ProjectsModal
from .recurring_modals import RecurringModal
from .widgets import FleetStatusBar, KanbanCard, KanbanColumn


class BearingsApp(App[int]):
    """Interactive 4-column Kanban TUI for Firstmate Bearings."""

    TITLE = "bearings-axi"

    BINDINGS = [
        Binding("q", "quit_app", "Quit"),
        Binding("r", "refresh_board", "Refresh"),
        Binding("slash", "focus_filter", "Filter"),
        Binding("p", "open_projects", "Projects"),
        Binding("R", "open_recurring", "Recurring"),
        Binding("H", "cycle_home", "Home"),
        Binding("a", "toggle_all_decisions", "All Decisions"),
        Binding("h", "move_left", "Left", show=False),
        Binding("l", "move_right", "Right", show=False),
        Binding("j", "move_down", "Down", show=False),
        Binding("k", "move_up", "Up", show=False),
        Binding("g", "move_top", "Top", show=False),
        Binding("G", "move_bottom", "Bottom", show=False),
        Binding("left", "move_left", "Left", show=False),
        Binding("right", "move_right", "Right", show=False),
        Binding("down", "move_down", "Down", show=False),
        Binding("up", "move_up", "Up", show=False),
        Binding("enter", "open_focused_card", "Open Card"),
    ]

    _BOARD_ACTIONS = frozenset(
        {
            "quit_app",
            "refresh_board",
            "focus_filter",
            "open_projects",
            "open_recurring",
            "cycle_home",
            "toggle_all_decisions",
            "move_left",
            "move_right",
            "move_down",
            "move_up",
            "move_top",
            "move_bottom",
            "open_focused_card",
        }
    )

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in self._BOARD_ACTIONS:
            if isinstance(self.screen, ModalScreen):
                return False
            if self._board_too_small and action != "quit_app":
                return False
        return True

    CSS = """
    #error-banner {
        display: none;
        background: $error-darken-2;
        color: $text;
        padding: 0 1;
        height: auto;
    }
    #error-banner.visible {
        display: block;
    }
    #filter-input {
        display: none;
        margin: 0 1;
    }
    #filter-input.visible {
        display: block;
    }
    #board-main {
        height: 1fr;
        width: 1fr;
    }
    #too-small-view {
        display: none;
        width: 100%;
        height: 1fr;
        content-align: center middle;
        text-align: center;
        padding: 1 2;
    }
    #board-columns {
        height: 1fr;
        width: 1fr;
    }
    """

    def __init__(
        self,
        config: HomeConfig,
        *,
        initial_project: str | None = None,
        refresh_seconds: int = DEFAULT_REFRESH_SECONDS,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        all_decisions: bool = False,
    ) -> None:
        super().__init__()
        self._config = config
        self._project_filter: str | None = initial_project
        self._owner_filter: str | None = None
        self._query_filter: str = ""
        self._refresh_seconds = refresh_seconds
        self._timeout = timeout
        self._all_decisions = all_decisions

        self._tracker = ProcessTracker()
        self._last_good_board: BoardView | None = None
        self._last_good_time: str = ""
        self._refresh_in_flight = False
        self._refresh_pending = False
        self._board_too_small = False
        self._selected_col = 0
        self._selected_row = 0

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical(id="board-main"):
            yield Static("", id="error-banner", markup=False)
            yield Input(
                placeholder="Filter by project, repo, task id, or title (Esc to close)…",
                id="filter-input",
                disabled=True,
            )
            with Horizontal(id="board-columns"):
                for idx, col_key in enumerate(VALID_COLUMNS):
                    yield KanbanColumn(col_key, idx)
            yield FleetStatusBar(id="fleet-status")
        yield Static("", id="too-small-view", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)
        self.trigger_refresh()
        if self._refresh_seconds > 0:
            self.set_interval(float(self._refresh_seconds), self.trigger_refresh)

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = board_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._board_too_small = too_small
        board_main = self.query_one("#board-main", Vertical)
        notice = self.query_one("#too-small-view", Static)
        if too_small:
            notice.update(format_too_small_message(min_size, width, height, action="quit"))
            board_main.disabled = True
            board_main.display = False
            notice.display = True
            if not isinstance(self.screen, ModalScreen):
                self.set_focus(None)
        else:
            was_hidden = not board_main.display
            notice.display = False
            board_main.disabled = False
            board_main.display = True
            if was_hidden and self._last_good_board is not None:
                self._focus_current_card()

    def on_unmount(self) -> None:
        self._tracker.cancel_all()

    def trigger_refresh(self) -> None:
        """Single-flight refresh entry point; coalesces overlapping requests."""
        if not self._is_app_live():
            return
        if self._refresh_in_flight:
            self._refresh_pending = True
            return
        self._refresh_in_flight = True
        self._update_status_bar()
        self._run_snapshot_worker()

    def _is_app_live(self) -> bool:
        return self.is_running and not self._exit

    def _dispatch_refresh(self, callback: Callable[..., object], *args: object) -> None:
        if not self._is_app_live():
            return
        try:
            self.call_from_thread(callback, *args)
        except RuntimeError:
            return

    @work(thread=True)
    def _run_snapshot_worker(self) -> None:
        try:
            snapshot = fetch_snapshot(
                self._config,
                all_decisions=self._all_decisions,
                timeout=self._timeout,
                tracker=self._tracker,
            )
            projects = load_projects(self._config.data_dir)
            task_meta = fetch_task_metadata(
                self._config,
                timeout=self._timeout,
                tracker=self._tracker,
            )
            board = build_board(snapshot, projects, task_meta=task_meta)
            now_str = _dt.datetime.now().strftime("%H:%M:%S")
            self._dispatch_refresh(self._on_refresh_success, board, now_str)
        except CliError as exc:
            self._dispatch_refresh(self._on_refresh_failure, exc.message)
        except Exception as exc:
            self._dispatch_refresh(self._on_refresh_failure, str(exc))

    def _on_refresh_success(self, board: BoardView, now_str: str) -> None:
        if not self._is_app_live():
            return
        self._last_good_board = board
        self._last_good_time = now_str
        self._refresh_in_flight = False
        banner = self.query_one("#error-banner", Static)
        banner.update("")
        banner.remove_class("visible")
        self._render_board()
        if self._refresh_pending:
            self._refresh_pending = False
            self.trigger_refresh()

    def _on_refresh_failure(self, message: str) -> None:
        if not self._is_app_live():
            return
        self._refresh_in_flight = False
        banner = self.query_one("#error-banner", Static)
        if self._last_good_board is not None and self._last_good_time:
            banner.update(f"{message} - showing data from {self._last_good_time}")
        else:
            banner.update(message)
        banner.add_class("visible")
        self._update_status_bar()
        if self._refresh_pending:
            self._refresh_pending = False
            self.trigger_refresh()

    def _filtered_board(self) -> BoardView | None:
        if self._last_good_board is None:
            return None
        return filter_board(
            self._last_good_board,
            project=self._project_filter,
            owner=self._owner_filter,
            query=self._query_filter or None,
        )

    def _render_board(self) -> None:
        if not self._is_app_live():
            return
        board = self._filtered_board()
        if board is None:
            self._update_status_bar()
            return
        for col_key in VALID_COLUMNS:
            col_widget = self.query_one(f"#col-{col_key}", KanbanColumn)
            col_widget.populate(board)
        self._update_status_bar()
        self._focus_current_card()

    def _update_status_bar(self) -> None:
        bar = self.query_one("#fleet-status", FleetStatusBar)
        bar.update_status(
            self._last_good_board,
            refresh_seconds=self._refresh_seconds,
            refreshing=self._refresh_in_flight,
            project_filter=self._project_filter,
            owner_filter=self._owner_filter,
            query_filter=self._query_filter,
            all_decisions=self._all_decisions,
        )

    def _column_widget(self, col_idx: int) -> KanbanColumn:
        return self.query_one(f"#col-{VALID_COLUMNS[col_idx]}", KanbanColumn)

    def _focus_current_card(self) -> None:
        # Don't steal focus while typing in the visible filter box
        filter_input = self.query_one("#filter-input", Input)
        if filter_input.has_class("visible") and self.focused is filter_input:
            return
        col = self._column_widget(self._selected_col)
        if col.cards:
            self._selected_row = max(0, min(self._selected_row, len(col.cards) - 1))
            col.cards[self._selected_row].focus()
            return
        for idx in range(len(VALID_COLUMNS)):
            candidate = self._column_widget(idx)
            if candidate.cards:
                self._selected_col = idx
                self._selected_row = 0
                candidate.cards[0].focus()
                return

    def _sync_selection_from_focus(self) -> None:
        focused = self.focused
        if isinstance(focused, KanbanCard):
            self._selected_col = focused.col_index
            self._selected_row = focused.card_index

    def action_move_left(self) -> None:
        if self.query_one("#filter-input", Input).has_focus:
            return
        self._sync_selection_from_focus()
        for step in range(1, len(VALID_COLUMNS)):
            cand = (self._selected_col - step) % len(VALID_COLUMNS)
            col = self._column_widget(cand)
            if col.cards:
                self._selected_col = cand
                self._selected_row = min(self._selected_row, len(col.cards) - 1)
                col.cards[self._selected_row].focus()
                return

    def action_move_right(self) -> None:
        if self.query_one("#filter-input", Input).has_focus:
            return
        self._sync_selection_from_focus()
        for step in range(1, len(VALID_COLUMNS)):
            cand = (self._selected_col + step) % len(VALID_COLUMNS)
            col = self._column_widget(cand)
            if col.cards:
                self._selected_col = cand
                self._selected_row = min(self._selected_row, len(col.cards) - 1)
                col.cards[self._selected_row].focus()
                return

    def action_move_down(self) -> None:
        if self.query_one("#filter-input", Input).has_focus:
            return
        self._sync_selection_from_focus()
        col = self._column_widget(self._selected_col)
        if col.cards:
            self._selected_row = (self._selected_row + 1) % len(col.cards)
            col.cards[self._selected_row].focus()

    def action_move_up(self) -> None:
        if self.query_one("#filter-input", Input).has_focus:
            return
        self._sync_selection_from_focus()
        col = self._column_widget(self._selected_col)
        if col.cards:
            self._selected_row = (self._selected_row - 1) % len(col.cards)
            col.cards[self._selected_row].focus()

    def action_move_top(self) -> None:
        if self.query_one("#filter-input", Input).has_focus:
            return
        self._sync_selection_from_focus()
        col = self._column_widget(self._selected_col)
        if col.cards:
            self._selected_row = 0
            col.cards[0].focus()

    def action_move_bottom(self) -> None:
        if self.query_one("#filter-input", Input).has_focus:
            return
        self._sync_selection_from_focus()
        col = self._column_widget(self._selected_col)
        if col.cards:
            self._selected_row = len(col.cards) - 1
            col.cards[-1].focus()

    def action_open_focused_card(self) -> None:
        focused = self.focused
        if isinstance(focused, KanbanCard):
            self._open_card(focused.card)

    def on_kanban_card_selected(self, event: KanbanCard.Selected) -> None:
        self._selected_col = event.card.column and VALID_COLUMNS.index(event.card.column) or 0
        self._open_card(event.card)

    def _open_card(self, card) -> None:
        projects = self._last_good_board.projects if self._last_good_board else ()

        def _after_card(changed: bool | None) -> None:
            if changed:
                self.trigger_refresh()

        self.push_screen(
            CardDetailModal(
                self._config,
                card,
                projects=projects,
                tracker=self._tracker,
            ),
            callback=_after_card,
        )

    def action_refresh_board(self) -> None:
        self.trigger_refresh()

    def action_focus_filter(self) -> None:
        inp = self.query_one("#filter-input", Input)
        inp.disabled = False
        inp.add_class("visible")
        inp.focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter-input":
            self._query_filter = event.value
            self._render_board()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "filter-input":
            if not event.value.strip():
                event.input.remove_class("visible")
                event.input.disabled = True
            else:
                self.set_focus(None)
            self._focus_current_card()

    def on_key(self, event) -> None:
        if event.key == "escape":
            if isinstance(self.screen, ModalScreen):
                return
            inp = self.query_one("#filter-input", Input)
            if inp.has_focus or inp.has_class("visible"):
                self._query_filter = ""
                inp.value = ""
                inp.remove_class("visible")
                inp.disabled = True
                self._render_board()
                self._focus_current_card()

    def action_open_projects(self) -> None:
        if self._last_good_board is None:
            return
        summaries = sorted_projects_for_board(
            self._last_good_board.projects,
            self._last_good_board,
        )

        def _after_project(selected: str | None) -> None:
            self._project_filter = selected
            self._render_board()

        self.push_screen(
            ProjectsModal(
                summaries,
                self._project_filter,
            ),
            callback=_after_project,
        )

    def action_open_recurring(self) -> None:
        self.push_screen(RecurringModal(self._config))

    def action_cycle_home(self) -> None:
        if self._last_good_board is None:
            return
        homes: list[str | None] = [None, "(main)"]
        for mate in self._last_good_board.secondmates:
            if mate.id not in homes:
                homes.append(mate.id)
        try:
            idx = homes.index(self._owner_filter)
        except ValueError:
            idx = 0
        self._owner_filter = homes[(idx + 1) % len(homes)]
        self._render_board()

    def action_toggle_all_decisions(self) -> None:
        self._all_decisions = not self._all_decisions
        self.trigger_refresh()

    def action_quit_app(self) -> None:
        self._tracker.cancel_all()
        self.exit(int(ExitCode.OK))


def run_tui(
    config: HomeConfig,
    *,
    initial_project: str | None = None,
    refresh_seconds: int = DEFAULT_REFRESH_SECONDS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    all_decisions: bool = False,
) -> int:
    """Launch the interactive BearingsApp and return its exit code."""
    app = BearingsApp(
        config,
        initial_project=initial_project,
        refresh_seconds=refresh_seconds,
        timeout=timeout,
        all_decisions=all_decisions,
    )
    result = app.run()
    return int(ExitCode.OK if result is None else result)
