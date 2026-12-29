<div align="center">

<img src="images/logo.svg" alt="ChatSift Logo" width="112" height="112">

# ChatSift

**Turn your daily AI conversations into structured Obsidian notes and an evolving, topic-organized Wiki.**

[![CI](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml/badge.svg)](https://github.com/bjfqdclf/chatsift/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

**English** · [简体中文](README.zh-CN.md)

[Website](https://sift.bjfqdclf.cn/en/) · [macOS App](#macos-app-recommended) · [Install CLI](#install-cli) · [First-Time Setup](#first-time-setup) · [Daily Usage](#daily-usage) · [Documentation](#more-documentation)

</div>

ChatSift consists of a **CLI tool** and a **native macOS app** sharing the same `sift` command engine, supporting **Claude Code, Codex, OpenCode, Gemini CLI, and Antigravity**. For example, if you debug a deployment outage with Codex in the morning and verify the fix with Claude Code in the afternoon, you can consolidate conclusions and action items from both tools in the evening—and revisit the exact troubleshooting steps on a topic page in your Wiki next time.

## macOS App (Recommended)

**On macOS, install the desktop app directly**—no terminal required to get started: download the `.dmg` → drag into **Applications** → follow the built-in 6-step **Onboarding Guide** on first launch to install the CLI, connect your AI agents, configure your LLM endpoint, and set up your knowledge base. After that, just click **Run All** once a day.

- Download: [sift.bjfqdclf.cn/dmg](https://sift.bjfqdclf.cn/dmg) (~2.3 MB, requires macOS 14+)
- Website & Docs: [sift.bjfqdclf.cn/en/](https://sift.bjfqdclf.cn/en/) · [macOS App Guide](https://sift.bjfqdclf.cn/en/docs/macos.html)
- Ad-hoc signed: if macOS Gatekeeper blocks the first launch, right-click → **Open**, or run `xattr -dr com.apple.quarantine /Applications/ChatSift.app`

The app focuses purely on UI and orchestration (native SwiftUI window + menu bar control center) while delegating all core workflows to your local `sift` subprocess, so note formats and CLI behavior stay 100% consistent with the terminal. Key capabilities include:

- **CLI Manager** (install / upgrade / uninstall via `uv tool`, automatically checking whether you're on the latest GitHub Release) and **Integrations** (visual Hook / Skill / MCP management per agent)
- **6-step Onboarding Guide** on first launch and **automatic update checks** (with one-click in-app self-update and relaunch)
- **Scheduled Tasks** (daily automated summarize → digest → compile for today or yesterday via `launchd` / `cron`, with missed-run catch-up)
- **Local Search (`⌘9`)** for read-only full-text search across Wiki pages and daily notes (sources / sessions / TODOs) with keyword highlighting, scope filters, keyboard navigation, and Finder reveal (matching `sift search` in the terminal)
- **Ingest Raw Sources** card on the Summarize page to preview Markdown files under `raw/`, selectively ingest chosen articles into Wiki pages via the task queue, and inspect per-file results (excluded from **Run All** by default; toggleable on the card)

On Linux or prefer the terminal? Follow the CLI setup below—all core features are identical.

## Install CLI

Make sure you have Python 3.12+, [uv](https://docs.astral.sh/uv/), and at least one logged-in AI CLI tool. On macOS or Linux, run:

```bash
uv tool install git+https://github.com/bjfqdclf/chatsift
sift
```

If `sift` is not found after installation, run `uv tool update-shell` and reopen your terminal.

Once installed, `sift` is the entry point for everything: ↑ ↓ to navigate, Enter to confirm, `q` to quit.

| Interactive TUI (`sift`) | Wiki Graph (`sift wiki serve`) |
| --- | --- |
| [![Interactive TUI](images/tui.png)](images/tui.png) | [![Wiki Graph](images/graph.png)](images/graph.png) |

## First-Time Setup

On macOS, the app launches a 6-step **Onboarding Guide** that walks you through installing the CLI, connecting agents, configuring your LLM API, and picking a knowledge base directory—equivalent to the three CLI steps below.

1. **Choose "One-Click Setup" (`sift setup`)**. Enter a project directory when prompted (press Enter to initialize the default vault at `~/chatsift/chatsift-knowledge/`). Existing configurations display the current vault path.
2. **Select AI tools to integrate**. Usually "Auto-detect" is all you need. To let your AI agents query your Wiki and daily notes (sessions / digests / TODOs) read-only, register the `chatsift-wiki` MCP server at the same time. Review and confirm the plan to install skills, hooks, and run an automatic health check.
3. **Configure "Settings → LLM Endpoint" (optional)**. Required for merging daily digests and compiling Wiki pages via an OpenAI-compatible API base URL, API key, and model (verified with a live connection test before saving). Skip this step if you only need daily notes.

If you later switch to a different knowledge base directory, previously registered agent MCP configs still point to the old vault. The macOS app runs a read-only check after switching and displays an **"MCP still points to old vault"** banner; clicking **Sync Now** confirms and runs `sift mcp install --agent <id>` (backing up configs to `.codex-backups/` before writing, preserving third-party MCP entries, and never silently modifying `.env`). In the terminal, run `sift mcp status --json` for the same read-only check.

For **Codex**, you must manually trust the ChatSift hook inside Codex's `/hooks` menu before in-session summaries auto-save. Both `sift doctor` and the macOS Integrations view verify the exact `[hooks.state.*]` entry in `config.toml` matching ChatSift's Stop hook (`trusted = true` or `trusted_hash`), preventing false positives when only other hooks are trusted. Run **Settings → Doctor** (`sift doctor`) at any time to verify your setup.

## Daily Usage

At the end of your workday, run `sift` in the terminal—or click **Run All (`⌘↩`)** in the macOS app to queue the full pipeline automatically.

### Generate Daily Notes & Wiki (Recommended)

1. Choose **"One-Click Summarize"**, check the tools you used today with Space, press Enter, and pick the date.
2. ChatSift invokes each selected agent to generate its daily summary, merges and deduplicates the day's notes, extracts TODOs, and incrementally compiles or updates topic pages in your Wiki.
3. Choose **"Open Wiki Graph"** (`sift wiki serve`) to browse nodes in your local browser, or open `chatsift-knowledge/` directly as an Obsidian vault. For graphs exceeding 200 nodes, the viewer automatically switches to a spatial grid for smooth rendering, pauses layout updates once settled, and wakes on demand during drag, filter, zoom, or resize; filtering large graphs re-layouts only visible nodes and restores the full graph when cleared.

### Search Local History

Press `⌘9` in the macOS app to open **Search**, or run `sift search` in the terminal:

```bash
sift search "git worktree"              # All: Wiki pages + daily notes
sift search "todo" --scope daily        # Daily notes only (sources / sessions / TODOs)
sift search "config" --scope wiki --json # Compiled Wiki pages only, JSON output
```

Search is strictly local and read-only—no LLM or agent calls, no network access, and no disk writes. Directories like `raw/articles`, `.backups/`, and hidden files are excluded. See [CLI Reference](https://sift.bjfqdclf.cn/en/docs/cli.html#search) and [Knowledge Base & Wiki](https://sift.bjfqdclf.cn/en/docs/wiki.html#search).

### Ingest `raw/` Markdown Sources

Drop articles, clippings, or personal notes as Markdown files under `raw/articles/`, `raw/clippings/`, `raw/notes/`, or `raw/personal/`, then use the **Ingest Raw Sources** card on the macOS app's Summarize page:

1. Opening the page triggers an automatic read-only preview (or click **Refresh Preview**), making zero LLM calls and writing nothing to disk. All pending items (including those beyond the 50-item display cap) are selected by default; unchanged items are disabled. Quick actions include **Select All Pending**, **Clear**, and **New Only** (individual selection supports up to 300 items; selecting all pending has no cap).
2. Click **Ingest N Sources** when at least one pending item is selected. The confirmation panel summarizes selected, unselected pending, unchanged, and hidden selected counts before queuing execution: selecting all pending runs `sift ingest --json`, while a strict subset passes exact absolute paths in preview order (`sift ingest --json <paths...>`), leaving unselected files untouched in `raw/`. The Activity view reports written / skipped / failed counts, and completed items can be opened directly or revealed in Finder. Files removed, renamed, or non-Markdown after preview are reported as per-item failures without blocking the rest.
3. If an older CLI does not return `path` fields in preview JSON, the card gracefully falls back to full-batch ingestion (`sift ingest --json`) and prompts you to upgrade the CLI.
4. Optionally check **"Include raw ingestion in Run All"** (off by default) to append `sift ingest --json` after summarize → digest → compile. You can also run `sift ingest --dry-run` or `sift ingest` directly in the terminal.

Original files under `raw/` are strictly read-only and are never modified, moved, or deleted. See [Knowledge Base & Wiki](https://sift.bjfqdclf.cn/en/docs/wiki.html#ingest).

### Daily Notes Only & Scheduled Runs

Choose **"Summarize Today"** to generate notes for selected tools and inspect them via **"View Notes"**, or use **"Summarize by Date"** to backfill past conversations. If daily notes already exist, you can run **"Digest Day"** and **"Compile Wiki"** independently, or re-run **"Compile Wiki"** alone if only compilation failed.

To automate summarize, digest, and compile at a fixed time every day, configure a schedule: run `sift schedule set --time 23:30 --target today` (summarize today at 23:30) or `sift schedule set --time 00:30 --target yesterday` (summarize yesterday at 00:30), or configure it in the TUI / macOS **Schedule** view (`⌘8`). Before saving or enabling, ChatSift runs a preflight check on the selected agent CLIs and LLM endpoint (listing remediation hints on missing prerequisites; pass `--yes` in scripts or `--only-summary` for summary-only runs). Missed runs due to sleep or shutdown are automatically caught up within 3 days, with up to 1 automatic retry on failure. View execution history, failure reasons, and catch-up timestamps via **Schedule → Execution History** or `sift schedule history`, and retry failed runs in one click. See [CLI Reference](https://sift.bjfqdclf.cn/en/docs/cli.html#schedule).

| What you want to review | Path inside your vault |
| --- | --- |
| A single tool's Q&A, commands, and decisions for a day | `raw/sessions/<date>/<source>.md` |
| Merged daily record across all tools | `wiki/sources/<date>.md` |
| Action items and TODOs extracted for that day | `raw/todo/<date>.md` |
| Topic-organized knowledge and workflows across dates | `wiki/index.md` |

### What Data Is Read

- **Menu / CLI summarization (`sift summarize`)** reads local session logs from the selected tool for the target date and sends them to that tool to generate a summary (using that tool's own model quota). Re-running for the same date and source backs up the existing note to `.backups/daily/` (keeping the last 20 backups) before atomic replacement. If you manually edit the note while generation is in progress, ChatSift pauses and warns instead of overwriting your edits (use `sift summarize --force` in the terminal to override). Hooks writing to the same path also back up and replace atomically.
- **Digest, compile, and ingest** send structured notes or `raw/` documents to your configured OpenAI-compatible LLM endpoint, which may incur API usage costs.
- **Using `/sift-daily-summary` inside an AI session** triggers the ChatSift hook only when a response matches the structured summary format. It never scans historical sessions and silently ignores ordinary replies.

- **Pre-write credential notice (local, warn-only by default)**: Before writing newly generated content, `sift summarize`, `sift hook`, `sift digest`, `sift compile`, `sift ingest`, and `sift pipeline` scan it in memory for high-confidence credentials (API keys, GitHub / Slack tokens, AWS / Google keys, Bearer tokens, private-key blocks, long credential assignments). Default `warn` only prints redacted notices (path, line, kind; never the value) to stderr and **does not modify the written content, block writes, or change exit codes**; `--json` adds `secret_warnings` / `secret_warnings_truncated` only on hits. Pass `--redact-secrets` to replace matched values in this run's written content with `[REDACTED:<kind>]`, or `--allow-secrets` to skip scanning and notices. Detection is local only: no model calls, no network, and no original credential values are emitted. It relies on high-confidence patterns, **does not guarantee coverage of every sensitive value**, and does not retroactively clean existing notes, backups, or content already seen by the model. `--no-write` / `--dry-run`, projects-only metadata refreshes, skipped branches, and derived/index files are not scanned; the macOS client only parses and displays notices and never adds `--redact-secrets` automatically. See [CLI Reference](https://sift.bjfqdclf.cn/en/docs/cli.html#pre-write-credential-scan) for details.

- **Local session exclusion rules (optional)**: Inactive by default; when `exclusions.json` does not exist, summarization and hook behavior remain unchanged. To exclude sensitive sessions by source, project path, or session path, manually create `~/.config/chatsift/exclusions.json` (respecting `XDG_CONFIG_HOME`), for example:

  ```json
  {
    "version": 1,
    "rules": [
      {"source": "claude", "kind": "project", "value": "~/dev/client-a"},
      {"source": "codex", "kind": "project", "value": "/Users/me/work/**"},
      {"kind": "session", "value": "~/.claude/projects/-Users-me-client-a/*.jsonl"},
      {"source": "antigravity"}
    ]
  }
  ```

  Rules evaluate only source, project path, and session path (no transcript body scanning or content redaction). Matched sessions are excluded from summary prompts, never sent to models, and ignored by hooks. Malformed configs or invalid rules fail closed: summarization aborts with an error, hooks refuse to write with a stderr warning, and `sift doctor` reports `WARN`. OpenCode requires re-running `sift setup-hooks --opencode` so the plugin passes `cwd` (older plugins still support source-level rules); Antigravity lacks project metadata during collection and supports source-level or session-path rules. Remove the file or clear `rules` to disable.

- **Local hook run log (diagnostics)**: Every `sift hook` call appends one short entry to `~/.config/chatsift/hook-status.json` (respecting `XDG_CONFIG_HOME`, `0600`, atomic write; local only, never synced) recording time, source, and result (`written`, skipped reasons, write failure, error) plus optional target date and an 8-character SHA-256 prefix of the project path. It never stores reply text, prompts, session IDs, raw paths, or project names. Up to 50 recent entries (20 per source, 30 days) are kept; record failures are silent and never change hook output or exit code. View with `sift hook-status` (supports `--json`, `--since`, `--source`, `--result`, `--follow`, `--export <path|->`, `--audit`), clear with `sift hook-status --clear`, or disable recording with `SIFT_HOOK_STATUS=0` in the environment or `~/.config/chatsift/.env`. `sift doctor` also reports the latest hook result (a recent `failed_write`/`error` shows a warning; `--json` available), and the macOS Integrations view shows a top reason-distribution summary plus the latest trigger per agent (stale after 7 days); its Clear Run Log confirmation calls `sift hook-status --clear` through the CLI instead of writing the config directory directly.

## More Documentation

- [Official Website — sift.bjfqdclf.cn/en/](https://sift.bjfqdclf.cn/en/) · Feature overview, desktop + CLI workflow, and full documentation hub
- [Documentation](https://sift.bjfqdclf.cn/en/docs/) · [Setup & Configuration](https://sift.bjfqdclf.cn/en/docs/setup.html) · [Knowledge Base & Wiki](https://sift.bjfqdclf.cn/en/docs/wiki.html) · [CLI Reference](https://sift.bjfqdclf.cn/en/docs/cli.html) · [macOS App](https://sift.bjfqdclf.cn/en/docs/macos.html)
- [macOS App Source & Architecture](apps/macos/README.md) · Native SwiftUI window + menu bar app wrapping `sift` with built-in CLI manager, Hook / Skill / MCP integrations, and onboarding guide (macOS 14+)
- [Download macOS App](https://sift.bjfqdclf.cn/dmg) · Current release `ChatSift-2.1.4.dmg` (drag to Applications); previous builds on [Releases](https://github.com/bjfqdclf/chatsift/releases)

[MIT](LICENSE) © 2026 Leianhua
