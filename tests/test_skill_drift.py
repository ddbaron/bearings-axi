"""Drift check tests verifying SKILL.md and README.md match the CLI."""

from __future__ import annotations

from pathlib import Path

from bearings_axi._version import VERSION
from scripts.check_skill_drift import REPO_ROOT, check_drift


def test_skill_and_readme_have_no_drift() -> None:
    assert check_drift() == []


def test_drift_check_catches_per_command_drift_and_unpinned_installs(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".agents" / "skills" / "bearings-axi"
    skill_dir.mkdir(parents=True)

    real_skill = (REPO_ROOT / ".agents" / "skills" / "bearings-axi" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    real_readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    # Removing --fields from board synopsis ONLY (while projects/recurring still list it)
    drifted_skill = real_skill.replace(" [--fields LIST]", "", 1).replace(
        f"uvx bearings-axi=={VERSION}", "uvx bearings-axi", 1
    )
    drifted_readme = real_readme.replace(
        f"uv tool install bearings-axi=={VERSION}", "uv tool install bearings-axi"
    )
    (skill_dir / "SKILL.md").write_text(drifted_skill, encoding="utf-8")
    (tmp_path / "README.md").write_text(drifted_readme, encoding="utf-8")

    errors = check_drift(tmp_path)
    assert any("generated CLI reference block is out of date" in err for err in errors)
    assert any("unpinned `uvx bearings-axi`" in err for err in errors)
    assert any("unpinned install command" in err for err in errors)
