"""Read-only parser for Firstmate's data/projects.md registry.

Mirrors the exact line grammar owned by bin/fm-project-mode.sh without invoking
any subprocess or mutating any file.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from .contracts import ProjectEntry

_KNOWN_MODES = frozenset({"no-mistakes", "direct-PR", "local-only", "no-mistakes-prod-only"})
_KNOWN_FORGES = frozenset({"none", "gerrit", "forgejo", "external"})
_KNOWN_PR = frozenset({"auto", "manual"})
_ADDED_RE = re.compile(r"\s*\(added\s+([^)]+)\)\s*$")


def _parse_bracket_tokens(bracket_content: str) -> tuple[str, str, bool, str, str, str]:
    raw_mode = "no-mistakes"
    yolo = False
    branch_prefix = "fm/"
    forge = "none"
    pr = "auto"

    for token in bracket_content.split():
        if token == "+yolo":
            yolo = True
        elif token.startswith("branch="):
            branch_prefix = token[len("branch=") :]
        elif token.startswith("forge="):
            val = token[len("forge=") :]
            if val in _KNOWN_FORGES:
                forge = val
        elif token.startswith("pr="):
            val = token[len("pr=") :]
            if val in _KNOWN_PR:
                pr = val
        elif "=" not in token and token in _KNOWN_MODES:
            raw_mode = token

    mode = "no-mistakes" if raw_mode == "no-mistakes-prod-only" else raw_mode
    if forge in ("gerrit", "external"):
        yolo = False
    return mode, raw_mode, yolo, branch_prefix, forge, pr


def parse_projects_text(text: str) -> tuple[ProjectEntry, ...]:
    """Parse data/projects.md markdown bullets into ProjectEntry records."""
    entries: list[ProjectEntry] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.startswith("- "):
            continue
        rest = line[2:]
        if not rest.strip():
            continue

        # Name ends at the first " [" or " - ".
        idx_bracket = rest.find(" [")
        idx_dash = rest.find(" - ")

        bracket_content = ""
        desc_part = ""

        if idx_bracket != -1 and (idx_dash == -1 or idx_bracket < idx_dash):
            name = rest[:idx_bracket].strip()
            after_open = rest[idx_bracket + 2 :]
            close_idx = after_open.find("]")
            if close_idx == -1:
                continue
            bracket_content = after_open[:close_idx].strip()
            after_close = after_open[close_idx + 1 :]
            if after_close.startswith(" - "):
                desc_part = after_close[3:].strip()
            else:
                desc_part = after_close.strip()
        elif idx_dash != -1:
            name = rest[:idx_dash].strip()
            desc_part = rest[idx_dash + 3 :].strip()
        else:
            name = rest.strip()

        if not name:
            continue

        added: str | None = None
        match = _ADDED_RE.search(desc_part)
        if match:
            added = match.group(1).strip()
            desc_part = desc_part[: match.start()].strip()

        mode, raw_mode, yolo, branch_prefix, forge, pr = _parse_bracket_tokens(bracket_content)
        entries.append(
            ProjectEntry(
                name=name,
                mode=mode,
                raw_mode=raw_mode,
                yolo=yolo,
                branch_prefix=branch_prefix,
                forge=forge,
                pr=pr,
                description=desc_part,
                added=added,
            )
        )
    return tuple(entries)


def load_projects(data_dir: Path) -> tuple[ProjectEntry, ...]:
    """Read data/projects.md if present; return empty tuple when absent."""
    registry = data_dir / "projects.md"
    if not registry.is_file():
        return ()
    try:
        text = registry.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    return parse_projects_text(text)


def normalize_repo_to_project(
    repo: str | None,
    projects: Sequence[ProjectEntry],
) -> str | None:
    """Map a snapshot repo string (bare name or absolute path) to a project name."""
    if not repo:
        return None
    cleaned = repo.strip()
    if not cleaned or cleaned == "-":
        return None

    by_name = {p.name: p.name for p in projects}
    lower_map = {p.name.lower(): p.name for p in projects}
    if cleaned in by_name:
        return by_name[cleaned]

    # Basename match for absolute or relative paths like /Users/ddbaron/naventix/bearings-axi
    basename = Path(cleaned.rstrip("/")).name
    if basename in by_name:
        return by_name[basename]

    # Case-insensitive fallback against registered project names
    if cleaned.lower() in lower_map:
        return lower_map[cleaned.lower()]
    if basename.lower() in lower_map:
        return lower_map[basename.lower()]
    if basename.lower().endswith(".git"):
        stripped = basename[:-4]
        if stripped in by_name:
            return by_name[stripped]
        if stripped.lower() in lower_map:
            return lower_map[stripped.lower()]
        return stripped or cleaned

    return basename or cleaned
