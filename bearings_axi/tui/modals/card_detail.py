"""Full card detail modal with live task detail and guarded decision actions."""

from __future__ import annotations

from collections.abc import Sequence

from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from ...contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_LABELS,
    RECONCILE_SOURCE_ID,
    Card,
    CliError,
    DecisionResult,
    HomeConfig,
    ProjectEntry,
    TaskDetail,
)
from ...firstmate import (
    ProcessTracker,
    check_binding,
    check_hold_open,
    fetch_task_detail,
    read_scout_report,
    should_release_on_answer,
)
from ...projects import normalize_repo_to_project
from ..layout import (
    card_detail_min_size,
    format_too_small_message,
    is_below_min_size,
)
from .decision import DecisionModal
from .helpers import (
    _format_card_header,
    _guard_check_action,
    _hide_dialog,
    _is_missing_task_error,
    _move_button_focus,
    _plain_label,
    _screen_is_attached,
    _show_dialog,
)
from .scout_report import ScoutReportModal


class CardDetailModal(ModalScreen[bool]):
    """Full card detail view with live fm-tasks-axi.sh show and guarded decision actions."""

    BINDINGS = [
        Binding("escape", "close_modal", "Close"),
        Binding("q", "close_modal", "Close", show=False),
        Binding("j", "scroll_down", "Down", show=False),
        Binding("k", "scroll_up", "Up", show=False),
        Binding("down", "scroll_down", "Down", show=False),
        Binding("up", "scroll_up", "Up", show=False),
        Binding("g", "scroll_top", "Top", show=False),
        Binding("G", "scroll_bottom", "Bottom", show=False),
        Binding("h", "prev_button", "Prev Button", show=False),
        Binding("l", "next_button", "Next Button", show=False),
        Binding("left", "prev_button", "Prev Button", show=False),
        Binding("right", "next_button", "Next Button", show=False),
        Binding("a", "open_answer", "Answer"),
        Binding("d", "open_defer", "Defer"),
        Binding("c", "open_reconcile", "Reconcile"),
        Binding("v", "preview_report", "Report"),
        Binding("r", "reload_live_detail", "Retry", show=False),
    ]

    _DISMISS_ACTIONS = frozenset({"close_modal"})

    DEFAULT_CSS = """
    CardDetailModal {
        align: center middle;
    }
    #card-dialog {
        width: 90%;
        height: 88%;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #card-title {
        width: 100%;
        height: auto;
        text-style: bold;
        margin-bottom: 1;
    }
    #card-meta {
        width: 100%;
        height: auto;
        color: $text-muted;
        margin-bottom: 1;
    }
    #card-notice {
        display: none;
        color: $text-muted;
    }
    #card-notice.visible {
        display: block;
    }
    #card-notice.error {
        color: $warning;
    }
    #card-scroll {
        height: 1fr;
        border: solid $panel;
        padding: 1;
        margin: 1 0;
    }
    #project-description {
        width: 100%;
        height: auto;
        margin-bottom: 1;
    }
    #card-actions {
        height: auto;
        margin-top: 1;
    }
    #card-actions Button {
        margin-right: 1;
    }
    #reconcile-hint {
        display: none;
        color: $text-muted;
        margin-top: 1;
    }
    #reconcile-hint.visible {
        display: block;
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
        card: Card,
        *,
        projects: Sequence[ProjectEntry] = (),
        tracker: ProcessTracker | None = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._card = card
        self._projects = {p.name: p for p in projects}
        self._tracker = tracker
        self._detail: TaskDetail | None = None
        self._can_decide = False
        self._answer_available = False
        self._release_on_answer = False
        self._reconcile_bound = False
        self._changed = False
        self._last_focus = None
        self._guard_active = False
        self._detail_generation = 0
        self._detail_loading = False

    def _format_meta(self, detail: TaskDetail | None = None) -> str:
        c = self._card
        col_label = COLUMN_LABELS.get(c.column, c.column)
        kind = (detail.kind if detail and detail.kind else c.kind) or "-"
        proj_name = c.project or (detail.repo if detail and detail.repo else c.repo) or "Unassigned"
        proj_label = proj_name
        if proj_name in self._projects:
            proj_label += f" [{self._projects[proj_name].posture_badge}]"
        return (
            f"Column: {col_label}  |  Owner: {c.owner}  |  Kind: {kind}  |  Project: {proj_label}"
        )

    def _project_entry(self, detail: TaskDetail | None = None) -> ProjectEntry | None:
        c = self._card
        proj_name = c.project or (detail.repo if detail and detail.repo else c.repo)
        if not proj_name:
            return None
        entry = self._projects.get(proj_name)
        if entry is not None:
            return entry
        normalized = normalize_repo_to_project(proj_name, tuple(self._projects.values()))
        if normalized is None:
            return None
        return self._projects.get(normalized)

    def _format_project_description(self, detail: TaskDetail | None = None) -> str:
        entry = self._project_entry(detail)
        if entry is None:
            return ""
        return entry.description.strip()

    def _sync_project_description(self, detail: TaskDetail | None = None) -> None:
        widget = self.query_one("#project-description", Static)
        description = self._format_project_description(detail)
        widget.update(description)
        widget.display = bool(description)

    def _needs_live_detail(self) -> bool:
        return self._card.owner == "(main)" and not self._card.is_warning

    def _is_decision_card(self) -> bool:
        return (
            self._card.column == COLUMN_CAPTAINS_CALL
            and self._card.owner == "(main)"
            and not self._card.is_warning
        )

    def compose(self) -> ComposeResult:
        c = self._card
        initial_body = (
            "Loading task details..."
            if self._needs_live_detail()
            else self._render_snapshot_fallback()
        )
        with Vertical(id="card-dialog"):
            yield Static(_format_card_header(c.id, c.title), id="card-title", markup=False)
            yield Static(self._format_meta(), id="card-meta", markup=False)
            yield Static("", id="card-notice", markup=False)
            with VerticalScroll(id="card-scroll"):
                yield Static(
                    self._format_project_description(),
                    id="project-description",
                    markup=False,
                )
                yield Static(initial_body, id="card-body", markup=False)
            with Horizontal(id="card-actions"):
                if self._is_decision_card():
                    answer_btn = Button(
                        _plain_label("Answer [a]"),
                        id="btn-answer",
                        variant="primary",
                        disabled=True,
                    )
                    defer_btn = Button(_plain_label("Defer [d]"), id="btn-defer", disabled=True)
                    reconcile_btn = Button(
                        _plain_label("Request Reconcile [c]"),
                        id="btn-reconcile",
                        disabled=True,
                    )
                    for button in (answer_btn, defer_btn, reconcile_btn):
                        button.display = False
                        yield button
                if c.report_path:
                    yield Button(_plain_label("View Report [v]"), id="btn-report")
                yield Button(_plain_label("Close [q/Esc]"), id="btn-close")
            yield Static("", id="reconcile-hint", markup=False)
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)
        self._sync_project_description()
        self._start_live_detail_load()

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return _guard_check_action(self._guard_active, action, self._DISMISS_ACTIONS)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = card_detail_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._guard_active = too_small
        dialog = self.query_one("#card-dialog", Vertical)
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

    def _render_snapshot_fallback(self) -> str:
        c = self._card
        lines: list[str] = []
        if c.question:
            lines.append(f"Question:\n{c.question}\n")
        if c.doing:
            lines.append(f"Doing: {c.doing}")
        if c.reason:
            lines.append(f"Reason: {c.reason}")
        if c.blocked_by:
            lines.append(f"Blocked by: {c.blocked_by}")
        if c.pr_url:
            lines.append(f"PR: {c.pr_url}")
        if c.report_path:
            lines.append(f"Scout report: {c.report_path}")
        if c.owner != "(main)":
            lines.append("\n(Secondmate-owned task: read-only in v1; open that home directly.)")
        return "\n".join(lines) if lines else c.summary

    def _is_screen_attached(self) -> bool:
        return _screen_is_attached(self)

    def _start_live_detail_load(self) -> None:
        if self._detail_loading or not self._needs_live_detail() or not self._is_screen_attached():
            return
        self._detail_loading = True
        self._detail_generation += 1
        self._load_live_detail(self._detail_generation)

    @work(thread=True, exclusive=True)
    def _load_live_detail(self, generation: int) -> None:
        c = self._card
        if c.owner != "(main)" or c.is_warning or not self._is_screen_attached():
            return
        notice = ""
        notice_is_error = False
        detail: TaskDetail | None = None
        try:
            detail = fetch_task_detail(self._config, c.id, tracker=self._tracker)
        except CliError as exc:
            if _is_missing_task_error(exc.message):
                notice = "No backlog record for this task; showing board data."
            else:
                notice = f"Live detail unavailable ({exc.message}); showing snapshot data."
                notice_is_error = True
        except Exception as exc:
            notice = f"Live detail unavailable ({exc}); showing snapshot data."
            notice_is_error = True

        if not self._is_screen_attached():
            return

        can_decide = False
        reconcile_bound = False
        binding_error = ""
        if self._is_decision_card():
            try:
                can_decide = check_hold_open(self._config, c.id, tracker=self._tracker)
            except Exception as exc:
                can_decide = False
                detail_text = str(exc) or type(exc).__name__
                hold_error = f"Hold state unavailable ({detail_text}) - press r to retry."
                notice = f"{notice}\n{hold_error}" if notice else hold_error
                notice_is_error = True
            if can_decide and self._is_screen_attached():
                try:
                    reconcile_bound = check_binding(
                        self._config, RECONCILE_SOURCE_ID, tracker=self._tracker
                    )
                except Exception as exc:
                    reconcile_bound = False
                    detail_text = str(exc) or type(exc).__name__
                    binding_error = (
                        f"Reconcile binding unavailable ({detail_text}) - press r to retry."
                    )
                    notice = f"{notice}\n{binding_error}" if notice else binding_error
                    notice_is_error = True

        if not self._is_screen_attached():
            return
        try:
            release_on_answer = should_release_on_answer(self._config, c.id, detail)
        except Exception:
            release_on_answer = None

        if not self._is_screen_attached() or generation != self._detail_generation:
            return
        try:
            app = self.app
        except Exception:
            return
        try:
            app.call_from_thread(
                self._apply_live_detail,
                generation,
                detail,
                notice,
                notice_is_error,
                can_decide,
                release_on_answer,
                reconcile_bound,
                binding_error,
            )
        except RuntimeError:
            return

    def _format_live_detail(self, detail: TaskDetail) -> str:
        lines: list[str] = []
        if detail.hold_reason:
            lines.append("Hold reason:")
            lines.append(detail.hold_reason)
            lines.append("")
        if self._card.doing:
            lines.append(f"Doing: {self._card.doing}")
        lines.append(f"State: {detail.state or '-'}")
        if detail.held:
            held_str = f"yes ({detail.hold_kind})" if detail.hold_kind else "yes"
        else:
            held_str = "no"
        lines.append(f"Held: {held_str}")
        if detail.hold_until:
            lines.append(f"Hold until: {detail.hold_until}")
        if detail.blocked or detail.blocked_by:
            blocked_str = f"yes (by {detail.blocked_by})" if detail.blocked_by else "yes"
            lines.append(f"Blocked: {blocked_str}")
        if detail.priority:
            lines.append(f"Priority: {detail.priority}")
        if detail.created:
            lines.append(f"Created: {detail.created}")
        if detail.closed:
            lines.append(f"Closed: {detail.closed}")
        if detail.deps:
            lines.append("Deps: " + ", ".join(detail.deps))
        if detail.links:
            lines.append("Links: " + ", ".join(detail.links))
        if self._card.pr_url:
            lines.append(f"PR: {self._card.pr_url}")
        if self._card.report_path:
            lines.append(f"Scout report: {self._card.report_path}")
        if detail.body:
            lines.append("")
            lines.append(detail.body)
        return "\n".join(lines)

    def _apply_live_detail(
        self,
        generation: int,
        detail: TaskDetail | None,
        notice: str,
        notice_is_error: bool,
        can_decide: bool,
        release_on_answer: bool | None,
        reconcile_bound: bool,
        binding_error: str,
    ) -> None:
        if not self._is_screen_attached() or generation != self._detail_generation:
            return
        self._detail_loading = False
        self._detail = detail
        self._can_decide = can_decide
        self._answer_available = can_decide and release_on_answer is not None
        self._release_on_answer = release_on_answer is True
        self._reconcile_bound = reconcile_bound

        notice_widget = self.query_one("#card-notice", Static)
        if notice:
            notice_widget.update(notice)
            notice_widget.add_class("visible")
            notice_widget.set_class(notice_is_error, "error")
        else:
            notice_widget.update("")
            notice_widget.remove_class("visible")
            notice_widget.remove_class("error")

        if detail is not None:
            if detail.title:
                self.query_one("#card-title", Static).update(
                    _format_card_header(self._card.id, detail.title)
                )
            self.query_one("#card-meta", Static).update(self._format_meta(detail))
            self._sync_project_description(detail)
            self.query_one("#card-body", Static).update(self._format_live_detail(detail))
        else:
            self._sync_project_description()
            self.query_one("#card-body", Static).update(self._render_snapshot_fallback())

        if self._is_decision_card():
            answer_btn = self.query_one("#btn-answer", Button)
            if release_on_answer is None:
                answer_btn.label = _plain_label("Answer unavailable [a]")
            else:
                answer_btn.label = _plain_label(
                    "Answer & Resume Work [a]" if release_on_answer else "Answer & Close [a]"
                )
            answer_btn.display = can_decide
            answer_btn.disabled = not self._answer_available
            defer_btn = self.query_one("#btn-defer", Button)
            defer_btn.display = can_decide
            defer_btn.disabled = not can_decide
            rec_btn = self.query_one("#btn-reconcile", Button)
            rec_btn.display = can_decide
            rec_btn.disabled = not (can_decide and reconcile_bound)

            hint = self.query_one("#reconcile-hint", Static)
            if can_decide and release_on_answer is None:
                hint.update("Live state unavailable - press r to retry")
                hint.add_class("visible")
            elif can_decide and binding_error:
                hint.update(binding_error)
                hint.add_class("visible")
            elif can_decide and not reconcile_bound:
                hint.update(
                    f"Reconcile disabled: bind once with "
                    f"`fm-captain-hold.sh bind {RECONCILE_SOURCE_ID} --any-origin`."
                )
                hint.add_class("visible")
            elif can_decide and reconcile_bound:
                hint.update(
                    "Reconcile note: Firstmate picks up reconcile requests on its next check."
                )
                hint.add_class("visible")
            else:
                hint.update("")
                hint.remove_class("visible")

    def _open_decision_modal(self, mode: str) -> None:
        if not self._can_decide:
            return
        if mode in ("answer", "release") and not self._answer_available:
            return
        if mode == "reconcile" and not self._reconcile_bound:
            return
        existing = ""
        if self._detail and self._detail.hold_reason:
            existing = self._detail.hold_reason
        elif self._card.question:
            existing = self._card.question

        def _after(result: DecisionResult | None) -> None:
            if result is not None:
                self._changed = True
                self.dismiss(True)

        self.app.push_screen(
            DecisionModal(
                self._config,
                self._card.id,
                mode,
                existing_reason=existing,
                tracker=self._tracker,
            ),
            callback=_after,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-close":
            self.dismiss(self._changed)
        elif bid == "btn-answer":
            self._open_decision_modal("release" if self._release_on_answer else "answer")
        elif bid == "btn-defer":
            self._open_decision_modal("defer")
        elif bid == "btn-reconcile":
            self._open_decision_modal("reconcile")
        elif bid == "btn-report":
            self.action_preview_report()

    def action_close_modal(self) -> None:
        self.dismiss(self._changed)

    def action_scroll_down(self) -> None:
        self.query_one("#card-scroll", VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one("#card-scroll", VerticalScroll).scroll_up(animate=False)

    def action_scroll_top(self) -> None:
        self.query_one("#card-scroll", VerticalScroll).scroll_home(animate=False)

    def action_scroll_bottom(self) -> None:
        self.query_one("#card-scroll", VerticalScroll).scroll_end(animate=False)

    def action_prev_button(self) -> None:
        _move_button_focus(self, "card-actions", -1)

    def action_next_button(self) -> None:
        _move_button_focus(self, "card-actions", 1)

    def action_open_answer(self) -> None:
        self._open_decision_modal("release" if self._release_on_answer else "answer")

    def action_open_defer(self) -> None:
        self._open_decision_modal("defer")

    def action_open_reconcile(self) -> None:
        self._open_decision_modal("reconcile")

    def action_reload_live_detail(self) -> None:
        if (
            self._guard_active
            or self._detail_loading
            or not self._needs_live_detail()
            or not self._is_screen_attached()
        ):
            return
        if self._is_decision_card():
            self._answer_available = False
            self.query_one("#btn-answer", Button).disabled = True
        self._start_live_detail_load()

    def action_preview_report(self) -> None:
        if not self._card.report_path:
            return
        try:
            content, truncated = read_scout_report(self._config, self._card.report_path)
        except CliError as exc:
            notice_widget = self.query_one("#card-notice", Static)
            notice_widget.update(exc.message)
            notice_widget.add_class("visible")
            notice_widget.add_class("error")
            return
        self.app.push_screen(ScoutReportModal(self._card.id, content, truncated))
