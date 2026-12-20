"""Modal screens for card details, decisions, projects drawer, and scout reports."""

from __future__ import annotations

from collections.abc import Sequence

from textual import work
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
    ProjectEntry,
    TaskDetail,
)
from ..firstmate import (
    ProcessTracker,
    check_binding,
    check_hold_open,
    fetch_task_detail,
    read_scout_report,
    submit_answer,
    submit_defer,
    submit_reconcile,
)


class ScoutReportModal(ModalScreen[None]):
    """Read-only bounded preview of a linked scout report."""

    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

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
            yield Button("Close [Esc]", id="close-report", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-report":
            self.dismiss(None)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)


class DecisionModal(ModalScreen[DecisionResult | None]):
    """Modal form for Answer, Answer & Release, Defer (--until), or Request Reconcile."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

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
            "answer": f"Answer (Close) — {self._task_id}",
            "release": f"Answer & Release — {self._task_id}",
            "defer": f"Defer (--until) — {self._task_id}",
            "reconcile": f"Request Reconcile — {self._task_id}",
        }
        with Vertical(id="decision-dialog"):
            yield Static(f"[bold]{titles[self._mode]}[/bold]")
            if self._mode in ("answer", "release"):
                yield Static(
                    "Enter full decision words (bare option letters without text are rejected "
                    "when hold-answer-words is enabled).",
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

    def action_cancel(self) -> None:
        self.dismiss(None)


class CardDetailModal(ModalScreen[bool]):
    """Full card detail view with live fm-tasks-axi.sh show and guarded decision actions."""

    BINDINGS = [
        Binding("escape", "close_modal", "Close"),
        Binding("a", "open_answer", "Answer"),
        Binding("r", "open_release", "Release"),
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
    #card-meta {
        color: $text-muted;
        margin-bottom: 1;
    }
    #card-notice {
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
        color: $text-muted;
        margin-top: 1;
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
        self._reconcile_bound = False
        self._changed = False

    def compose(self) -> ComposeResult:
        c = self._card
        col_label = COLUMN_LABELS.get(c.column, c.column)
        proj_label = c.project or c.repo or "Unassigned"
        if c.project and c.project in self._projects:
            proj_label += f" [{self._projects[c.project].posture_badge}]"

        with Vertical(id="card-dialog"):
            yield Static(f"{c.id} — {c.title}", id="card-title", markup=False)
            yield Static(
                f"Column: {col_label}  |  Owner: {c.owner}  |  Kind: {c.kind or '-'}  |  "
                f"Project: {proj_label}",
                id="card-meta",
                markup=False,
            )
            yield Static("", id="card-notice", markup=False)
            with VerticalScroll(id="card-scroll"):
                yield Static(self._render_snapshot_fallback(), id="card-body", markup=False)
            with Horizontal(id="card-actions"):
                yield Button("Answer [a]", id="btn-answer", variant="primary", disabled=True)
                yield Button("Answer & Release [r]", id="btn-release", disabled=True)
                yield Button("Defer [d]", id="btn-defer", disabled=True)
                yield Button("Request Reconcile [c]", id="btn-reconcile", disabled=True)
                if c.report_path:
                    yield Button("View Report [v]", id="btn-report")
                yield Button("Close [Esc]", id="btn-close")
            yield Static("", id="reconcile-hint")

    def on_mount(self) -> None:
        self._load_live_detail()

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
        detail: TaskDetail | None = None
        try:
            detail = fetch_task_detail(self._config, c.id, tracker=self._tracker)
        except CliError as exc:
            notice = f"Live detail unavailable ({exc.message}); showing snapshot data."

        can_decide = False
        reconcile_bound = False
        if c.column == COLUMN_CAPTAINS_CALL:
            try:
                can_decide = check_hold_open(self._config, c.id, tracker=self._tracker)
            except CliError:
                can_decide = False
            if can_decide:
                reconcile_bound = check_binding(
                    self._config, RECONCILE_SOURCE_ID, tracker=self._tracker
                )

        self.app.call_from_thread(
            self._apply_live_detail, detail, notice, can_decide, reconcile_bound
        )

    def _apply_live_detail(
        self,
        detail: TaskDetail | None,
        notice: str,
        can_decide: bool,
        reconcile_bound: bool,
    ) -> None:
        self._detail = detail
        self._can_decide = can_decide
        self._reconcile_bound = reconcile_bound

        if notice:
            self.query_one("#card-notice", Static).update(notice)

        if detail is not None:
            lines: list[str] = []
            if detail.hold_reason:
                lines.append(f"Hold reason:\n{detail.hold_reason}\n")
            meta_bits = [
                f"state={detail.state or '-'}",
                f"held={detail.held}",
                f"hold_kind={detail.hold_kind or '-'}",
                f"hold_until={detail.hold_until or '-'}",
                f"blocked_by={detail.blocked_by or '-'}",
                f"created={detail.created or '-'}",
            ]
            if detail.closed:
                meta_bits.append(f"closed={detail.closed}")
            lines.append(" | ".join(meta_bits))
            if detail.deps:
                lines.append("Deps: " + ", ".join(detail.deps))
            if detail.links:
                lines.append("Links: " + ", ".join(detail.links))
            if self._card.pr_url:
                lines.append(f"PR: {self._card.pr_url}")
            if self._card.report_path:
                lines.append(f"Scout report: {self._card.report_path}")
            if detail.body:
                lines.append("\n" + detail.body)
            self.query_one("#card-body", Static).update("\n".join(lines))

        self.query_one("#btn-answer", Button).disabled = not can_decide
        self.query_one("#btn-release", Button).disabled = not can_decide
        self.query_one("#btn-defer", Button).disabled = not can_decide
        self.query_one("#btn-reconcile", Button).disabled = not (can_decide and reconcile_bound)

        hint = self.query_one("#reconcile-hint", Static)
        if can_decide and not reconcile_bound:
            hint.update(
                f"Reconcile disabled: bind once with "
                f"`fm-captain-hold.sh bind {RECONCILE_SOURCE_ID} --any-origin`."
            )
        elif can_decide and reconcile_bound:
            hint.update("Reconcile note: Firstmate picks up reconcile requests on its next check.")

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
            self._open_decision_modal("answer")
        elif bid == "btn-release":
            self._open_decision_modal("release")
        elif bid == "btn-defer":
            self._open_decision_modal("defer")
        elif bid == "btn-reconcile":
            self._open_decision_modal("reconcile")
        elif bid == "btn-report":
            self.action_preview_report()

    def action_close_modal(self) -> None:
        self.dismiss(self._changed)

    def action_open_answer(self) -> None:
        self._open_decision_modal("answer")

    def action_open_release(self) -> None:
        self._open_decision_modal("release")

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
            self.query_one("#card-notice", Static).update(exc.message)
            return
        self.app.push_screen(ScoutReportModal(self._card.id, content, truncated))


class ProjectsModal(ModalScreen[str | None]):
    """Projects drawer/picker listing registered projects and active card counts."""

    BINDINGS = [Binding("escape", "cancel", "Close")]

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
    """

    def __init__(
        self,
        projects: Sequence[ProjectEntry],
        card_counts: dict[str, int],
        current_project: str | None,
    ) -> None:
        super().__init__()
        self._projects = list(projects)
        self._card_counts = card_counts
        self._current = current_project
        self._choices: list[str | None] = [None] + [p.name for p in self._projects]

    def compose(self) -> ComposeResult:
        with Vertical(id="projects-dialog"):
            yield Static("[bold]Projects[/bold]  (Enter to filter, Esc to cancel)")
            items: list[ListItem] = [ListItem(Label("All projects (clear filter)"))]
            for proj in self._projects:
                count = self._card_counts.get(proj.name, 0)
                marker = " *" if proj.name == self._current else ""
                items.append(
                    ListItem(
                        Label(
                            f"{proj.name}{marker}  [{proj.posture_badge}]  ({count} cards)",
                            markup=False,
                        )
                    )
                )
            yield ListView(*items, id="projects-list")
            yield Button("Close [Esc]", id="close-projects")

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        idx = event.list_view.index
        if idx is not None and 0 <= idx < len(self._choices):
            self.dismiss(self._choices[idx])

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-projects":
            self.dismiss(self._current)

    def action_cancel(self) -> None:
        self.dismiss(self._current)
