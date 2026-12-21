"""Compatibility exports for session-start hooks and context."""

from __future__ import annotations

from .context import MAX_CONTEXT_CAPTAINS_CALL, MAX_CONTEXT_SUMMARY_CHARS, context_document
from .paths import display_path, executable_path
from .setup import (
    HOOK_OUTER_TIMEOUT_SECONDS,
    _read_snapshot,
    _write_text,
    run_setup,
)

__all__ = [
    "HOOK_OUTER_TIMEOUT_SECONDS",
    "MAX_CONTEXT_CAPTAINS_CALL",
    "MAX_CONTEXT_SUMMARY_CHARS",
    "_read_snapshot",
    "_write_text",
    "context_document",
    "display_path",
    "executable_path",
    "run_setup",
]
