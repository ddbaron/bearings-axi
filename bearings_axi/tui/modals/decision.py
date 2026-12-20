"""Decision modal for Answer, Defer, and Request Reconcile actions."""

from __future__ import annotations

from rich.markup import escape as _escape
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static, TextArea

from ...contracts import CliError, DecisionResult, HomeConfig
from ...firstmate import ProcessTracker, submit_answer, submit_defer, submit_reconcile
from ..layout import (
    decision_modal_min_size,
    format_too_small_message,
    is_below_min_size,
)
from .helpers import (
    _guard_check_action,
    _hide_dialog,
    _move_button_focus,
    _plain_label,
    _screen_is_attached,
    _show_dialog,
)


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

    _DISMISS_ACTIONS = frozenset({"cancel", "cancel_if_not_typing"})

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
        self._submitting = False
        self._last_focus = None
        self._guard_active = False

    def compose(self) -> ComposeResult:
        titles = {
            "answer": f"Answer & Close: {self._task_id}",
            "release": f"Answer & Resume Work: {self._task_id}",
            "defer": f"Defer (--until): {self._task_id}",
            "reconcile": f"Request Reconcile: {self._task_id}",
        }
        with Vertical(id="decision-dialog"):
            yield Static(f"[bold]{_escape(titles[self._mode])}[/bold]")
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
                yield Button(_plain_label("Submit"), id="submit-decision", variant="primary")
                yield Button(_plain_label("Cancel [Esc]"), id="cancel-decision")
        yield Static("", id="modal-too-small", markup=False)

    def on_mount(self) -> None:
        self._update_size_guard(self.size.width, self.size.height)

    def on_resize(self, event: events.Resize) -> None:
        self._update_size_guard(event.size.width, event.size.height)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return _guard_check_action(self._guard_active, action, self._DISMISS_ACTIONS)

    def _update_size_guard(self, width: int, height: int) -> None:
        min_size = decision_modal_min_size()
        too_small = is_below_min_size(width, height, min_size)
        self._guard_active = too_small
        dialog = self.query_one("#decision-dialog", Vertical)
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
        if event.button.id == "cancel-decision":
            if not self._submitting:
                self.dismiss(None)
            return
        if event.button.id == "submit-decision":
            self._submit()

    def _set_error(self, message: str) -> None:
        self.query_one("#decision-error", Static).update(message)

    def _submit(self) -> None:
        if self._submitting:
            return
        mode = self._mode
        answer = label = until = reason = note = ""
        if mode in ("answer", "release"):
            answer = self.query_one("#decision-textarea", TextArea).text
            label = self.query_one("#opt-lbl", Input).value
        elif mode == "defer":
            until = self.query_one("#defer-until", Input).value
            reason = self.query_one("#defer-reason", Input).value
        else:
            note = self.query_one("#reconcile-note", Input).value
        self._set_error("")
        self._submitting = True
        self.query_one("#submit-decision", Button).disabled = True
        self.query_one("#cancel-decision", Button).disabled = True
        self._run_submit(mode, answer, label, until, reason, note)

    @work(thread=True, exclusive=True)
    def _run_submit(
        self,
        mode: str,
        answer: str,
        label: str,
        until: str,
        reason: str,
        note: str,
    ) -> None:
        if not _screen_is_attached(self):
            return
        result: DecisionResult | None = None
        error_message = ""
        try:
            if mode in ("answer", "release"):
                result = submit_answer(
                    self._config,
                    self._task_id,
                    answer=answer,
                    label=label,
                    release=(mode == "release"),
                    tracker=self._tracker,
                )
            elif mode == "defer":
                result = submit_defer(
                    self._config,
                    self._task_id,
                    until=until,
                    reason=reason,
                    tracker=self._tracker,
                )
            else:
                result = submit_reconcile(
                    self._config,
                    self._task_id,
                    note=note,
                    tracker=self._tracker,
                )
        except CliError as exc:
            error_message = exc.message
        except Exception as exc:
            error_message = f"Decision failed: {exc}"
        if not _screen_is_attached(self):
            return
        try:
            app = self.app
        except Exception:
            return
        try:
            app.call_from_thread(self._apply_submit_result, result, error_message)
        except RuntimeError:
            return

    def _apply_submit_result(self, result: DecisionResult | None, error_message: str) -> None:
        if not _screen_is_attached(self):
            return
        self._submitting = False
        self.query_one("#submit-decision", Button).disabled = False
        self.query_one("#cancel-decision", Button).disabled = False
        if error_message:
            self._set_error(error_message)
            return
        self.dismiss(result)

    def _is_text_input_focused(self) -> bool:
        return isinstance(self.focused, (Input, TextArea))

    def action_cancel(self) -> None:
        if not self._submitting:
            self.dismiss(None)

    def action_cancel_if_not_typing(self) -> None:
        if self._submitting:
            return
        if (
            not self._is_text_input_focused()
            or not self.query_one("#decision-dialog", Vertical).display
        ):
            self.dismiss(None)

    def action_prev_button(self) -> None:
        if not self._is_text_input_focused():
            _move_button_focus(self, "decision-buttons", -1)

    def action_next_button(self) -> None:
        if not self._is_text_input_focused():
            _move_button_focus(self, "decision-buttons", 1)
