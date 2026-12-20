"""Tests for read-only data/projects.md parsing and repo normalization."""

from __future__ import annotations

from pathlib import Path

import pytest

from bearings_axi.projects import load_projects, normalize_repo_to_project, parse_projects_text


def test_parse_projects_grammar() -> None:
    text = (Path(__file__).parent / "fixtures" / "sample_projects.md").read_text(encoding="utf-8")
    projects = parse_projects_text(text)
    by_name = {p.name: p for p in projects}

    assert set(by_name) == {
        "bearings-axi",
        "alpha-service",
        "beta-cli",
        "local-lab",
        "manual-pr-repo",
        "legacy-proj",
    }

    b = by_name["bearings-axi"]
    assert b.mode == "no-mistakes"
    assert b.raw_mode == "no-mistakes"
    assert b.yolo is True
    assert b.branch_prefix == "fm/"
    assert b.forge == "none"
    assert b.pr == "auto"
    assert b.added == "2026-12-20"
    assert "no-mistakes +yolo" in b.posture_badge

    # forge=gerrit forces yolo=False and maps no-mistakes-prod-only -> no-mistakes
    a = by_name["alpha-service"]
    assert a.raw_mode == "no-mistakes-prod-only"
    assert a.mode == "no-mistakes"
    assert a.forge == "gerrit"
    assert a.yolo is False

    beta = by_name["beta-cli"]
    assert beta.mode == "direct-PR"
    assert beta.branch_prefix == "dev/"
    assert beta.yolo is False

    local = by_name["local-lab"]
    assert local.mode == "local-only"

    manual = by_name["manual-pr-repo"]
    assert manual.pr == "manual"

    legacy = by_name["legacy-proj"]
    assert legacy.mode == "no-mistakes"
    assert legacy.yolo is False
    assert legacy.branch_prefix == "fm/"
    assert legacy.description == "Plain legacy entry without brackets"


def test_load_projects_missing_file(tmp_path: Path) -> None:
    assert load_projects(tmp_path) == ()


def test_load_projects_handles_probe_and_read_errors(
    stub_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = stub_home.data_dir / "projects.md"
    original_is_file = Path.is_file

    def _deny_probe(self: Path) -> bool:
        if self == registry:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_probe)
    assert len(load_projects(stub_home.data_dir)) == 6

    original_read_text = Path.read_text

    def _deny_read(self: Path, *args: object, **kwargs: object) -> str:
        if self == registry:
            raise PermissionError("permission denied")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _deny_read)
    assert load_projects(stub_home.data_dir) == ()


def test_normalize_repo_to_project() -> None:
    text = (Path(__file__).parent / "fixtures" / "sample_projects.md").read_text(encoding="utf-8")
    projects = parse_projects_text(text)

    assert normalize_repo_to_project("/Users/example/src/bearings-axi", projects) == "bearings-axi"
    assert normalize_repo_to_project("alpha-service", projects) == "alpha-service"
    assert normalize_repo_to_project("/tmp/unregistered-repo", projects) == "unregistered-repo"
    assert normalize_repo_to_project("/tmp/src/alpha-service.git", projects) == "alpha-service"
    assert normalize_repo_to_project("/tmp/unregistered-repo.git", projects) == "unregistered-repo"
    assert normalize_repo_to_project("-", projects) is None
    assert normalize_repo_to_project(None, projects) is None
