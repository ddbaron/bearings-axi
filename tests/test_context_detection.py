"""Directory-aware context project detection tests."""

from __future__ import annotations

from pathlib import Path

from bearings_axi.context import context_document

from .conftest import StubHome


def _configure_projects(stub_home: StubHome, *names: str) -> None:
    lines = [f"- {name} - Registered project" for name in names]
    (stub_home.data_dir / "projects.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _detected_project(stub_home: StubHome, cwd: Path) -> str | None:
    doc = context_document({}, home_opt=str(stub_home.root), cwd=cwd)
    assert doc["scope"] == ("project" if doc.get("project") else "fleet")
    return doc.get("project")


def test_context_detects_nearest_registered_ancestor_without_git_root(
    stub_home: StubHome,
    tmp_path: Path,
) -> None:
    _configure_projects(stub_home, "workspace", "alpha-service")
    workspace = tmp_path / "workspace"
    (workspace / ".git").mkdir(parents=True)
    cwd = workspace / "alpha-service" / "src"
    cwd.mkdir(parents=True)

    assert _detected_project(stub_home, cwd) == "alpha-service"


def test_context_detects_project_inside_linked_git_worktree(
    stub_home: StubHome,
    tmp_path: Path,
) -> None:
    _configure_projects(stub_home, "alpha-service")
    main_git = tmp_path / "main" / "alpha-service" / ".git"
    worktree_gitdir = main_git / "worktrees" / "worktree-1"
    worktree_gitdir.mkdir(parents=True)
    (worktree_gitdir / "commondir").write_text("../..\n", encoding="utf-8")

    worktree = tmp_path / "worktrees" / "4ce6056064d0" / "01MABFGQ3N7N0E2ZTRYPCDRJ7H"
    (worktree / "src").mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {worktree_gitdir}\n", encoding="utf-8")

    assert _detected_project(stub_home, worktree / "src") == "alpha-service"


def test_context_detects_renamed_clone_from_remote_url(
    stub_home: StubHome,
    tmp_path: Path,
) -> None:
    _configure_projects(stub_home, "alpha-service")
    clone = tmp_path / "renamed-checkout"
    (clone / ".git").mkdir(parents=True)
    (clone / ".git" / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:example/alpha-service.git\n',
        encoding="utf-8",
    )
    cwd = clone / "src"
    cwd.mkdir()

    assert _detected_project(stub_home, cwd) == "alpha-service"
