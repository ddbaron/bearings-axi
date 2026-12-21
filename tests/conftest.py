"""Offline stubbed Firstmate home fixtures for bearings-axi tests.

Never touches any live Firstmate home or invokes real Firstmate scripts.
"""

from __future__ import annotations

import json
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@dataclass
class StubHome:
    """Isolated temporary FM_HOME with recording stub scripts."""

    root: Path
    data_dir: Path
    state_dir: Path
    bin_dir: Path
    log_file: Path
    control_file: Path

    def configure(self, **overrides: object) -> None:
        current: dict[str, object] = {}
        if self.control_file.is_file():
            current = json.loads(self.control_file.read_text(encoding="utf-8"))
        current.update(overrides)
        self.control_file.write_text(json.dumps(current), encoding="utf-8")

    def read_calls(self) -> list[dict[str, object]]:
        if not self.log_file.is_file():
            return []
        lines = [
            line for line in self.log_file.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        return [json.loads(line) for line in lines]

    def clear_calls(self) -> None:
        if self.log_file.is_file():
            self.log_file.unlink()


_STUB_SNAPSHOT = """#!__PYTHON__
import json, os, sys, time
from pathlib import Path

ctrl = json.loads(Path(__CTRL__).read_text(encoding="utf-8"))
rec = {
    "script": "fm-bearings-snapshot.sh",
    "argv": sys.argv[1:],
    "FM_HOME": os.environ.get("FM_HOME"),
    "FM_ROOT_OVERRIDE": os.environ.get("FM_ROOT_OVERRIDE"),
}
with open(__LOG__, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(rec) + "\\n")

delay = float(ctrl.get("snapshot_delay", 0))
if delay > 0:
    time.sleep(delay)

rc = int(ctrl.get("snapshot_rc", 0))
if rc != 0:
    sys.stderr.write(str(ctrl.get("snapshot_stderr", "snapshot failed")) + "\\n")
    raise SystemExit(rc)

raw = ctrl.get("snapshot_raw")
flags = set(sys.argv[1:])
if not {"--all-decisions", "--all-landed", "--all-queued"} <= flags:
    truncated = ctrl.get("snapshot_truncated_raw")
    if truncated is not None:
        raw = truncated
if raw is not None:
    sys.stdout.write(str(raw))
    raise SystemExit(0)

fixture_name = ctrl.get("snapshot_fixture", "active_fleet.json")
text = (Path(__FIXTURES__) / fixture_name).read_text(encoding="utf-8")
sys.stdout.write(text)
"""

_STUB_TASKS = """#!__PYTHON__
import json, os, sys
from pathlib import Path

ctrl = json.loads(Path(__CTRL__).read_text(encoding="utf-8"))
rec = {
    "script": "fm-tasks-axi.sh",
    "argv": sys.argv[1:],
    "FM_HOME": os.environ.get("FM_HOME"),
}
with open(__LOG__, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(rec) + "\\n")

rc = int(ctrl.get("tasks_rc", 0))
if rc != 0:
    sys.stderr.write(str(ctrl.get("tasks_stderr", "task not found")) + "\\n")
    raise SystemExit(rc)

sub = sys.argv[1] if len(sys.argv) > 1 else ""
if sub == "list":
    custom_list = ctrl.get("task_list_text")
    if custom_list is not None:
        sys.stdout.write(str(custom_list))
        raise SystemExit(0)
    list_fixture = ctrl.get("task_list_fixture", "sample_task_list.toon")
    sys.stdout.write((Path(__FIXTURES__) / list_fixture).read_text(encoding="utf-8"))
    raise SystemExit(0)

custom_body = ctrl.get("task_detail_text")
if custom_body is not None:
    sys.stdout.write(str(custom_body))
    raise SystemExit(0)

fixture_name = ctrl.get("task_detail_fixture", "sample_task_detail.toon")
sys.stdout.write((Path(__FIXTURES__) / fixture_name).read_text(encoding="utf-8"))
"""

_STUB_HOLD = """#!__PYTHON__
import json, os, stat, sys
from pathlib import Path

ctrl = json.loads(Path(__CTRL__).read_text(encoding="utf-8"))
stdin_text = sys.stdin.read() if not sys.stdin.isatty() else ""
decision_file_info = None
if "--decision-file" in sys.argv:
    idx = sys.argv.index("--decision-file")
    if idx + 1 < len(sys.argv):
        df = Path(sys.argv[idx + 1])
        if df.is_file():
            decision_file_info = {
                "mode": oct(stat.S_IMODE(df.stat().st_mode)),
                "content": df.read_text(encoding="utf-8"),
            }

rec = {
    "script": "fm-captain-hold.sh",
    "argv": sys.argv[1:],
    "stdin": stdin_text,
    "decision_file": decision_file_info,
    "FM_HOME": os.environ.get("FM_HOME"),
}
with open(__LOG__, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(rec) + "\\n")

sub = sys.argv[1] if len(sys.argv) > 1 else ""
if sub == "open":
    open_ids = ctrl.get("open_hold_ids", ["call-design-1", "call-underway-1"])
    tid = sys.argv[2] if len(sys.argv) > 2 else ""
    raise SystemExit(0 if tid in open_ids else 1)

if sub == "binding":
    bound = bool(ctrl.get("reconcile_bound", False))
    if bound:
        sys.stdout.write("(any)\\n")
        raise SystemExit(0)
    raise SystemExit(1)

rc = int(ctrl.get("hold_rc", 0))
stdout_msg = ctrl.get("hold_stdout")
stderr_msg = ctrl.get("hold_stderr", "")
if stderr_msg:
    sys.stderr.write(str(stderr_msg) + "\\n")
if stdout_msg is not None:
    sys.stdout.write(str(stdout_msg) + "\\n")
    raise SystemExit(rc)

if sub == "answers":
    tid = stdin_text.split("\\t")[0] if stdin_text else "unknown"
    mode = stdin_text.strip().split("\\t")[-1] if "\\t" in stdin_text else "done"
    prefix = "released" if mode == "release" else "closed"
    sys.stdout.write(f"{prefix}: {tid}\\n")
elif sub == "answer":
    tid = sys.argv[2] if len(sys.argv) > 2 else "unknown"
    prefix = "released" if "--release" in sys.argv else "closed"
    sys.stdout.write(f"{prefix}: {tid}\\n")
elif sub == "hold":
    tid = sys.argv[2] if len(sys.argv) > 2 else "unknown"
    sys.stdout.write(f"held: {tid}\\n")
elif sub == "reconcile-requests":
    tid = stdin_text.strip().split("\\t")[0] if stdin_text else "unknown"
    sys.stdout.write(f"reconcile: {tid}\\nreconcile-requests: created=1 skipped=0\\n")
raise SystemExit(rc)
"""


def _render_stub(template: str, ctrl: Path, log: Path) -> str:
    return (
        template.replace("__PYTHON__", sys.executable)
        .replace("__CTRL__", repr(str(ctrl)))
        .replace("__LOG__", repr(str(log)))
        .replace("__FIXTURES__", repr(str(FIXTURES_DIR)))
    )


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def stub_home(tmp_path: Path) -> StubHome:
    """Create a complete isolated stub FM_HOME for offline tests."""
    home_dir = tmp_path / "fm_home"
    data_dir = home_dir / "data"
    state_dir = home_dir / "state"
    bin_dir = home_dir / "bin"
    for d in (home_dir, data_dir, state_dir, bin_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Copy sample projects.md and scout report
    (data_dir / "projects.md").write_text(
        (FIXTURES_DIR / "sample_projects.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    report_dir = data_dir / "call-design-1"
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "report.md").write_text(
        (FIXTURES_DIR / "sample_report.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    # Control and log files live OUTSIDE fm_home so read-only data/state tests work cleanly
    control_file = tmp_path / "stub_control.json"
    log_file = tmp_path / "stub_calls.jsonl"
    control_file.write_text(json.dumps({"snapshot_fixture": "active_fleet.json"}), encoding="utf-8")

    _write_executable(
        bin_dir / "fm-bearings-snapshot.sh",
        _render_stub(_STUB_SNAPSHOT, control_file, log_file),
    )
    _write_executable(
        bin_dir / "fm-tasks-axi.sh",
        _render_stub(_STUB_TASKS, control_file, log_file),
    )
    _write_executable(
        bin_dir / "fm-captain-hold.sh",
        _render_stub(_STUB_HOLD, control_file, log_file),
    )

    return StubHome(
        root=home_dir,
        data_dir=data_dir,
        state_dir=state_dir,
        bin_dir=bin_dir,
        log_file=log_file,
        control_file=control_file,
    )


def load_fixture_json(name: str) -> dict[str, object]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
