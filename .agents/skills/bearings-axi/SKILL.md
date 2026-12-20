---
name: bearings-axi
description: "Visualize Firstmate projects and tasks in a Kanban TUI or compact TOON CLI, inspect task details, and record captain decisions without interfering with Firstmate operations."
---

# bearings-axi

Use `bearings-axi` from the shell to inspect a Firstmate fleet's Kanban board, read full task details, list registered projects or recurring jobs, or record captain decisions safely through Firstmate's own scripts.

## Readiness

```sh
bearings-axi --version
bearings-axi doctor
bearings-axi board
```

- `bearings-axi doctor` checks `FM_HOME` resolution, Firstmate scripts (`fm-bearings-snapshot.sh`, `fm-tasks-axi.sh`, `fm-captain-hold.sh`), `jq`, `tasks-axi`, away-posture status, snapshot readability, and `bearings-tui` reconcile binding. Always emits `problem_count` (including `0`).
- `bearings-axi` (no arguments) opens the interactive Kanban TUI on a TTY and prints the compact TOON board when piped or non-TTY.
- `bearings-axi board` always prints compact TOON (or JSON with `--json`) without opening a TUI.
- `bearings-axi tui` always opens the interactive TUI (exits `2` when not a TTY). Auto-refreshes every 60 seconds by default (`--refresh 0` disables; minimum `15`).

## Non-interactive commands

```sh
bearings-axi board [--home PATH] [--fm-root PATH] [--project NAME] [--column COL] [--owner HOME] [--all-decisions] [--all-landed] [--all-queued] [--timeout SECONDS] [--json]
bearings-axi show <task-id> [--full] [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi decide <task-id> --answer TEXT [--label TEXT] [--release] [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi defer <task-id> --until YYYY-MM-DD [--reason TEXT] [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi projects [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi recurring [--home PATH] [--fm-root PATH]
bearings-axi doctor [--home PATH] [--fm-root PATH] [--timeout SECONDS]
```

## Non-interference contract

- Reads go strictly through `fm-bearings-snapshot.sh --json --fields gate-text`, `fm-tasks-axi.sh show <id> --full`, batched `fm-tasks-axi.sh list --fields created,closed --limit 1000`, read-only `fm-captain-hold.sh` queries (`open`, `binding`), `data/projects.md`, `state/<id>.meta` existence checks for live-worker detection, `data/recurring.toml` with job activity file mtimes and bounded job report files, and bounded read-only scout report previews.
- Writes go strictly through `fm-captain-hold.sh` (`answer` / `answers`, `hold --until`, and `reconcile-requests` when `bearings-tui` is bound).
- Never acquires `state/.lock`, never touches `state/.wake-queue`, watchers, worker inboxes, or `data/backlog.md` directly.

## Output and errors

All non-interactive output is a single TOON document on stdout (or JSON with `board --json`). Bare `--version`, `-v`, and `-V` print `bearings-axi <version>`.

Exit codes: `0` success, `1` Firstmate/snapshot/away-gate/refusal failure, `2` invalid CLI usage (unknown flag, missing required value, invalid date, or `tui` without a TTY). Errors emit `error` and `help[]` on stdout.
