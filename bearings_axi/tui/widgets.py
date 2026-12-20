"""Textual widgets for the bearings-axi 4-column Kanban board."""

from __future__ import annotations

from rich.markup import escape as _escape
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.message import Message
from textual.widgets import Static

from ..board import empty_state_message
from ..contracts import COLUMN_LABELS, BoardView, Card


class KanbanCard(Static, can_focus=True):
    """Focusable, clickable Kanban card representing one task or warning."""

    DEFAULT_CSS = """
    KanbanCard {
        border: round $panel-lighten-2;
        background: $surface;
        padding: 0 1;
        margin: 0 0 1 0;
        height: auto;
    }
    KanbanCard:focus {
        border: heavy $accent;
        background: $boost;
    }
    KanbanCard.warning-card {
        border: round $warning;
        background: $warning-darken-3;
    }
    KanbanCard.warning-card:focus {
        border: heavy $warning;
    }
    """

    class Selected(Message):
        """Posted when a card is activated by click or Enter."""

        def __init__(self, card: Card) -> None:
            super().__init__()
            self.card = card

    def __init__(self, card: Card, *, col_index: int, card_index: int) -> None:
        self.card = card
        self.col_index = col_index
        self.card_index = card_index
        classes = "warning-card" if card.is_warning else ""
        super().__init__(self._format_label(), classes=classes)

    def _format_label(self) -> str:
        c = self.card
        badges: list[str] = []
        if c.is_warning:
            badges.append("[bold yellow]NEEDS REPAIR[/bold yellow]")
        if c.also_underway:
            badges.append("[cyan]also underway[/cyan]")
        if c.has_captain_hold and c.column != "captains_call":
            badges.append("[magenta]captain hold[/magenta]")
        if c.owner and c.owner != "(main)":
            badges.append(f"[blue]@{_escape(c.owner)}[/blue]")
        if c.project:
            badges.append(f"[green]{_escape(c.project)}[/green]")
        elif c.repo:
            badges.append(f"[green]{_escape(c.repo)}[/green]")
        if c.state and c.column == "underway":
            badges.append(f"[dim]{_escape(c.state)}[/dim]")
        if c.filed and c.column == "charted_next" and not c.is_warning:
            badges.append(f"[dim]{_escape(c.filed)}[/dim]")
        if c.artifact and c.column == "landed" and c.artifact != "-":
            art_short = c.artifact if len(c.artifact) <= 36 else c.artifact[:35] + "…"
            badges.append(f"[dim]{_escape(art_short)}[/dim]")

        header = f"[bold]{_escape(c.id)}[/bold]"
        if badges:
            header += "  " + " · ".join(badges)
        title = c.title if len(c.title) <= 96 else c.title[:95] + "…"
        return f"{header}\n{_escape(title)}"

    def on_click(self) -> None:
        self.focus()
        self.post_message(self.Selected(self.card))


class KanbanColumn(VerticalScroll):
    """One vertical Kanban column with header, cards, or canonical empty state."""

    DEFAULT_CSS = """
    KanbanColumn {
        width: 1fr;
        height: 1fr;
        border: solid $panel;
        padding: 0 1;
        margin: 0 0 0 0;
    }
    KanbanColumn > .col-header {
        text-style: bold;
        padding: 0 0 1 0;
        color: $text;
        border-bottom: solid $panel-lighten-1;
        margin-bottom: 1;
    }
    KanbanColumn > .col-empty {
        color: $text-muted;
        padding: 1 0;
    }
    """

    def __init__(self, column_key: str, col_index: int, **kwargs: object) -> None:
        super().__init__(id=f"col-{column_key}", **kwargs)
        self.column_key = column_key
        self.col_index = col_index
        self.cards: list[KanbanCard] = []

    def compose(self) -> ComposeResult:
        label = COLUMN_LABELS.get(self.column_key, self.column_key)
        yield Static(f"{label} (0)", classes="col-header", id=f"hdr-{self.column_key}")

    def populate(self, board: BoardView) -> None:
        """Replace column contents with cards from board."""
        # Remove existing cards and empty placeholders
        for child in list(self.children):
            if child.id != f"hdr-{self.column_key}":
                child.remove()
        self.cards.clear()

        col_cards = board.columns[self.column_key]
        label = COLUMN_LABELS.get(self.column_key, self.column_key)
        count = board.counts.get(self.column_key, len(col_cards))
        header_text = f"{label} ({count})"
        if self.column_key == "charted_next" and board.counts.get("warnings", 0) > 0:
            header_text += f" [bold yellow]+{board.counts['warnings']} warn[/bold yellow]"
        header = self.query_one(f"#hdr-{self.column_key}", Static)
        header.update(header_text)

        if not col_cards:
            self.mount(Static(empty_state_message(board, self.column_key), classes="col-empty"))
            return

        for idx, card in enumerate(col_cards):
            widget = KanbanCard(card, col_index=self.col_index, card_index=idx)
            self.cards.append(widget)
            self.mount(widget)


class FleetStatusBar(Static):
    """Compact status bar summarizing fleet freshness, coverage, omissions, and filters."""

    DEFAULT_CSS = """
    FleetStatusBar {
        height: auto;
        background: $panel;
        color: $text;
        padding: 0 1;
        border-top: solid $panel-lighten-1;
    }
    """

    def update_status(
        self,
        board: BoardView | None,
        *,
        refresh_seconds: int,
        refreshing: bool,
        project_filter: str | None,
        owner_filter: str | None,
        query_filter: str,
        all_decisions: bool,
    ) -> None:
        if board is None:
            state = "Loading snapshot…" if refreshing else "No snapshot loaded"
            self.update(state)
            return

        parts: list[str] = [f"[bold]{_escape(board.home)}[/bold]"]
        if board.generated:
            parts.append(f"at {_escape(board.generated)}")

        if board.proven_clear:
            parts.append("[green]coverage: clear[/green]")
        else:
            parts.append(f"coverage: {board.contributions_checked}/{board.contributions_known}")

        if board.secondmates:
            mate_str = ", ".join(
                f"{_escape(m.id)}:{_escape(m.freshness)}" for m in board.secondmates[:4]
            )
            parts.append(f"mates: {mate_str}")

        if board.omitted:
            parts.append(f"omitted: {len(board.omitted)}")

        filters: list[str] = []
        if project_filter:
            filters.append(f"project={_escape(project_filter)}")
        if owner_filter:
            filters.append(f"home={_escape(owner_filter)}")
        if query_filter:
            filters.append(f"/{_escape(query_filter)}")
        if all_decisions:
            filters.append("all-decisions")
        if filters:
            parts.append("[cyan]" + " ".join(filters) + "[/cyan]")

        if refreshing:
            parts.append("[yellow]refreshing…[/yellow]")
        elif refresh_seconds > 0:
            parts.append(f"auto {refresh_seconds}s")
        else:
            parts.append("manual")

        self.update("  |  ".join(parts))
