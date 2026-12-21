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
from bearings_axi.specs import COMMAND_SPECS, render_skill_cli_reference  # noqa: E402

GENERATED_START = "<!-- generated:cli:start -->"
GENERATED_END = "<!-- generated:cli:end -->"


def _extract_generated_block(text: str) -> str | None:
    start_idx = text.find(GENERATED_START)
    end_idx = text.find(GENERATED_END)
    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        return None
    body_start = start_idx + len(GENERATED_START)
    return text[body_start:end_idx].strip()


def update_skill_generated_block(repo_root: Path = REPO_ROOT) -> bool:
    """Rewrite the generated CLI reference block in SKILL.md; return True if modified."""
    skill_path = repo_root / ".agents" / "skills" / "bearings-axi" / "SKILL.md"
    skill_text = skill_path.read_text(encoding="utf-8")
    start_idx = skill_text.find(GENERATED_START)
    end_idx = skill_text.find(GENERATED_END)
    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        raise ValueError(f"{skill_path} is missing {GENERATED_START} / {GENERATED_END} markers.")
    expected = render_skill_cli_reference()
    new_text = (
        skill_text[: start_idx + len(GENERATED_START)]
        + "\n"
        + expected
        + "\n"
        + skill_text[end_idx:]
    )
    if new_text == skill_text:
        return False
    skill_path.write_text(new_text, encoding="utf-8")
    return True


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

    # 1. Exact comparison of the generated CLI reference block in SKILL.md
    actual_block = _extract_generated_block(skill_text)
    expected_block = render_skill_cli_reference()
    if actual_block is None:
        errors.append(
            f"SKILL.md is missing generated CLI markers ({GENERATED_START} ... {GENERATED_END})."
        )
    elif actual_block != expected_block:
        errors.append(
            "SKILL.md generated CLI reference block is out of date with bearings_axi/specs.py "
            "(run `uv run python scripts/check_skill_drift.py --write`)."
        )

    # 2. Every CLI subcommand --help must include Examples
    for name, spec in COMMAND_SPECS.items():
        if len(spec.examples) < 2:
            errors.append(f"CLI --help for `{name}` must include at least 2 examples.")

    # 3. SKILL.md must pin non-global-install uvx form to VERSION and avoid unpinned uvx
    expected_uvx = f"uvx bearings-axi=={VERSION}"
    if expected_uvx not in skill_text:
        errors.append(f"SKILL.md is missing pinned `{expected_uvx}` command form.")
    if re.search(r"\buvx\s+bearings-axi(?!==)", skill_text):
        errors.append(
            f"SKILL.md contains an unpinned `uvx bearings-axi` command (pin to `{expected_uvx}`)."
        )

    # 4. SKILL.md must not describe prefixed 'bearings-axi <version>' output
    if "bearings-axi <version>" in skill_text:
        errors.append("SKILL.md still describes prefixed `bearings-axi <version>` output.")

    # 5. README.md must mention SKILL.md, setup hooks, Codex /hooks, and pin ALL release installs
    if ".agents/skills/bearings-axi/SKILL.md" not in readme_text:
        errors.append("README.md does not reference `.agents/skills/bearings-axi/SKILL.md`.")
    if "bearings-axi setup hooks" not in readme_text:
        errors.append("README.md does not document `bearings-axi setup hooks`.")
    if "/hooks" not in readme_text or "hooks = true" not in readme_text:
        errors.append(
            "README.md is missing Codex hook activation/trust guidance "
            "(`hooks = true` and `/hooks`)."
        )

    expected_tag = f"v{VERSION}"
    expected_uv_tool = f"uv tool install bearings-axi=={VERSION}"
    expected_pipx = f"pipx install bearings-axi=={VERSION}"
    expected_git = f"git+https://github.com/ddbaron/bearings-axi@{expected_tag}"
    expected_skill = (
        f"https://github.com/ddbaron/bearings-axi/tree/{expected_tag}/.agents/skills/bearings-axi"
    )
    if expected_uv_tool not in readme_text:
        errors.append(f"README.md is missing pinned `{expected_uv_tool}`.")
    if expected_pipx not in readme_text:
        errors.append(f"README.md is missing pinned `{expected_pipx}`.")
    if expected_git not in readme_text:
        errors.append(f"README.md is missing pinned GitHub install `{expected_git}`.")
    if expected_skill not in readme_text:
        errors.append(f"README.md is missing pinned skill install `{expected_skill}`.")
    if expected_uvx not in readme_text:
        errors.append(f"README.md is missing pinned `{expected_uvx}` example.")
    if re.search(r"\b(?:uv tool install|pipx install|uvx)\s+bearings-axi(?!==)", readme_text):
        errors.append(
            f"README.md contains an unpinned install command (pin to `bearings-axi=={VERSION}`)."
        )

    return errors


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--write"]:
        modified = update_skill_generated_block()
        status = "Updated" if modified else "Already up to date:"
        print(f"{status} .agents/skills/bearings-axi/SKILL.md for v{VERSION}.")
        return 0
    errors = check_drift()
    if errors:
        for err in errors:
            print(f"DRIFT ERROR: {err}", file=sys.stderr)
        return 1
    print(f"Skill and README drift check passed for v{VERSION}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
