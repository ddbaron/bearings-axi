"""CLI tests for project description fields in `bearings-axi show`."""

from __future__ import annotations

import pytest
import toon_format

from bearings_axi.cli import main as cli_main

from .conftest import FIXTURES_DIR, StubHome


def test_show_includes_project_name_and_description_without_extra_calls(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    stub_home.clear_calls()
    rc = cli_main(["show", "call-design-1", "--home", str(stub_home.root)])
    assert rc == 0
    decoded = toon_format.decode(capsys.readouterr().out)
    keys = list(decoded.keys())
    assert decoded["repo"] == "bearings-axi"
    assert decoded["project"] == "bearings-axi"
    assert decoded["description"] == "Terminal Kanban TUI for Firstmate"
    assert keys.index("project") == keys.index("repo") + 1
    assert keys.index("description") == keys.index("project") + 1
    calls = stub_home.read_calls()
    assert [call["script"] for call in calls] == ["fm-tasks-axi.sh"]
    assert calls[0]["argv"][:3] == ["show", "call-design-1", "--full"]


def test_show_keeps_description_brackets_as_plain_text(
    stub_home: StubHome, capsys: pytest.CaptureFixture[str]
) -> None:
    description = "Plain [bold]tags[/bold] and <angles> stay literal"
    (stub_home.data_dir / "projects.md").write_text(
        "# Registered Projects\n\n"
        f"- bearings-axi [no-mistakes +yolo] - {description} (added 2026-12-20)\n",
        encoding="utf-8",
    )
    rc = cli_main(["show", "call-design-1", "--home", str(stub_home.root)])
    assert rc == 0
    decoded = toon_format.decode(capsys.readouterr().out)
    assert decoded["description"] == description


@pytest.mark.parametrize(
    ("projects_text", "repo", "expected_repo"),
    [
        ("# Registered Projects\n\n- bearings-axi [no-mistakes]\n", "bearings-axi", "bearings-axi"),
        (None, "mystery-repo", "mystery-repo"),
        (None, "", "-"),
    ],
)
def test_show_omits_description_when_unavailable(
    stub_home: StubHome,
    capsys: pytest.CaptureFixture[str],
    projects_text: str | None,
    repo: str,
    expected_repo: str,
) -> None:
    if projects_text is not None:
        (stub_home.data_dir / "projects.md").write_text(projects_text, encoding="utf-8")
    detail = (FIXTURES_DIR / "sample_task_detail.toon").read_text(encoding="utf-8")
    stub_home.configure(task_detail_text=detail.replace("repo: bearings-axi", f'repo: "{repo}"'))
    rc = cli_main(["show", "call-design-1", "--home", str(stub_home.root)])
    assert rc == 0
    decoded = toon_format.decode(capsys.readouterr().out)
    assert decoded["repo"] == expected_repo
    assert "project" not in decoded
    assert "description" not in decoded
