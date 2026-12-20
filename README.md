# bearings-axi

[![PyPI](https://img.shields.io/pypi/v/bearings-axi)](https://pypi.org/project/bearings-axi/) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Terminal Kanban TUI and AXI-compliant CLI for visualizing [Firstmate](https://github.com/ddbaron/firstmate) projects and tasks, inspecting full task details, and recording captain decisions without interfering with live Firstmate operations.

## Features

- **4-Column Kanban Board** matching Firstmate's canonical Bearings sections:
  1. **Captain's Call** (`decisions_open` + deduplicated `contributions.captain`)
  2. **Underway** (`in_flight` workers and active secondmate children)
  3. **Charted Next** (`gates` with `WARNING` / `NEEDS REPAIR` items pinned at top)
  4. **Recently Landed** (`landed` completions across homes)
- **Adaptive CLI / TUI:** Bare `bearings-axi` launches the interactive Textual TUI on a TTY and prints a compact TOON board when piped or non-TTY. `bearings-axi board` always prints TOON; `bearings-axi tui` always opens the TUI (exit `2` when not a TTY).
- **Safe Decision Routing:** Records captain answers, deferrals (`Defer --until YYYY-MM-DD`), and optional reconcile requests (`Request Reconcile` when `bearings-tui` is bound) exclusively through `bin/fm-captain-hold.sh`. In the TUI, the unified Answer button automatically releases live or `in_flight` work items so work resumes and closes decision-only tasks; CLI `bearings-axi decide` requires `--release` to release live work and otherwise records a close.
- **Projects & Recurring Views:** `p` opens the Projects drawer/picker ordered by Kanban urgency tier with per-status breakdowns (`bearings-axi projects`). `R` opens the read-only Recurring jobs view backed by `data/recurring.toml`, showing relative last activity and opening job notes, source, and bounded report contents on `Enter` (`bearings-axi recurring`).
- **Non-Interference Guarantee:** Never acquires `state/.lock`, never touches `state/.wake-queue`, watchers, worker inboxes, or `data/backlog.md`. Single-flight background auto-refresh (default 60s, `--refresh 0` to disable, min 15s) retains the last-good board on refresh failure and cleans up subprocess groups on timeout or exit.

## Install

Install with `uv` or `pipx` (Python 3.11+ required). Stable releases are published to [PyPI](https://pypi.org/project/bearings-axi/):

```sh
uv tool install bearings-axi
```

or with `pipx`:

```sh
pipx install bearings-axi
```

For local development:

```sh
pip install -e .
```

## Quick Start

```sh
# Open the interactive TUI (or print TOON when piped)
bearings-axi

# Explicitly open the TUI with custom refresh cadence (0 disables auto-refresh)
bearings-axi tui --refresh 60
bearings-axi tui --refresh 0

# Non-interactive AXI commands
bearings-axi doctor
bearings-axi board
bearings-axi board --project bearings-axi --all-decisions
bearings-axi show <task-id> --full
bearings-axi decide <task-id> --answer "Option A: Python + Textual"
bearings-axi defer <task-id> --until 2026-12-31 --reason "Revisit after launch"
bearings-axi projects
bearings-axi recurring
```

## TUI Keybindings

| Key | Action |
| --- | --- |
| `h` / `l` or `←` / `→` | Move between columns |
| `j` / `k` or `↑` / `↓` | Move between cards |
| `g` / `G` | Jump to first / last card in the current column |
| `Enter` | Open card detail modal |
| `/` | Filter cards by project, repo, id, or title |
| `p` | Open Projects drawer / picker |
| `R` | Open Recurring jobs view (read-only) |
| `H` | Cycle home filter (`All homes`, `(main)`, secondmates) |
| `a` | Toggle `--all-decisions` |
| `r` | Manual refresh (coalesced single-flight) |
| `q` | Quit |

Inside a card detail modal (decision actions are available only on open `(main)` Captain's Call cards):
- `j` / `k` or `↑` / `↓`: Scroll card details
- `g` / `G`: Jump to top / bottom
- `h` / `l`: Move between action buttons
- `a`: Answer (resumes work for live/`in_flight` tasks; closes decision-only tasks)
- `d`: Defer (`--until YYYY-MM-DD`)
- `c`: Request Reconcile (enabled when `bearings-tui` is bound)
- `v`: Preview linked scout report (read-only)
- `r`: Retry live detail when live state is unavailable
- `q` / `Esc`: Close modal

## Environment Variables

- `FM_HOME`: Firstmate home directory (overridden by `--home`)
- `FM_ROOT_OVERRIDE`: Firstmate installation root containing `bin/fm-*.sh` (overridden by `--fm-root`)
- `FM_DATA_OVERRIDE`: Firstmate data directory override used when `--home` is not passed (defaults to `<FM_HOME>/data`)

## License

MIT
