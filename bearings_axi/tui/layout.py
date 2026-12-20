"""Layout-derived minimum terminal dimensions for bearings-axi TUI views."""

from __future__ import annotations

import math

from ..contracts import VALID_COLUMNS

# Kanban board geometry (matches widgets.py / app.py CSS):
# Each KanbanColumn has 2 border cols + 2 padding cols + 1 scrollbar col = 5 cols.
# Each KanbanCard inside it has 2 border cols + 2 padding cols + 16 readable text cols = 20 cols.
_COL_CHROME_X = 5
_CARD_CHROME_X = 4
_CARD_MIN_CONTENT_X = 16
MIN_COLUMN_WIDTH = _COL_CHROME_X + _CARD_CHROME_X + _CARD_MIN_CONTENT_X  # 25 cols

# Vertical board geometry:
# Header (1) + column border (2) + column header with padding/border/margin (4)
# + 2 readable cards (2 * 5 rows) + FleetStatusBar (2) + Footer (1) = 20 rows.
_HEADER_ROWS = 1
_COL_BORDER_Y = 2
_COL_HEADER_ROWS = 4
_MIN_VISIBLE_CARDS = 2
_CARD_MIN_ROWS = 5
_STATUS_BAR_ROWS = 2
_FOOTER_ROWS = 1

# Modal chrome geometry (border: thick = 2, padding: 1 2 = 4 cols / 2 rows):
_MODAL_CHROME_X = 6
_MODAL_CHROME_Y = 4

# Card detail modal inner minimums (dialog is 90% width x 88% height):
_DETAIL_MIN_INNER_X = 102
_DETAIL_WIDTH_RATIO = 0.90
_DETAIL_TITLE_ROWS = 2
_DETAIL_TITLE_MARGIN_ROWS = 1
_DETAIL_META_ROWS = 3
_DETAIL_META_MARGIN_ROWS = 1
_DETAIL_SCROLL_MIN_ROWS = 9  # 2 border + 2 pad + 2 margin + 3 visible body lines
_DETAIL_ACTIONS_ROWS = 4  # 3 button rows + 1 margin
_DETAIL_HEIGHT_RATIO = 0.88

# Recurring detail modal inner minimums (dialog is 90% width x 85% height):
_RECURRING_DETAIL_MIN_INNER_X = 54
_RECURRING_DETAIL_WIDTH_RATIO = 0.90
_RECURRING_DETAIL_TITLE_ROWS = 2
_RECURRING_DETAIL_TITLE_MARGIN_ROWS = 1
_RECURRING_DETAIL_META_ROWS = 2
_RECURRING_DETAIL_META_MARGIN_ROWS = 1
_RECURRING_DETAIL_SCROLL_MIN_ROWS = 9
_RECURRING_DETAIL_BUTTON_ROWS = 3
_RECURRING_DETAIL_HEIGHT_RATIO = 0.85

# Recurring list modal inner minimums (dialog is max-width 94% x 78% height):
_RECURRING_MODAL_MIN_INNER_X = 44
_RECURRING_MODAL_WIDTH_RATIO = 0.94
_RECURRING_MODAL_HEADER_ROWS = 2
_RECURRING_MODAL_NOTICE_ROWS = 2
_RECURRING_MODAL_NOTICE_MARGIN_ROWS = 2
_RECURRING_MODAL_LIST_MIN_ROWS = 7
_RECURRING_MODAL_BUTTON_ROWS = 3
_RECURRING_MODAL_HEIGHT_RATIO = 0.78

# Projects modal inner minimums (dialog is max-width 92% x 75% height):
_PROJECTS_MIN_INNER_X = 44
_PROJECTS_WIDTH_RATIO = 0.92
_PROJECTS_HEADER_ROWS = 1
_PROJECTS_LIST_MIN_ROWS = 7  # 2 border + 2 margin + 3 visible rows
_PROJECTS_BUTTON_ROWS = 3
_PROJECTS_HEIGHT_RATIO = 0.75

# Decision modal geometry (dialog max-width 92% width, max-height 85% height):
_DECISION_WIDTH_RATIO = 0.92
_DECISION_HEIGHT_RATIO = 0.85
_DECISION_MIN_INNER_X = 54
_DECISION_TITLE_ROWS = 2
_DECISION_NOTE_ROWS = 4
_DECISION_LABEL_ROWS = 2
_DECISION_TEXTAREA_ROWS = 8
_DECISION_INPUT_ROWS = 3
_DECISION_ERROR_ROWS = 1
_DECISION_MARGIN_ROWS = 4
_DECISION_BUTTON_ROWS = 3

# Scout report modal geometry (dialog width 90%, height 85%):
_SCOUT_WIDTH_RATIO = 0.90
_SCOUT_HEIGHT_RATIO = 0.85
_SCOUT_MIN_INNER_X = 44
_SCOUT_TITLE_ROWS = 2
_SCOUT_SCROLL_MIN_ROWS = 7
_SCOUT_SCROLL_MARGIN_ROWS = 2
_SCOUT_BUTTON_ROWS = 3


def board_min_size(column_count: int = len(VALID_COLUMNS)) -> tuple[int, int]:
    """Return (min_width, min_height) derived from the Kanban board layout."""
    min_width = column_count * MIN_COLUMN_WIDTH
    min_height = (
        _HEADER_ROWS
        + _COL_BORDER_Y
        + _COL_HEADER_ROWS
        + (_MIN_VISIBLE_CARDS * _CARD_MIN_ROWS)
        + _STATUS_BAR_ROWS
        + _FOOTER_ROWS
    )
    return (min_width, min_height)


