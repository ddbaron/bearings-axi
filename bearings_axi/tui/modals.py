"""Modal screens for card details, decisions, projects drawer, and scout reports."""

from __future__ import annotations

from collections.abc import Sequence

from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, ListItem, ListView, Static, TextArea

from ..contracts import (
    COLUMN_CAPTAINS_CALL,
    COLUMN_LABELS,
    RECONCILE_SOURCE_ID,
    Card,
    CliError,
    DecisionResult,
    HomeConfig,
    ProjectBoardSummary,
    ProjectEntry,
    TaskDetail,
)
from ..firstmate import (
    ProcessTracker,
    check_binding,
    check_hold_open,
    fetch_task_detail,
    read_scout_report,
    should_release_on_answer,
    submit_answer,
    submit_defer,
    submit_reconcile,
)
from .layout import (
    card_detail_min_size,
    format_too_small_message,
    is_below_min_size,
    projects_modal_min_size,
)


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
    """

    def __init__(self, title: str, content: str, truncated: bool) -> None:
        super().__init__()
        self._title = title
        self._content = content
        self._truncated = truncated

    def compose(self) -> ComposeResult:
        with Vertical(id="report-dialog"):
            header = f"[bold]Scout Report: {self._title}[/bold]"
            if self._truncated:
                header += "  [yellow](truncated at 256 KiB)[/yellow]"
            yield Static(header)
            with VerticalScroll(id="report-scroll"):
                yield Static(self._content, markup=False)
            yield Button("Close [q/Esc]", id="close-report", variant="primary")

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


class DecisionModal(ModalScreen[DecisionResult | None]):
    """Modal form for Answer (Close or Resume Work), Defer (--until), or Request Reconcile."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel_if_not_typing", "Cancel", show=False),
        Binding("h", "prev_button", "Prev Button", show=False),
        Binding("l", "next_button", "Next Button", show=False),
        Binding("left", "prev_button", "Prev Button", show=False),
        Binding("right", "next_button", "Next Button", show=False),
    ]

    DEFAULT_CSS = """
    DecisionModal {
        align: center middle;
    }
    #decision-dialog {
        width: 80;
        max-width: 92%;
        height: auto;
        max-height: 85%;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #decision-error {
        color: $error;
        margin: 1 0 0 0;
    }
    #decision-note {
        color: $text-muted;
        margin: 0 0 1 0;
    }
    #decision-textarea {
        height: 8;
        margin: 0 0 1 0;
    }
    #decision-buttons {
        height: auto;
        margin-top: 1;
    }
    #decision-buttons Button {
        margin-right: 1;
    }
    """

    def __init__(
        self,
        config: HomeConfig,
        task_id: str,
        mode: str,
        *,
        existing_reason: str = "",
        tracker: ProcessTracker | None = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._task_id = task_id
        self._mode = mode  # answer | release | defer | reconcile
        self._existing_reason = existing_reason
        self._tracker = tracker

    def compose(self) -> ComposeResult:
        titles = {
            "answer": f"Answer & Close: {self._task_id}",
            "release": f"Answer & Resume Work: {self._task_id}",
            "defer": f"Defer (--until): {self._task_id}",
            "reconcile": f"Request Reconcile: {self._task_id}",
        }
        with Vertical(id="decision-dialog"):
            yield Static(f"[bold]{titles[self._mode]}[/bold]")
            if self._mode in ("answer", "release"):
                consequence = (
                    "This task has live work; submitting releases the hold so work resumes."
                    if self._mode == "release"
                    else (
                        "This is a decision-only task; submitting records your answer "
                        "and closes it."
                    )
                )
                yield Static(
                    f"{consequence} Enter full decision words (bare option letters without text "
                    "are rejected when hold-answer-words is enabled).",
                    id="decision-note",
                )
                yield Label("Decision:")
                yield TextArea("", id="decision-textarea")
                yield Label("Option label (optional):")
                yield Input(
                    placeholder="Displayed option text if selecting an option", id="opt-lbl"
                )
            elif self._mode == "defer":
                yield Static(
                    "Defer this captain hold to a future date (YYYY-MM-DD).",
                    id="decision-note",
                )
                yield Label("Until (YYYY-MM-DD):")
                yield Input(placeholder="2026-12-31", id="defer-until")
                yield Label("Reason (pre-filled with current hold reason):")
                yield Input(value=self._existing_reason, id="defer-reason")
            elif self._mode == "reconcile":
                yield Static(
                    "Firstmate picks up reconcile requests on its next check "
                    "(no automatic wake is triggered).",
                    id="decision-note",
                )
                yield Label("Optional note for Firstmate:")
                yield Input(placeholder="What changed or needs re-checking?", id="reconcile-note")

            yield Static("", id="decision-error", markup=False)
            with Horizontal(id="decision-buttons"):
                yield Button("Submit", id="submit-decision", variant="primary")
                yield Button("Cancel [Esc]", id="cancel-decision")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel-decision":
            self.dismiss(None)
            return
        if event.button.id == "submit-decision":
            self._submit()

    def _set_error(self, message: str) -> None:
        self.query_one("#decision-error", Static).update(message)

    def _submit(self) -> None:
        self._set_error("")
        try:
            if self._mode in ("answer", "release"):
                answer = self.query_one("#decision-textarea", TextArea).text
                label = self.query_one("#opt-lbl", Input).value
                result = submit_answer(
                    self._config,
                    self._task_id,
                    answer=answer,
                    label=label,
                    release=(self._mode == "release"),
                    tracker=self._tracker,
                )
            elif self._mode == "defer":
                until = self.query_one("#defer-until", Input).value
                reason = self.query_one("#defer-reason", Input).value
                result = submit_defer(
                    self._config,
                    self._task_id,
                    until=until,
                    reason=reason,
                    tracker=self._tracker,
                )
            else:
                note = self.query_one("#reconcile-note", Input).value
                result = submit_reconcile(
                    self._config,
                    self._task_id,
                    note=note,
                    tracker=self._tracker,
                )
        except CliError as exc:
            self._set_error(exc.message)
            return
        self.dismiss(result)

    def _is_text_input_focused(self) -> bool:
        return isinstance(self.focused, (Input, TextArea))

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_cancel_if_not_typing(self) -> None:
        if not self._is_text_input_focused():
            self.dismiss(None)

    def action_prev_button(self) -> None:
        if not self._is_text_input_focused():
            _move_button_focus(self, "decision-buttons", -1)

    def action_next_button(self) -> None:
        if not self._is_text_input_focused():
            _move_button_focus(self, "decision-buttons", 1)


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
    ]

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
        self._release_on_answer = False
        self._reconcile_bound = False
        self._changed = False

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
                yield Static(initial_body, id="card-body", markup=False)
            with Horizontal(id="card-actions"):
                if self._is_decision_card():
                    yield Button("Answer [a]", id="btn-answer", variant="primary", disabled=True)
                    yield Button("Defer [d]", id="btn-defer", disabled=True)
                    yield Button("Request Reconcile [c]", id="btn-reconcile", disabled=True)
                if c.report_path:
                    yield Button("View Report [v]", id="btn-report")
                yield Button("Close [q/Esc]", id="btn-close")
            yield Static("", id="reconcile-hint")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)
        if self._needs_live_detail():
            self._load_live_detail()

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = card_detail_min_size()
        too_small = is_below_min_size(width, height, min_size)
        dialog = self.query_one("#card-dialog", Vertical)
        notice = self.query_one("#modal-too-small", Static)
        if too_small:
            notice.update(format_too_small_message(min_size, width, height, action="close"))
            dialog.display = False
            notice.display = True
        else:
            notice.display = False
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

    @work(thread=True, exclusive=True)
    def _load_live_detail(self) -> None:
        c = self._card
        if c.owner != "(main)" or c.is_warning:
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

        can_decide = False
        reconcile_bound = False
        if self._is_decision_card():
            try:
                can_decide = check_hold_open(self._config, c.id, tracker=self._tracker)
            except CliError:
                can_decide = False
            if can_decide:
                reconcile_bound = check_binding(
                    self._config, RECONCILE_SOURCE_ID, tracker=self._tracker
                )

        release_on_answer = should_release_on_answer(self._config, c.id, detail)

        self.app.call_from_thread(
            self._apply_live_detail,
            detail,
            notice,
            notice_is_error,
            can_decide,
            release_on_answer,
            reconcile_bound,
        )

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
        detail: TaskDetail | None,
        notice: str,
        notice_is_error: bool,
        can_decide: bool,
        release_on_answer: bool,
        reconcile_bound: bool,
    ) -> None:
        self._detail = detail
        self._can_decide = can_decide
        self._release_on_answer = release_on_answer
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
            self.query_one("#card-body", Static).update(self._format_live_detail(detail))
        else:
            self.query_one("#card-body", Static).update(self._render_snapshot_fallback())

        if self._is_decision_card():
            answer_btn = self.query_one("#btn-answer", Button)
            answer_btn.label = (
                "Answer & Resume Work [a]" if release_on_answer else "Answer & Close [a]"
            )
            for bid in ("#btn-answer", "#btn-defer"):
                btn = self.query_one(bid, Button)
                btn.display = can_decide
                btn.disabled = not can_decide
            rec_btn = self.query_one("#btn-reconcile", Button)
            rec_btn.display = can_decide
            rec_btn.disabled = not (can_decide and reconcile_bound)

            hint = self.query_one("#reconcile-hint", Static)
            if can_decide and not reconcile_bound:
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


