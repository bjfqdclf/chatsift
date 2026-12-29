# ChatSift for macOS

**English** · [简体中文](README.zh-CN.md)

A native SwiftUI desktop and menu bar app for macOS. All business logic (summarizing, digesting, compiling, linting, and environment checks) is delegated to the local `sift` CLI so behavior never diverges from the terminal.

Download installer: [ChatSift-2.1.4.dmg](https://sift.bjfqdclf.cn/dmg) (~2.3 MB, ad-hoc signed; on first launch, right-click → **Open** or run `xattr -dr com.apple.quarantine /Applications/ChatSift.app`). Website & online docs: [sift.bjfqdclf.cn/en/](https://sift.bjfqdclf.cn/en/) · [macOS App Guide](https://sift.bjfqdclf.cn/en/docs/macos.html).

## Features & Workspaces

| View | Capabilities |
| --- | --- |
| **Overview** | Today's completion ring, total note count, per-source status, and recent notes. Displays an **Open TODOs** card (when the todo directory exists) showing up to 5 items by default (date, pin badge, priority, source, project, 2-line preview, duplicate dates; click to open the source file). Includes an options menu (7 / 14 / 30-day window, priority / high-only filter, group by day / week / month / source / project, cross-day dedup, daily desktop reminder persisted in `.chatsift-todo.json`), completion checkbox (confirm → backup to `.backups/todo` → atomic `- [x]` update), context-menu pinning, and inline expand/collapse. Clicking **Summarize** pre-selects today and that source; vault changes auto-refresh via FSEvents with 350ms debounce (plus `⌘R`). |
| **Summarize** | Date picker and multi-source selector in one card with read-only coverage scanning (`raw/sessions/<date>/` first, `Daily/` fallback; non-empty `.md` files only). Shows `X/5` coverage, missing sources, per-source chip badges (`Has note` / `No note` / `Checking…` / `Unavailable`), mtime and character count, and a direct **Open** button. Provides **Select Missing Sources (N)**, a persistent **Default Sources Only** toggle (`missingSourcesOnlyDefaults`), and **Select Missing & Run…** (with confirmation, summary step only). Calendar dots indicate partial (orange) vs. complete (accent) coverage with hover tooltips and VoiceOver labels. Bottom bar **Run All (`⌘↩`)** chains summarize → digest → compile; each step can also run standalone, and pending commands can be expanded for inspection. When local exclusion rules match, an inline in-memory notice below the source grid reports skipped sources and session counts without modifying settings or UserDefaults. After summarize / digest / compile / ingest / pipeline runs, a read-only credential notice shows `⚠️ 发现 N 处疑似凭据（未修改内容，可用 --redact-secrets 打码）` (or `已打码 N 处疑似凭据`) parsed from CLI stderr / JSON; it never stores values, modifies settings, or injects `--redact-secrets`. |
| **Search** | `⌘9` read-only local search across Wiki pages and daily notes with scope tabs, keyword highlighting, arrow/Enter navigation, Finder reveal, project capsule tags, and multi-facet filtering (see [Search](#search) below). |
| **Schedule** | Daily automated summarize → digest → compile at a configured `HH:MM` (`Asia/Shanghai`) for today or yesterday, backed by `sift schedule`. Displays saved schedule sources (flagging **Custom Sources** when differing from Default Sources, with confirmed sync), preflight status, next run date, and log path. Execution History separates **Scheduled Runs** and **Run Now** (`manual_records`), displaying reused sources per attempt, direct log access, one-click retry (reusing succeeded sources by default), and a secondary **Force Fresh Retry…** (`--fresh`) with confirmation and CLI version gating (`>= 2.0.6`). |
| **Activity** | Explicit stage progress, elapsed timer, process-tree abort, full streaming logs, and the last 20 run records with output tails and failure log links. The live run log area also shows the current credential notice line and its VoiceOver label. |
| **Graph** | Launches the local read-only graph server (`sift wiki serve`) embedded in-app, supporting canvas refresh without restarting the server, opening in external browser, and dedicated server logs. Continues running in the background after leaving the view or closing the window until explicitly stopped or quitting the app. |
| **Doctor** | Read-only environment checks grouped by Failed / Warning / Passed with clickable stat filters. Includes an independent **Wiki Lint** card running `sift wiki lint --json --dry-run` with severity counts, search/code filtering, 100-item pagination, Markdown export, optional near-duplicate detection, direct file opening / Finder reveal, and an overflow menu entry **Open Session Exclusion Rules…** (read-only reveal of `exclusions.json` or its config directory without creating files). |
| **CLI** | Displays `sift` install path, CLI and `uv` versions, and whether the CLI matches the latest GitHub Release (independent of the app version). Supports one-click install, upgrade, reinstall, and uninstall from GitHub or a local path with live `uv` output. |
| **Integrations** | Visual management of **Hooks, Skills, and MCP** across Claude Code, Codex, OpenCode, Gemini CLI, and Antigravity. Shows per-agent status (Installed / Update Available / Not Installed / Trust Required), detects stale MCP vault paths after switching vaults, and offers confirmed one-click syncing via `sift mcp install --agent <id>`. The top summary area shows a reason-distribution row from all `hook-status.json` entries (non-zero results only) plus a stale notice when the latest trigger is over 7 days old; configured hooks also show a read-only line with the latest trigger (relative time / date · result; failures / stale in warning color, "尚无触发记录" when none), refreshed whenever the status list is refreshed. Clearing run history requires confirmation and runs `sift hook-status --clear` through the CLI (the app never writes the config directory itself); a `sift hook-status --audit` command hint is listed for IDEA-0045 association checks. |
| **Settings** | Graphical LLM endpoint editor (fetch & search models, live test before saving via `sift model set`), default sources, vault switcher with stale-MCP warnings, **Dock Icon** toggle (menu-bar-only mode), **About → Updates** (in-app self-update for the app and `uv tool upgrade` for CLI), and advanced overrides for `sift` path, `SIFT_HOME`, and graph port. |

The **Summarize** view initializes with your default sources without persisting ad-hoc overrides; click **Restore Defaults** to reset. The menu bar **Summarize Today** action runs each default source sequentially and stops on failure or abort without running digest or compile.

The **Open TODOs** card and menu bar section scan `raw/todo/` (falling back to `DailySiftTODO/`) directly via `FileManager` without invoking the CLI or LLM. The app only writes in two confirmed places: marking a TODO complete (with backup to `.backups/todo/<timestamp>/...` and atomic replacement) and saving TODO view preferences/pins to `.chatsift-todo.json`.

**Window + Menu Bar Persistence**: Closing the main window (`⌘W` or `⌘H`) keeps the app alive in the menu bar; clicking the Dock icon, **Open Main Window**, or a view shortcut brings the existing window back without losing state. The sidebar smoothly collapses to an 80pt icon rail (via toolbar toggle or dragging below 176pt) and expands up to 260pt.

**First-Launch Onboarding Guide (`⌘?`)**: A 6-step in-window sheet (**Welcome → Install CLI → LLM Endpoint → Connect Agents → Select Vault → First Summary**) showing live status and letting you complete each step directly inside the dialog. Every step can be skipped or dismissed with `Esc`, and the guide can be reopened anytime from **Help → Onboarding Guide** or **Settings → About**.

## Search

Open **Search** from the sidebar or with `⌘9` to run read-only local queries via `sift search` without occupying the main task queue, invoking models, or writing to disk. Inputs debounce at 300ms (Enter queries immediately), scope switches (All / Wiki / Daily Notes) trigger instant re-queries, and newer queries cancel stale subprocesses (up to 20 results displayed by default).

- Highlighted snippets, `↑`/`↓` keyboard selection, Enter or click to open, right-click **Reveal in Finder**.
- Project capsule badges on rows with non-empty `projects` (collapsing beyond 4 into `+N` with full tooltip/accessibility labels).
- Project filter menu populated via `sift projects list --json` merged with active result projects, persisted in `UserDefaults` (`searchProjectPreference`).
- Facet filter bar below the search input:
  - **Date range** (All Time / Last 7 Days / Last 30 Days / Custom `YYYY-MM-DD` range with inline validation)
  - **Sources** (multi-select OR + Exclude Sources submenu; disabled in Wiki scope)
  - **Kinds** (scope-aware multi-select OR + Exclude Kinds submenu with facet counts)
  - All filter preferences persist across restarts via `UserDefaults`, and the **Saved Searches** menu lets you save, apply in one click, and delete named filter combinations (`searchSavedSearchesPreference`).
- Graceful fallback when paired with an older CLI that does not recognize the new filter flags (surfaces an upgrade hint instead of silently dropping filters).

## Raw Source Ingestion (`sift ingest`)

The **Ingest Raw Sources** card on the Summarize view runs `sift ingest --dry-run --json` for a read-only preview of Markdown files under `raw/`, allowing per-file selection before queuing ingestion:

- Unreadable, non-UTF-8, removed, or oversized (>10 MiB) items are flagged with a red **Failed** badge and single-line error summary (full text in tooltip/VoiceOver), excluded from selection and pending counts.
- Selecting all pending items runs `sift ingest --json`; selecting a strict subset passes exact absolute paths (`sift ingest --json <paths...>`). Per-item results and failures are shown directly on the card.

## Wiki Lint (Doctor View)

Below the environment checks on the Doctor view, the **Wiki Lint** card runs an isolated read-only `sift wiki lint --json --dry-run` subprocess (never writing reports, mutating files, or blocking the main task queue):

- Strict memory/time limits (30s timeout, 8 MiB stdout cap), generation-guarded cancellation, and automatic refresh after a successful `sift compile` if results were already loaded.
- Severity cards (Error / Warning / Info), live keyword/code filtering, 100-item pagination, **Copy as Markdown** (for all matching items, without absolute paths), strict path-boundary validation before opening or revealing files, and an opt-in **Find Near Duplicates** toggle (`--near-duplicates`).
- **Generate & Open…** requests explicit write confirmation before running `sift wiki lint` via the main queue to write `outputs/lint.md`. Older CLIs without `--json` support fall back cleanly to log-based execution.

## Progress, Fault Tolerance & Abort

- **Explicit stages**: Parses real pipeline stages (`summarize`, `digest`, `compile`, `ingest`, `setup`) instead of fake percentages, falling back to a spinner, elapsed time, and latest output line.
- **Process-tree abort (`⌘.`)**: Sends `SIGINT` to the `sift` parent and all descendant agent processes, escalating to `SIGTERM` after 2.5s and `SIGKILL` after 5s to prevent orphaned agent processes.
- **Serial queue & deterministic ordering**: Multi-source runs execute serially in `AgentSource.allCases` order; empty sources (exit code `3`) skip cleanly, manual-edit conflicts (exit code `4`) pause safely, lock contention (exit code `5`) reports a busy state without retrying, and other errors retry up to 3 times.
- **Independent updates**: App and CLI version checks compare independently against GitHub Releases (falling back to `/releases/latest` redirect on 403/429 rate limits). App self-update downloads `ChatSift-<version>.dmg`, verifies `Info.plist`, replaces the bundle, removes quarantine attributes, and relaunches automatically; CLI upgrades run `uv tool upgrade`.
- **Keyboard shortcuts**: `⌘1`–`⌘9` switch workspaces (`⌘8` Schedule, `⌘9` Search), `⌘,` Settings, `⌘↩` Run All, `⌘.` Abort, `⌘?` Onboarding Guide, `Esc` dismiss guide.

## Build & Run

```bash
cd apps/macos
./scripts/build-app.sh            # release build -> dist/ChatSift.app
open dist/ChatSift.app
```

Debug build: `./scripts/build-app.sh debug`; compile only: `swift build`.

Package DMG:

```bash
./scripts/build-dmg.sh            # outputs dist/ChatSift-<version>.dmg with size & SHA-256
```

Requires macOS 14+ and Xcode Command Line Tools (Swift 6). Builds use ad-hoc signing (no Developer ID certificate required).

## Release Checklist

1. **Bump versions**: Run `./scripts/bump-version.sh <version>` from the repo root to synchronize `pyproject.toml`, `Info.plist` (`CFBundleShortVersionString`), all English and Chinese READMEs (`ChatSift-<version>.dmg`), built-in skill versions, and `uv.lock` (increment `CFBundleVersion` separately as needed). Both `pytest` and `./scripts/build-dmg.sh` enforce version consistency across all files.
2. **Write release notes**: Create `docs/release/v<version>.md` locally (kept out of git) and validate with `./scripts/check-release.sh`.
3. **Build & publish**:

```bash
./scripts/build-dmg.sh release
gh release create v<version> "dist/ChatSift-<version>.dmg" \
  --title "ChatSift <version>" \
  --notes-file ../../docs/release/v<version>.md
```

Run `./scripts/check-release.sh --require-tag` after tagging to verify tag alignment before uploading. The release asset must be named `ChatSift-<version>.dmg` with matching `Info.plist`, `pyproject.toml`, and tag versions (`v2.1.0` → `2.1.0`).

## Headless Self-Checks

```bash
CHATSIFT_SELFCHECK=1 dist/ChatSift.app/Contents/MacOS/ChatSift     # Config, paths, and note counts
CHATSIFT_SMOKE=1 dist/ChatSift.app/Contents/MacOS/ChatSift         # Live sift doctor subprocess + parser test
CHATSIFT_PLAN=1 dist/ChatSift.app/Contents/MacOS/ChatSift          # Expanded pipeline command queue
CHATSIFT_MODEL=1 dist/ChatSift.app/Contents/MacOS/ChatSift         # Isolated model set/clear check
CHATSIFT_VERSION=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # App version + sift --version
CHATSIFT_UPDATE=1 dist/ChatSift.app/Contents/MacOS/ChatSift        # Release check & self-update preflight
CHATSIFT_UPDATE_UI=1 dist/ChatSift.app/Contents/MacOS/ChatSift     # Offscreen update card PNG snapshots
CHATSIFT_LAYOUT=1 CHATSIFT_LAYOUT_WIDTH=1200 dist/ChatSift.app/Contents/MacOS/ChatSift # Layout width & screenshots
CHATSIFT_CLI=1 dist/ChatSift.app/Contents/MacOS/ChatSift           # uv / uv tool status
CHATSIFT_INTEGRATIONS=1 dist/ChatSift.app/Contents/MacOS/ChatSift  # Read-only Hook/Skill/MCP scan (5 agents)
CHATSIFT_GUIDE=1 .build/debug/ChatSift                             # Render onboarding steps to PNG
```

## Architecture & Directory Structure

- **Thin CLI wrapper**: All mutations, LLM calls, and vault writes go through `sift` subprocesses.
- **Non-invasive config**: `SIFT_HOME` overrides are passed via child process environment without editing `~/.config/chatsift/.env`.
- **Native read-only scanning**: Today's notes, counts, and recent 14-day TODOs are read directly with `FileManager` for instant launch rendering, monitored via FSEvents (`VaultFileMonitor`).
- **ATS**: `Info.plist` enables only `NSAllowsLocalNetworking` for the local Wiki graph server.

```text
apps/macos/
├── Package.swift
├── Resources/Info.plist
├── scripts/build-app.sh
└── Sources/ChatSift/
    ├── ChatSiftApp.swift          # @main: single-instance Window + MenuBarExtra + commands
    ├── AppModel.swift             # State, persistence, subprocess queue, graph lifecycle
    ├── Support/
    │   ├── SiftEnvironment.swift  # Agent sources, .env parsing, sift discovery, dates
    │   ├── VaultScanner.swift     # Vault scanning (today / recent / counts / TODOs)
    │   ├── TodoOverview.swift     # TODO config, scan, grouping, dedup, atomic completion
    │   ├── VaultFileMonitor.swift # FSEvents vault watcher
    │   ├── SiftRunner.swift       # Process + Pipe streaming runner
    │   ├── CLIManager.swift       # uv discovery, tool commands, version comparison
    │   ├── Integration.swift      # Hook / Skill / MCP targets & read-only scanner
    │   ├── Guide.swift            # Onboarding step definitions
    │   └── SelfCheck.swift        # Headless self-checks
    └── Views/                     # Overview / Summarize / Search / Schedule / Activity / Graph / Doctor / CLI / Integrations / Settings / Guide / MenuBar / Logs
```

## UI Design Tokens

Design tokens live centrally in `Design/DesignSystem.swift`:

- **Material layering**: `.ultraThinMaterial` sidebar, native window background, translucent cards with subtle shadows and hairline borders.
- **Tactile feedback**: `PressableStyle` (`scale(0.97)`, 120ms ease-out) on clickable controls; hover changes background only without layout shift.
- **Restrained motion**: Keyboard-triggered actions skip animations; state transitions use critically damped springs (`response 0.34 / damping 1`) and respect `accessibilityReduceMotion`.
- **Typography & color**: System fonts, tabular numerals, semantic status colors restricted to `StatusDot` while body text stays strictly primary / secondary / tertiary.

## Known Limitations

- Requires macOS 14+ (single-architecture build matching the build host, not Universal).
- CLI installation/updates require local `uv` and network access to GitHub / PyPI.
- Not App Store sandboxed because spawning local `sift` and agent subprocesses requires `Process`.
