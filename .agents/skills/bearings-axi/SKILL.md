---
name: bearings-axi
description: "Visualize Firstmate projects and tasks in a Kanban TUI or compact TOON CLI, inspect task details, and record captain decisions without interfering with Firstmate operations."
---

# bearings-axi

Use `bearings-axi` from the shell to inspect a Firstmate fleet's Kanban board, read full task details, list registered projects or recurring jobs, or record captain decisions safely through Firstmate's own scripts.

If `bearings-axi` is not installed globally on `PATH`, run any command below with pinned `uvx`:

```sh
uvx bearings-axi==0.1.2 --version
uvx bearings-axi==0.1.2 doctor
uvx bearings-axi==0.1.2 board
```

## Readiness and ambient context

If the session includes a `bearings-axi context` block, read its `ready`, `scope`, and `counts` fields before running additional queries. When needed, run `bearings-axi context` for a compact, directory-aware, bounded, read-only Firstmate summary. The optional `bearings-axi setup hooks` command enables this context in Claude Code, Codex, and OpenCode. Set up hooks only on explicit user request. Installing hooks requires a persistent install (`uv tool install bearings-axi==0.1.2` or `pipx install bearings-axi==0.1.2`); install from `uvx`/`pipx run` is refused because those environments are disposable, while `--status`, `--dry-run`, and `--uninstall` still work from any install.

```sh
bearings-axi --version
bearings-axi doctor
bearings-axi board
```

- `bearings-axi` (no arguments) opens the interactive Kanban TUI on a TTY and prints the compact TOON home view when piped or non-TTY (including an exit-`0` unconfigured view when `FM_HOME` is unset).
- `bearings-axi doctor` checks `FM_HOME` resolution, Firstmate scripts (`fm-bearings-snapshot.sh`, `fm-tasks-axi.sh`, `fm-captain-hold.sh`), `jq`, `tasks-axi`, away-posture status, snapshot readability, and `bearings-tui` reconcile binding. Always emits `problem_count` (including `0`).
- `bearings-axi board` always prints compact TOON (or JSON with `--json`) without opening a TUI.
- `bearings-axi tui` always opens the interactive TUI (exits `2` when not a TTY). Auto-refreshes every 60 seconds by default (`--refresh 0` disables; minimum `15`).

## Non-interactive commands

<!-- generated:cli:start -->
```sh
bearings-axi board [--home PATH] [--fm-root PATH] [--project NAME] [--column COL] [--owner HOME] [--fields LIST] [--all-decisions] [--all-landed] [--all-queued] [--timeout SECONDS] [--json]
bearings-axi show <task-id> [--full] [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi decide <task-id> --answer TEXT [--label TEXT] [--release] [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi defer <task-id> --until YYYY-MM-DD [--reason TEXT] [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi projects [--home PATH] [--fm-root PATH] [--fields LIST] [--timeout SECONDS]
bearings-axi recurring [--home PATH] [--fm-root PATH] [--fields LIST]
bearings-axi doctor [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi context [--home PATH] [--fm-root PATH] [--timeout SECONDS]
bearings-axi setup hooks [--project | --user] [--status | --uninstall] [--dry-run]
bearings-axi tui [--home PATH] [--fm-root PATH] [--project NAME] [--refresh SECONDS] [--timeout SECONDS] [--all-decisions]
```

- Version: `0.1.2` (`--version`, `-v`, `-V` print bare `0.1.2`).
- `projects` defaults to 4 fields (`name,status,latest_activity,mode`); request additional fields with `--fields` (`yolo,forge,pr,branch,description`).
- `recurring` defaults to 4 fields (`id,name,schedule,last_activity`); request additional fields with `--fields` (`runner,project,source,notes,report`).
- `board` defaults to 3–4 compact fields per column; request explicit fields for cards and warnings with `--fields` (`id,column,owner,title,summary,state,kind,repo,project,filed,activity_at,artifact,pr_url,reason,blocked_by,doing,question,name,what`).
- `decide` is idempotent for verified no-ops: an already-closed or already-released `skipped:` result from `fm-captain-hold.sh` returns `status: skipped` with exit `0`, while genuine refusals or write failures exit `1`.
<!-- generated:cli:end -->

- `show` includes the registered project's name and `description` from `data/projects.md` when available, as plain text; unregistered, unassigned, or description-less projects show just the repository name.
- In the TUI, opened card details and the Projects drawer (`p`) show each registered project's description beside its name as plain text; unregistered, unassigned, or description-less projects show just the name.

## Non-interference contract

- Reads go strictly through `fm-bearings-snapshot.sh --json --fields gate-text`, `fm-tasks-axi.sh show <id> --full`, batched `fm-tasks-axi.sh list --fields created,closed --limit 1000`, read-only `fm-captain-hold.sh` queries (`open`, `binding`), `data/projects.md`, `state/<id>.meta` existence checks for live-worker detection, `data/recurring.toml` with job activity file mtimes and bounded job report files, and bounded read-only scout report previews.
- Writes go strictly through `fm-captain-hold.sh` (`answer` / `answers`, `hold --until`, and `reconcile-requests` when `bearings-tui` is bound).
- Never acquires `state/.lock`, never touches `state/.wake-queue`, watchers, worker inboxes, or `data/backlog.md` directly.

## Output and errors

All non-interactive output is a single TOON document on stdout (or JSON with `board --json`). Bare `--version`, `-v`, and `-V` print the bare version string (e.g. `0.1.2`).

Exit codes: `0` success (including verified idempotent no-ops and bare non-TTY unconfigured home view), `1` Firstmate/snapshot/away-gate/refusal failure, `2` invalid CLI usage (unknown flag, repeated option, missing required value, invalid date, or `tui` without a TTY). Errors emit `error` and `help[]` on stdout, listing valid flags inline on unknown/repeated flag errors.