def format_project_row(
    summary: ProjectBoardSummary,
    *,
    is_current: bool = False,
    name_width: int = 0,
    max_width: int = 72,
) -> str:
    """Format one ProjectsModal row, truncating the status breakdown before the name."""
    name_part = f"{summary.project.name} *" if is_current else summary.project.name
    if max_width > 0 and len(name_part) > max_width:
        if max_width <= 1:
            return name_part[:max_width]
        return name_part[: max_width - 1].rstrip() + "…"

    breakdown = summary.breakdown
    if not breakdown:
        return name_part

    aligned_gap = max(3, (name_width - len(name_part)) + 3)
    if max_width <= 0 or len(name_part) + aligned_gap + len(breakdown) <= max_width:
        return f"{name_part}{' ' * aligned_gap}{breakdown}"

    min_gap = 2
    avail = max_width - len(name_part) - min_gap
    if avail >= len(breakdown):
        return f"{name_part}{' ' * min_gap}{breakdown}"
    if avail >= 4:
        truncated = breakdown[: avail - 1].rstrip(" ·") + "…"
        return f"{name_part}{' ' * min_gap}{truncated}"
    return name_part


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
            yield Button("Close [q/Esc]", id="close-projects")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)
        self._refresh_row_labels(self.size.width)
        if self.query_one("#projects-dialog", Vertical).display:
            self.query_one("#projects-list", ListView).focus()

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)
        self._refresh_row_labels(event.size.width)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = projects_modal_min_size()
        too_small = is_below_min_size(width, height, min_size)
        dialog = self.query_one("#projects-dialog", Vertical)
        notice = self.query_one("#modal-too-small", Static)
        if too_small:
            notice.update(format_too_small_message(min_size, width, height, action="close"))
            dialog.display = False
            notice.display = True
        else:
            was_hidden = not dialog.display
            notice.display = False
            dialog.display = True
            if was_hidden:
                self.query_one("#projects-list", ListView).focus()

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
