"""Drift check tests verifying SKILL.md and README.md match the CLI."""

from __future__ import annotations

from pathlib import Path

from scripts.check_skill_drift import check_drift


def test_skill_and_readme_have_no_drift() -> None:
    assert check_drift() == []


def test_drift_check_catches_missing_flag_and_unpinned_readme(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".agents" / "skills" / "bearings-axi"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# bearings-axi\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# bearings-axi\n", encoding="utf-8")

    errors = check_drift(tmp_path)
    assert any("missing command documentation" in err for err in errors)
    assert any("uvx bearings-axi" in err for err in errors)
    assert any("pinned GitHub install" in err for err in errors)
    assert any("pinned skill install" in err for err in errors)
