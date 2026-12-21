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

_VERSION_PIN_RE = re.compile(r"(?<![A-Za-z0-9._-])bearings-axi==([^\s`'\"<>(),;]+)")
_GITHUB_REF_RE = re.compile(r"github\.com/ddbaron/bearings-axi@([^\s`'\"<>(),;]+)")
_SKILL_REF_RE = re.compile(r"github\.com/ddbaron/bearings-axi/tree/([^\s`'\"<>(),;/]+)")
_TAG_RE = re.compile(
    r"(?<![A-Za-z0-9._@/-])"
    r"(v[0-9]+(?:\.[0-9A-Za-z]+)+(?:[-+._][0-9A-Za-z]+)*)"
    r"(?![A-Za-z0-9._+-])"
)


def _contains_pinned(text: str, form: str) -> bool:
    pattern = rf"(?<![A-Za-z0-9._-]){re.escape(form)}(?![A-Za-z0-9._+-])"
    return re.search(pattern, text) is not None


def _version_pin_errors(text: str, label: str) -> list[str]:
    errors: list[str] = []
    expected_tag = f"v{VERSION}"
    for match in _VERSION_PIN_RE.finditer(text):
        pinned = match.group(1)
        if pinned != VERSION:
            errors.append(
                f"{label} pins `bearings-axi=={pinned}`; expected `bearings-axi=={VERSION}`."
            )
    for match in _GITHUB_REF_RE.finditer(text):
        ref = match.group(1)
        if ref != expected_tag:
            errors.append(f"{label} pins GitHub ref `{ref}`; expected `{expected_tag}`.")
    for match in _SKILL_REF_RE.finditer(text):
        ref = match.group(1)
        if ref != expected_tag:
            errors.append(f"{label} pins skill URL ref `{ref}`; expected `{expected_tag}`.")
    for match in _TAG_RE.finditer(text):
        tag = match.group(1)
        if tag != expected_tag:
            errors.append(f"{label} references version tag `{tag}`; expected `{expected_tag}`.")
    return errors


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
    if not _contains_pinned(skill_text, expected_uvx):
        errors.append(f"SKILL.md is missing pinned `{expected_uvx}` command form.")
    if re.search(r"\buvx\s+bearings-axi(?!==)", skill_text):
        errors.append(
            f"SKILL.md contains an unpinned `uvx bearings-axi` command (pin to `{expected_uvx}`)."
        )
    errors.extend(_version_pin_errors(skill_text, "SKILL.md"))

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
    if not _contains_pinned(readme_text, expected_uv_tool):
        errors.append(f"README.md is missing pinned `{expected_uv_tool}`.")
    if not _contains_pinned(readme_text, expected_pipx):
        errors.append(f"README.md is missing pinned `{expected_pipx}`.")
    if not _contains_pinned(readme_text, expected_git):
        errors.append(f"README.md is missing pinned GitHub install `{expected_git}`.")
    if not _contains_pinned(readme_text, expected_skill):
        errors.append(f"README.md is missing pinned skill install `{expected_skill}`.")
    if not _contains_pinned(readme_text, expected_uvx):
        errors.append(f"README.md is missing pinned `{expected_uvx}` example.")
    if re.search(r"\b(?:uv tool install|pipx install|uvx)\s+bearings-axi(?!==)", readme_text):
        errors.append(
            f"README.md contains an unpinned install command (pin to `bearings-axi=={VERSION}`)."
        )
    errors.extend(_version_pin_errors(readme_text, "README.md"))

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
