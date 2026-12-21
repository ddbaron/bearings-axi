"""Tests for Firstmate script routing, non-interference, and error handling."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

from bearings_axi.contracts import CliError, ExitCode, TaskDetail
from bearings_axi.firstmate import (
    _parse_task_show_output,
    check_binding,
    check_hold_open,
    fetch_snapshot,
    fetch_task_detail,
    fetch_task_metadata,
    read_scout_report,
    resolve_home,
    should_release_on_answer,
    submit_answer,
    submit_defer,
    submit_reconcile,
)

from .conftest import FIXTURES_DIR, StubHome


def test_non_interference_read_only_data_and_state(stub_home: StubHome) -> None:
    """Prove read and error paths never write to data/ or state/."""
    config = resolve_home(str(stub_home.root))

    # Make data/ and state/ strictly read-only
    ro_dir = stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
    stub_home.data_dir.chmod(ro_dir)
    stub_home.state_dir.chmod(ro_dir)
    try:
        snap = fetch_snapshot(config)
        assert snap["schema"] == "fm-bearings.v1"

        detail = fetch_task_detail(config, "call-design-1")
        assert detail.id == "call-design-1"
        assert detail.held is True

        text, truncated = read_scout_report(config, "data/call-design-1/report.md")
        assert "Option A" in text
        assert truncated is False

        # Error path also must not touch data/ or state/
        stub_home.configure(snapshot_rc=1, snapshot_stderr="away window active")
        with pytest.raises(CliError) as exc_info:
            fetch_snapshot(config)
        assert exc_info.value.exit_code == ExitCode.FAILURE
        assert "away window active" in exc_info.value.message
    finally:
        rw_dir = stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
        stub_home.data_dir.chmod(rw_dir)
        stub_home.state_dir.chmod(rw_dir)

    # Verify snapshot invoked with --json --fields gate-text
    calls = stub_home.read_calls()
    snap_call = next(c for c in calls if c["script"] == "fm-bearings-snapshot.sh")
    assert snap_call["argv"] == ["--json", "--fields", "gate-text"]
    assert snap_call["FM_HOME"] == str(stub_home.root)


def test_decision_routing_single_line_multiline_defer_reconcile(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    # 1. Single-line answer -> answers --any-origin --source bearings-axi + TSV stdin
    res = submit_answer(
        config,
        "call-design-1",
        answer="Option A",
        label="Python 3.11+ with Textual",
        release=False,
    )
    assert res.status == "closed"
    calls = stub_home.read_calls()
    assert calls[-1]["argv"] == ["answers", "--any-origin", "--source", "bearings-axi"]
    assert calls[-1]["stdin"] == "call-design-1\tOption A\tPython 3.11+ with Textual\tdone\n"

    # 2. Single-line release -> mode=release
    res_rel = submit_answer(config, "call-underway-1", answer="Proceed with rollout", release=True)
    assert res_rel.status == "released"
    calls = stub_home.read_calls()
    assert calls[-1]["stdin"] == "call-underway-1\tProceed with rollout\t\trelease\n"

    # 3. Multi-line answer -> answer <id> --decision-file <tmp0600> --release
    res_multi = submit_answer(
        config,
        "call-design-1",
        answer="Line one\nLine two",
        release=True,
    )
    assert res_multi.status == "released"
    calls = stub_home.read_calls()
    argv = calls[-1]["argv"]
    assert argv[:3] == ["answer", "call-design-1", "--decision-file"]
    assert "--release" in argv
    df_info = calls[-1]["decision_file"]
    assert df_info["mode"] == "0o600"
    assert "Line one\nLine two" in df_info["content"]
    # Temp file cleaned up after call
    assert not Path(argv[3]).exists()

    # 4. Defer -> hold <id> --reason <reason> --until <YYYY-MM-DD>
    res_def = submit_defer(
        config,
        "call-design-1",
        until="2026-12-31",
        reason="Revisit after v1 ships",
    )
    assert res_def.status == "deferred"
    calls = stub_home.read_calls()
    assert calls[-1]["argv"] == [
        "hold",
        "call-design-1",
        "--reason",
        "Revisit after v1 ships",
        "--until",
        "2026-12-31",
    ]

    # 5. Reconcile rejected when unbound, succeeds when bound
    assert check_binding(config) is False
    with pytest.raises(CliError) as exc_unbound:
        submit_reconcile(config, "call-design-1", note="Check PR state")
    assert "not bound" in exc_unbound.value.message

    stub_home.configure(reconcile_bound=True)
    assert check_binding(config) is True
    res_rec = submit_reconcile(config, "call-design-1", note="Check PR state")
    assert res_rec.status == "reconcile"
    calls = stub_home.read_calls()
    assert calls[-1]["argv"] == [
        "reconcile-requests",
        "--source-id",
        "bearings-tui",
        "--source",
        "bearings-axi",
    ]
    assert calls[-1]["stdin"] == "call-design-1\tCheck PR state\n"


def test_reserved_reconcile_and_away_refusal_and_errors(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    # Literal "reconcile" is rejected before calling script
    with pytest.raises(CliError) as exc_res:
        submit_answer(config, "call-design-1", answer="reconcile")
    assert exc_res.value.exit_code == ExitCode.USAGE

    # Invalid calendar date rejected
    with pytest.raises(CliError) as exc_date:
        submit_defer(config, "call-design-1", until="2026-02-30", reason="bad date")
    assert exc_date.value.exit_code == ExitCode.USAGE

    # Away-posture refusal surfaced cleanly
    stub_home.configure(
        hold_rc=1,
        hold_stdout="refused: call-underway-1 (away posture active; --release is attended-only)",
    )
    with pytest.raises(CliError) as exc_away:
        submit_answer(config, "call-underway-1", answer="Go ahead", release=True)
    assert exc_away.value.exit_code == ExitCode.FAILURE
    assert "away posture active" in exc_away.value.message

    # Verified idempotent skipped: results return exit-0 no-op (both rc=0 and rc=1)
    for rc_val, msg in (
        (0, "skipped: call-design-1 (already answered)"),
        (1, "skipped: call-design-1 (already closed)"),
        (1, "skipped: call-design-1 (not held for the captain)"),
    ):
        stub_home.configure(hold_rc=rc_val, hold_stdout=msg)
        skipped_res = submit_answer(
            config, "call-design-1", answer="Option A: Textual", release=False
        )
        assert skipped_res.status == "skipped"
        assert skipped_res.message == msg

    stub_home.configure(hold_rc=1, hold_stdout="skipped: call-underway-1 (already released)")
    skipped_release = submit_answer(
        config, "call-underway-1", answer="Proceed with rollout", release=True
    )
    assert skipped_release.status == "skipped"
    assert skipped_release.message == "skipped: call-underway-1 (already released)"

    # Unverified skipped: with nonzero exit (write failure / absent / missing option words) fails
    for fail_msg in (
        "skipped: call-design-1 (tasks-axi failed to write backlog)",
        "skipped: call-design-1 (no captain-held task with that id)",
        "skipped: call-design-1 (option A requires its displayed meaning)",
    ):
        stub_home.configure(hold_rc=1, hold_stdout=fail_msg)
        with pytest.raises(CliError) as exc_skip_fail:
            submit_answer(config, "call-design-1", answer="Option A: Textual", release=False)
        assert exc_skip_fail.value.exit_code == ExitCode.FAILURE
        assert fail_msg in exc_skip_fail.value.message

    # Malformed JSON from snapshot
    stub_home.configure(snapshot_rc=0, snapshot_raw="{truncated")
    with pytest.raises(CliError) as exc_json:
        fetch_snapshot(config)
    assert "malformed JSON" in exc_json.value.message

    # Timeout kills process group cleanly
    stub_home.configure(snapshot_raw=None, snapshot_delay=2.0)
    with pytest.raises(CliError) as exc_to:
        fetch_snapshot(config, timeout=0.15)
    assert "timed out" in exc_to.value.message


def test_path_resolution_and_scout_report_read_errors(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(CliError) as exc_home:
        resolve_home("~definitely-no-such-user-bearings-axi/fm")
    assert exc_home.value.exit_code == ExitCode.FAILURE
    assert "Firstmate home" in exc_home.value.message
    assert exc_home.value.help_lines

    with pytest.raises(CliError) as exc_null:
        resolve_home("bad\x00home")
    assert exc_null.value.exit_code == ExitCode.FAILURE

    with pytest.raises(CliError):
        resolve_home(
            str(stub_home.root),
            fm_root_opt="~definitely-no-such-user-bearings-axi/root",
        )
    with pytest.raises(CliError):
        resolve_home(
            None,
            env={
                "FM_HOME": str(stub_home.root),
                "FM_DATA_OVERRIDE": "~definitely-no-such-user-bearings-axi/data",
            },
        )

    config = resolve_home(str(stub_home.root))
    with pytest.raises(CliError) as exc_report_path:
        read_scout_report(config, "data/call-design-1/bad\x00.md")
    assert "Could not resolve scout report" in exc_report_path.value.message

    target = (stub_home.data_dir / "call-design-1" / "report.md").resolve()
    original_open = Path.open

    def _deny_open(self: Path, *args: object, **kwargs: object):
        if self == target:
            raise PermissionError("permission denied")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _deny_open)
    with pytest.raises(CliError) as exc_read:
        read_scout_report(config, "data/call-design-1/report.md")
    assert "Could not read scout report" in exc_read.value.message


def test_script_probe_and_spawn_errors_become_cli_errors(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    snapshot_script = config.bin_dir / "fm-bearings-snapshot.sh"
    original_is_file = Path.is_file

    def _deny_probe(self: Path) -> bool:
        if self == snapshot_script:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_probe)
    with pytest.raises(CliError) as exc_probe:
        fetch_snapshot(config)
    assert exc_probe.value.exit_code == ExitCode.FAILURE
    assert "Could not inspect Firstmate script" in exc_probe.value.message
    assert exc_probe.value.help_lines
    monkeypatch.setattr(Path, "is_file", original_is_file)

    def _fail_popen(*args: object, **kwargs: object):
        raise OSError("exec format error")

    monkeypatch.setattr(subprocess, "Popen", _fail_popen)
    with pytest.raises(CliError) as exc_spawn:
        fetch_snapshot(config)
    assert exc_spawn.value.exit_code == ExitCode.FAILURE
    assert "Could not start Firstmate script" in exc_spawn.value.message
    assert exc_spawn.value.help_lines


def test_scout_report_bounds_and_traversal_guard(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))

    # Reject path traversal outside data/
    with pytest.raises(CliError):
        read_scout_report(config, "../etc/passwd")

    # Truncates at max_bytes
    big_report = stub_home.data_dir / "call-design-1" / "big.md"
    big_report.write_text("A" * 1000, encoding="utf-8")
    text, truncated = read_scout_report(config, "data/call-design-1/big.md", max_bytes=128)
    assert len(text) == 128
    assert truncated is True


def test_check_binding_propagates_query_errors(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))
    hold_script = config.bin_dir / "fm-captain-hold.sh"
    original_is_file = Path.is_file

    def _deny_probe(self: Path) -> bool:
        if self == hold_script:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_probe)
    with pytest.raises(CliError) as exc_binding:
        check_binding(config)
    assert "Could not inspect Firstmate script" in exc_binding.value.message


def test_check_hold_open(stub_home: StubHome) -> None:
    config = resolve_home(str(stub_home.root))
    assert check_hold_open(config, "call-design-1") is True
    assert check_hold_open(config, "not-held-99") is False
    # Never leaks live FM_HOME from environment when --home is explicitly given
    assert os.environ.get("FM_HOME") != str(stub_home.root)


def test_fetch_task_detail_parses_real_tasks_axi_show_envelope(stub_home: StubHome) -> None:
    stub_home.configure(task_detail_fixture="real_task_show_tp2604.toon")
    config = resolve_home(str(stub_home.root))
    detail = fetch_task_detail(config, "tp2604-infra-dev")

    assert detail.id == "tp2604-infra-dev"
    assert (
        detail.title
        == "TP-2604: Provision dev infrastructure cluster with automated staging rollout "
        "and health verification"
    )
    assert detail.state == "in_flight"
    assert detail.blocked is False
    assert detail.blocked_by == ""
    assert detail.held is True
    assert detail.hold_kind == "captain"
    assert detail.hold_until == ""
    assert "Approve dev cluster sizing" in detail.hold_reason
    assert detail.kind == "ship"
    assert detail.repo == "bearings-axi"
    assert detail.priority == ""
    assert detail.created == "2026-12-20"
    assert detail.closed == ""
    assert detail.deps == ()
    assert detail.links == ()
    assert "Captain hold set:" in detail.body


def test_fm_root_override_does_not_supply_home(stub_home: StubHome) -> None:
    with pytest.raises(CliError) as exc_home:
        resolve_home(None, env={"FM_ROOT_OVERRIDE": str(stub_home.root)})
    assert exc_home.value.exit_code == ExitCode.FAILURE
    assert "Firstmate home is not configured" in exc_home.value.message

    config = resolve_home(str(stub_home.root), env={"FM_ROOT_OVERRIDE": str(stub_home.root)})
    assert config.fm_home == stub_home.root.resolve()
    assert config.fm_root == stub_home.root.resolve()
    assert config.bin_dir == stub_home.root.resolve() / "bin"


def test_fetch_task_detail_fallback_unquotes_scalars_and_list_blocks(
    stub_home: StubHome,
) -> None:
    text = (FIXTURES_DIR / "sample_task_detail.toon").read_text(encoding="utf-8")
    raw = _parse_task_show_output(text)
    assert raw["title"] == "Choose TUI framework: Option A (Textual) vs Option B (Bubble Tea)"
    assert (
        raw["hold_reason"]
        == "Choose TUI framework: Option A (Python + Textual) vs Option B (Go + Bubble Tea)"
    )
    assert raw["blocked_by"] == ""
    assert raw["hold_until"] == ""
    assert raw["created"] == "2026-12-19"
    assert raw["closed"] == ""
    assert raw["deps"] == []
    assert raw["links"] == ["https://github.com/ddbaron/bearings-axi"]
    assert "links[1]" not in raw
    assert raw["body"] == (
        "Captain hold set: 2026-12-19T10:00:00Z\n"
        "Captain hold origin: bearings-axi-design\n\n"
        "Please pick Option A or Option B."
    )

    stub_home.configure(task_detail_fixture="sample_task_detail.toon")
    config = resolve_home(str(stub_home.root))
    detail = fetch_task_detail(config, "call-design-1")
    assert detail.title == "Choose TUI framework: Option A (Textual) vs Option B (Bubble Tea)"
    assert detail.hold_reason == (
        "Choose TUI framework: Option A (Python + Textual) vs Option B (Go + Bubble Tea)"
    )
    assert detail.blocked is False
    assert detail.blocked_by == ""
    assert detail.hold_until == ""
    assert detail.closed == ""
    assert detail.deps == ()
    assert detail.links == ("https://github.com/ddbaron/bearings-axi",)
    assert detail.body == raw["body"]


def test_fetch_task_metadata_batched_list_and_sentinel_normalization(stub_home: StubHome) -> None:
    stub_home.configure(task_list_fixture="real_shape_task_list.toon")
    config = resolve_home(str(stub_home.root))
    meta = fetch_task_metadata(config)

    assert len(meta) == 10
    assert meta["bearings-axi-v1"].repo == ""  # "-" normalized to ""
    assert meta["bearings-axi-v1"].created == "2026-12-20"
    assert meta["bearings-axi-v1"].closed == ""
    assert meta["call-alpha-1"].repo == "alpha-service"
    assert meta["call-alpha-1"].created == "2026-12-19"
    assert meta["landed-manual-1"].repo == "manual-pr-repo"
    assert meta["landed-manual-1"].closed == "2026-12-20"

    # Single batched list invocation
    calls = [c for c in stub_home.read_calls() if c["script"] == "fm-tasks-axi.sh"]
    assert len(calls) == 1
    assert calls[0]["argv"] == ["list", "--fields", "created,closed", "--limit", "1000"]

    # Non-zero exit degrades gracefully to empty dict
    stub_home.configure(tasks_rc=1)
    assert fetch_task_metadata(config) == {}


def test_should_release_on_answer_rules(
    stub_home: StubHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = resolve_home(str(stub_home.root))

    def _make_detail(task_id: str, state: str) -> TaskDetail:
        return TaskDetail(
            id=task_id,
            title=task_id,
            state=state,
            blocked=False,
            blocked_by="",
            held=True,
            hold_reason="Need answer",
            hold_kind="captain",
            hold_until="",
            kind="ship",
            repo="bearings-axi",
            priority="",
            created="2026-12-20",
            closed="",
            deps=(),
            links=(),
            body="",
        )

    # Decision-only open task with no state/<id>.meta -> False (close)
    open_detail = _make_detail("call-design-1", "open")
    assert should_release_on_answer(config, "call-design-1", open_detail) is False

    # Backlog state in_flight -> True (release)
    in_flight_detail = _make_detail("tp2604-infra-dev", "in_flight")
    assert should_release_on_answer(config, "tp2604-infra-dev", in_flight_detail) is True

    # Presence of state/<id>.meta -> True (release) even when detail is open or missing
    meta_file = stub_home.root / "state" / "bearings-axi-v1.meta"
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    meta_file.write_text("worker=active\n", encoding="utf-8")
    assert should_release_on_answer(config, "bearings-axi-v1", open_detail) is True
    assert should_release_on_answer(config, "bearings-axi-v1", None) is True

    # Missing live detail and no meta record leaves live state unknown
    assert should_release_on_answer(config, "unknown-task", None) is None

    original_is_file = Path.is_file

    def _deny_meta_probe(self: Path) -> bool:
        if self == meta_file:
            raise PermissionError("permission denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", _deny_meta_probe)
    assert should_release_on_answer(config, "bearings-axi-v1", open_detail) is None
    assert should_release_on_answer(config, "bearings-axi-v1", None) is None
