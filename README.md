# bearings-axi

[![PyPI](https://img.shields.io/pypi/v/bearings-axi)](https://pypi.org/project/bearings-axi/) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Terminal Kanban TUI and AXI-compliant CLI for visualizing [Firstmate](https://github.com/ddbaron/firstmate) projects and tasks, inspecting full task details, and recording captain decisions without interfering with live Firstmate operations.

## Features

- **4-Column Kanban Board** matching Firstmate's canonical Bearings sections:
  1. **Captain's Call** (`decisions_open` + deduplicated `contributions.captain`)
  2. **Underway** (`in_flight` workers and active secondmate children)
  3. **Charted Next** (`gates` with `WARNING` / `NEEDS REPAIR` items pinned at top)
  4. **Recently Landed** (`landed` completions across homes)
- **Adaptive CLI / TUI:** Bare `bearings-axi` launches the interactive Textual TUI on a TTY and prints a compact TOON home view (with `bin`, `description`, live board or calm unconfigured status, and contextual `help`) when piped or non-TTY. `bearings-axi board` always prints TOON; `bearings-axi tui` always opens the TUI (exit `2` when not a TTY).
- **Safe Decision Routing:** Records captain answers, deferrals (`Defer --until YYYY-MM-DD`), and optional reconcile requests (`Request Reconcile` when `bearings-tui` is bound) exclusively through `bin/fm-captain-hold.sh`. In the TUI, the unified Answer button automatically releases live or `in_flight` work items so work resumes and closes decision-only tasks; CLI `bearings-axi decide` requires `--release` to release live work and otherwise records a close. Verified idempotent no-ops from `fm-captain-hold.sh` (already closed, answered, released, or not held for the captain) return `status: skipped` with exit `0`, while genuine refusals or write failures exit `1`.
- **Projects & Recurring Views:** `p` opens the Projects drawer/picker ordered by Kanban urgency tier with per-status breakdowns and project descriptions from `data/projects.md` (`bearings-axi projects`). Opened card details and `bearings-axi show <id>` also show the registered project's description beside its name, as plain text; unregistered, unassigned, or description-less projects show just the name. `R` opens the read-only Recurring jobs view backed by `data/recurring.toml`, showing relative last activity and opening job notes, source, and bounded report contents on `Enter` (`bearings-axi recurring`). Both commands default to 4 compact fields and support `--fields` for additional columns.
- **Non-Interference Guarantee:** Never acquires `state/.lock`, never touches `state/.wake-queue`, watchers, worker inboxes, or `data/backlog.md`. Single-flight background auto-refresh (default 60s, `--refresh 0` to disable, min 15s) retains the last-good board on refresh failure and cleans up subprocess groups on timeout or exit.

## Install

Install with `uv` or `pipx` (Python 3.11+ required). Stable releases are published to [PyPI](https://pypi.org/project/bearings-axi/):

```sh
uv tool install bearings-axi==0.1.2
```

or with `pipx`:

```sh
pipx install bearings-axi==0.1.2
```

Or install the pinned `v0.1.2` release directly from GitHub:

```sh
uv tool install 'git+https://github.com/ddbaron/bearings-axi@v0.1.2'
```

or with `pipx`:

```sh
pipx install 'git+https://github.com/ddbaron/bearings-axi@v0.1.2'
```

Or run one-off commands without a global install using `uvx`:

```sh
uvx bearings-axi==0.1.2 board
```

For local development:

```sh
pip install -e .
```

## Agent Integration (Hooks or Skill)

You can give your agent Firstmate context in either of two complementary ways (you only need one, or use both):

### 1. Session-start hooks (recommended for ambient context)

`setup hooks` requires a persistent install (for example `uv tool install bearings-axi==0.1.2`, `pipx install bearings-axi==0.1.2`, or a local editable install). Install attempts from disposable `uvx` or `pipx run` environments are refused with a structured error; `--status`, `--dry-run`, and `--uninstall` still work from any install.

Run from your project root to opt in for the current project, or add `--user` for user-level settings:

```sh
bearings-axi setup hooks --dry-run
bearings-axi setup hooks
bearings-axi setup hooks --status
bearings-axi setup hooks --uninstall
```

The opt-in installer registers only the `bearings-axi` integration: a `SessionStart` hook in Claude Code's `.claude/settings.json`, a `SessionStart` hook in Codex's `.codex/hooks.json`, and a managed plugin at OpenCode's `.opencode/plugins/bearings-axi.js`. With `--user`, the same files live under `~/.claude`, `~/.codex`, and OpenCode's config directory (`OPENCODE_CONFIG_DIR`, else `$XDG_CONFIG_HOME/opencode`, else `~/.config/opencode`); `CLAUDE_CONFIG_DIR` and `CODEX_HOME` override the Claude Code and Codex locations in that scope. Run `bearings-axi setup hooks` again to repair a moved executable or stale plugin; an unchanged install is a no-op (`changed: false`).

`bearings-axi context` is the bounded, directory-aware, read-only command executed at session start. When run inside a registered project repository, it scopes the summary to that project (while keeping fleet counts visible), caps Captain's Call rows and summary text length, and uses a 3s snapshot timeout strictly under the 5s hook/plugin budget, exiting `0` even if `FM_HOME` is unset or unreachable.

**Codex note:** Codex only executes project/user hooks when hooks are enabled in Codex configuration (`[features] hooks = true`) and workspace hooks are reviewed and trusted via `/hooks`. `bearings-axi setup hooks` only manages its own entry in `.codex/hooks.json` and never modifies Codex feature flags or trust settings.

### 2. On-demand Agent Skill (lower per-session overhead)

Install the bundled skill at [`.agents/skills/bearings-axi/SKILL.md`](.agents/skills/bearings-axi/SKILL.md) pinned to `v0.1.2`:

```sh
npx skills add https://github.com/ddbaron/bearings-axi/tree/v0.1.2/.agents/skills/bearings-axi --skill bearings-axi
```

## Quick Start

```sh
# Open the interactive TUI (or print TOON home view when piped)
bearings-axi

# Explicitly open the TUI with custom refresh cadence (0 disables auto-refresh)
bearings-axi tui --refresh 60
bearings-axi tui --refresh 0

# Non-interactive AXI commands
bearings-axi doctor
bearings-axi board
bearings-axi board --project bearings-axi --all-decisions
bearings-axi board --fields id,owner,state,title
bearings-axi show <task-id> --full
bearings-axi decide <task-id> --answer "Option A: Python + Textual"
bearings-axi defer <task-id> --until 2026-12-31 --reason "Revisit after launch"
bearings-axi projects
bearings-axi projects --fields name,status,mode,yolo,forge,pr,branch
bearings-axi recurring
bearings-axi recurring --fields id,name,schedule,runner,project,last_activity
bearings-axi context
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
