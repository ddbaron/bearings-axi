#!/usr/bin/env python3
"""Verify that .agents/skills/bearings-axi/SKILL.md and README.md stay in sync with the CLI."""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bearings_axi._version import VERSION  # noqa: E402
from bearings_axi.cli import _COMMAND_SPECS, _SUBCOMMAND_HELP, valid_flags_for  # noqa: E402


def check_drift(repo_root: Path = REPO_ROOT) -> list[str]:
    """Return a list of drift errors between CLI specs, SKILL.md, and README.md."""
    errors: list[str] = []
    skill_path = repo_root / ".agents" / "skills" / "bearings-axi" / "SKILL.md"
    readme_path = repo_root / "README.md"

    if not skill_path.is_file():
        return [f"Missing skill file: {skill_path}"]
    if not readme_path.is_file():
        return [f"Missing README file: {readme_path}"]

    skill_text = skill_path.read_text(encoding="utf-8")
    readme_text = readme_path.read_text(encoding="utf-8")

    # 1. Every CLI subcommand and flag must appear in SKILL.md
    for cmd in sorted(_COMMAND_SPECS):
        pattern = (
            r"\bbearings-axi\s+setup\s+hooks\b"
            if cmd == "setup"
            else rf"\bbearings-axi\s+{re.escape(cmd)}\b"
        )
        if not re.search(pattern, skill_text):
            errors.append(f"SKILL.md is missing command documentation for `{cmd}`.")
        for flag in valid_flags_for(cmd):
            if flag not in skill_text:
                errors.append(f"SKILL.md is missing flag `{flag}` (from `{cmd}`).")
        help_text = _SUBCOMMAND_HELP.get(cmd, "")
        if "Examples:" not in help_text:
            errors.append(f"CLI --help for `{cmd}` is missing an Examples section.")

    # 2. SKILL.md must include non-global-install command form (uvx)
    if "uvx bearings-axi" not in skill_text:
        errors.append("SKILL.md is missing non-global-install `uvx bearings-axi` command form.")

    # 3. SKILL.md must document bare version output (not 'bearings-axi <version>')
    if "bearings-axi <version>" in skill_text:
        errors.append("SKILL.md still describes prefixed `bearings-axi <version>` output.")

    # 4. README.md must mention SKILL.md, setup hooks, and pin install URLs to v{VERSION}
    if ".agents/skills/bearings-axi/SKILL.md" not in readme_text:
        errors.append("README.md does not reference `.agents/skills/bearings-axi/SKILL.md`.")
    if "bearings-axi setup hooks" not in readme_text:
        errors.append("README.md does not document `bearings-axi setup hooks`.")
    expected_tag = f"v{VERSION}"
    expected_git = f"git+https://github.com/ddbaron/bearings-axi@{expected_tag}"
    expected_skill = (
        f"https://github.com/ddbaron/bearings-axi/tree/{expected_tag}/.agents/skills/bearings-axi"
    )
    if expected_git not in readme_text:
        errors.append(f"README.md is missing pinned GitHub install `{expected_git}`.")
    if expected_skill not in readme_text:
        errors.append(f"README.md is missing pinned skill install `{expected_skill}`.")
    if f"uvx bearings-axi=={VERSION}" not in readme_text:
        errors.append(f"README.md is missing pinned `uvx bearings-axi=={VERSION}` example.")

    return errors


def main() -> int:
    errors = check_drift()
    if errors:
        for err in errors:
            print(f"DRIFT ERROR: {err}", file=sys.stderr)
        return 1
    print(f"Skill and README drift check passed for v{VERSION}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