def card_detail_min_size() -> tuple[int, int]:
    """Return (min_width, min_height) derived from the CardDetailModal layout."""
    min_width = math.ceil((_DETAIL_MIN_INNER_X + _MODAL_CHROME_X) / _DETAIL_WIDTH_RATIO)
    inner_h = (
        _DETAIL_TITLE_ROWS
        + _DETAIL_TITLE_MARGIN_ROWS
        + _DETAIL_META_ROWS
        + _DETAIL_META_MARGIN_ROWS
        + _DETAIL_SCROLL_MIN_ROWS
        + _DETAIL_ACTIONS_ROWS
        + _MODAL_CHROME_Y
    )
    min_height = math.ceil(inner_h / _DETAIL_HEIGHT_RATIO)
    return (min_width, min_height)


def recurring_detail_min_size() -> tuple[int, int]:
    """Return (min_width, min_height) derived from the RecurringDetailModal layout."""
    min_width = math.ceil(
        (_RECURRING_DETAIL_MIN_INNER_X + _MODAL_CHROME_X) / _RECURRING_DETAIL_WIDTH_RATIO
    )
    inner_h = (
        _RECURRING_DETAIL_TITLE_ROWS
        + _RECURRING_DETAIL_TITLE_MARGIN_ROWS
        + _RECURRING_DETAIL_META_ROWS
        + _RECURRING_DETAIL_META_MARGIN_ROWS
        + _RECURRING_DETAIL_SCROLL_MIN_ROWS
        + _RECURRING_DETAIL_BUTTON_ROWS
        + _MODAL_CHROME_Y
    )
    min_height = math.ceil(inner_h / _RECURRING_DETAIL_HEIGHT_RATIO)
    return (min_width, min_height)


def recurring_modal_min_size() -> tuple[int, int]:
    """Return (min_width, min_height) derived from the RecurringModal layout."""
    min_width = math.ceil(
        (_RECURRING_MODAL_MIN_INNER_X + _MODAL_CHROME_X) / _RECURRING_MODAL_WIDTH_RATIO
    )
    inner_h = (
        _RECURRING_MODAL_HEADER_ROWS
        + _RECURRING_MODAL_NOTICE_ROWS
        + _RECURRING_MODAL_NOTICE_MARGIN_ROWS
        + _RECURRING_MODAL_LIST_MIN_ROWS
        + _RECURRING_MODAL_BUTTON_ROWS
        + _MODAL_CHROME_Y
    )
    min_height = math.ceil(inner_h / _RECURRING_MODAL_HEIGHT_RATIO)
    return (min_width, min_height)


def projects_modal_min_size() -> tuple[int, int]:
    """Return (min_width, min_height) derived from the ProjectsModal layout."""
    min_width = math.ceil((_PROJECTS_MIN_INNER_X + _MODAL_CHROME_X) / _PROJECTS_WIDTH_RATIO)
    inner_h = (
        _PROJECTS_HEADER_ROWS + _PROJECTS_LIST_MIN_ROWS + _PROJECTS_BUTTON_ROWS + _MODAL_CHROME_Y
    )
    min_height = math.ceil(inner_h / _PROJECTS_HEIGHT_RATIO)
    return (min_width, min_height)


def decision_modal_min_size() -> tuple[int, int]:
    """Return (min_width, min_height) derived from the DecisionModal layout."""
    min_width = math.ceil((_DECISION_MIN_INNER_X + _MODAL_CHROME_X) / _DECISION_WIDTH_RATIO)
    inner_h = (
        _DECISION_TITLE_ROWS
        + _DECISION_NOTE_ROWS
        + _DECISION_LABEL_ROWS
        + _DECISION_TEXTAREA_ROWS
        + _DECISION_INPUT_ROWS
        + _DECISION_ERROR_ROWS
        + _DECISION_MARGIN_ROWS
        + _DECISION_BUTTON_ROWS
        + _MODAL_CHROME_Y
    )
    min_height = math.ceil(inner_h / _DECISION_HEIGHT_RATIO)
    return (min_width, min_height)


def scout_report_min_size() -> tuple[int, int]:
    """Return (min_width, min_height) derived from the ScoutReportModal layout."""
    min_width = math.ceil((_SCOUT_MIN_INNER_X + _MODAL_CHROME_X) / _SCOUT_WIDTH_RATIO)
    inner_h = (
        _SCOUT_TITLE_ROWS
        + _SCOUT_SCROLL_MIN_ROWS
        + _SCOUT_SCROLL_MARGIN_ROWS
        + _SCOUT_BUTTON_ROWS
        + _MODAL_CHROME_Y
    )
    min_height = math.ceil(inner_h / _SCOUT_HEIGHT_RATIO)
    return (min_width, min_height)


def is_below_min_size(
    have_width: int,
    have_height: int,
    min_size: tuple[int, int],
) -> bool:
    """Return True when the terminal is narrower or shorter than min_size."""
    need_w, need_h = min_size
    return have_width < need_w or have_height < need_h


def format_too_small_message(
    min_size: tuple[int, int],
    have_width: int,
    have_height: int,
    *,
    action: str = "quit",
) -> str:
    """Format the centered small-terminal warning using plain 'x'."""
    need_w, need_h = min_size
    return (
        f"Terminal too small: need {need_w}x{need_h}, have {have_width}x{have_height}. "
        f"Enlarge the window or press q to {action}."
    )
