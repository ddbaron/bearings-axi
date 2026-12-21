"""Path display helpers shared by the CLI, context probe, and hook setup."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def display_path(path: Path) -> str:
    """Format a path with the user's home directory collapsed to ~."""
    try:
        home = Path.home().resolve()
        resolved = path.resolve()
        if resolved == home:
            return "~"
        if resolved.is_relative_to(home):
            return f"~/{resolved.relative_to(home)}"
    except (OSError, RuntimeError, ValueError):
        pass
    return str(path)


def executable_path() -> str:
    """Return the current executable path with home directory collapsed to ~."""
    return display_path(Path(os.path.abspath(sys.argv[0])))
