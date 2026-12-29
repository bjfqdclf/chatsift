import AppKit
import SwiftUI

/// Agent 集成页：把 sift 的 Hook、Skill 与 MCP 配置装进各个 agent。
///
/// 页面只做两件事：只读地展示「现在装了什么」，以及把安装 / 更新 / 移除交给
/// `sift setup-hooks` / `setup-skills` / `mcp install`。写盘、备份、合并第三方条目
/// 全部由 CLI 负责，app 不直接改 agent 的配置文件。
struct IntegrationView: View {
    @EnvironmentObject private var model: AppModel
    @State private var removal: RemovalTarget?
    @State private var showClearHookConfirm = false
    @State private var showSkills = false
    @State private var showCommands = false

    private var busy: Bool { model.isRunning || model.binaryURL == nil }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                header
                if model.binaryURL == nil { missingCLI }
                if model.integrations.isEmpty { placeholder } else {
                    summary
                    hookSummary
                    MCPSyncBanner()
                    ForEach(model.mergedIntegrations) { item in
                        card(item)
                    }
                }
                skills
                console
                notes
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .onAppear { model.refreshIntegrations() }
        .onChange(of: model.isRunning) { _, running in
            if !running { model.refreshIntegrations() }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            if !model.isRunning { model.refreshIntegrations() }
        }
        .alert(removal?.title ?? "", isPresented: Binding(
            get: { removal != nil },
            set: { if !$0 { removal = nil } }
        )) {
            Button("取消", role: .cancel) { removal = nil }
            Button("移除", role: .destructive) {
                if let removal { perform(removal) }
                removal = nil
            }
        } message: {
            Text(removal?.message ?? "")
        }
    }

    // MARK: - 头部

    private var header: some View {
        HStack(spacing: DS.Space.lg) {
            Image(systemName: "puzzlepiece.extension")
                .font(.system(size: 23, weight: .medium))
                .foregroundStyle(.tint)
                .frame(width: 48, height: 48)
                .background(Color.accentColor.opacity(0.13), in: RoundedRectangle(cornerRadius: DS.Radius.well))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("Agent 集成").font(DS.Typo.display(22))
                Text("把 sift 的 Hook、Skill 与 MCP 装进 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if model.isRunning {
                ProgressView().controlSize(.small)
                Text(model.runningTask ?? "")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Button { model.refreshIntegrations() } label: {
                Label("刷新状态", systemImage: "arrow.clockwise")
            }
            .buttonStyle(.pressable)
            .disabled(model.integrationsRefreshing)

            Button { model.installAllIntegrations() } label: {
                Label("全部安装", systemImage: "arrow.down.circle")
            }
            .buttonStyle(.pressableProminent)
            .disabled(busy)
            .help("依次写入全部 Hook、安装全部内置 Skill、注册 MCP")

            Menu {
                Button(role: .destructive) {
                    removal = .all
                } label: {
                    Label("移除全部…", systemImage: "trash")
                }
                .disabled(busy)
            } label: {
                Label("更多", systemImage: "ellipsis.circle")
                    .labelStyle(.iconOnly)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
        }
        .cardSurface()
    }

    private var missingCLI: some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 20))
                .foregroundStyle(DS.StatusColor.warn)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("先安装 sift CLI").font(DS.Typo.rowTitle)
                Text("Hook、Skill 和 MCP 都靠 sift 写入；装好 CLI 后回到这里点「刷新状态」。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: DS.Space.sm)
            Button { model.section = .cli } label: {
                Label("去 CLI 页", systemImage: "terminal")
            }
            .buttonStyle(.pressableProminent)
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: DS.Radius.card))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.card)
                .strokeBorder(DS.StatusColor.warn.opacity(0.28))
        }
    }

    // MARK: - 汇总

    private var summary: some View {
        let integrations = model.mergedIntegrations
        let hooks = integrations.filter { $0.hook.state == .installed }.count
        let skills = integrations.filter { $0.skills.state == .installed }.count
        let mcp = integrations.filter { $0.mcp.state == .installed }.count
        let total = integrations.count
        let needsSync = model.mcpPathCheck?.syncTargets.count ?? 0
        return HStack(spacing: DS.Space.md) {
            tile("Hook", symbol: "arrow.turn.down.right", done: hooks, total: total)
            tile("Skill", symbol: "books.vertical", done: skills, total: total)
            tile(
                "MCP",
                symbol: "antenna.radiowaves.left.and.right",
                done: mcp,
                total: total,
                note: needsSync > 0 ? String(localized: "\(needsSync) 个需同步", bundle: AppLanguage.currentBundle) : nil
            )
        }
    }

    private func tile(
        _ title: String,
        symbol: String,
        done: Int,
        total: Int,
        note: String? = nil
    ) -> some View {
        HStack(spacing: DS.Space.md) {
            Image(systemName: symbol)
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(done == total ? DS.StatusColor.ok : DS.StatusColor.warn)
                .frame(width: 24)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text("\(done)/\(total)").font(DS.Typo.display(18)).monospacedDigit()
                Text(title).font(DS.Typo.caption).foregroundStyle(.secondary)
                if let note {
                    Text(note)
                        .font(DS.Typo.caption)
                        .foregroundStyle(DS.StatusColor.warn)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    /// 顶部原因分布汇总（读取全部记录，只展示非零项）与清空入口；清空仍交给 CLI。
    private var hookSummary: some View {
        let status = model.hookStatus
        let caption = HookSummaryPresentation.caption(for: status)
        let stale = HookSummaryPresentation.staleNotice(for: status)
        let corrupt = status.corrupt && status.entries.isEmpty
        return VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(alignment: .firstTextBaseline, spacing: DS.Space.sm) {
                Image(systemName: "clock.arrow.circlepath")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 24)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Hook 运行记录")
                        .font(DS.Typo.rowTitle)
                    Text(caption)
                        .font(DS.Typo.caption)
                        .foregroundStyle(corrupt ? DS.StatusColor.warn : .secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    if let stale {
                        Text(stale)
                            .font(DS.Typo.caption)
                            .foregroundStyle(DS.StatusColor.warn)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: DS.Space.sm)
                Button("清空…") { showClearHookConfirm = true }
                    .buttonStyle(.pressable)
                    .disabled(busy || (status.entries.isEmpty && !status.corrupt))
                    .help("通过 sift hook-status --clear 删除本地运行记录")
            }
        }
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.card))
        .alert("清空 hook 运行记录？", isPresented: $showClearHookConfirm) {
            Button("取消", role: .cancel) {}
            Button("清空", role: .destructive) { model.clearHookStatus() }
        } message: {
            Text("会通过 sift hook-status --clear 删除本机 hook-status.json 里的运行记录，不影响 Hook、Skill、MCP 和已有笔记；下次触发 hook 后会重新记录。")
        }
    }

    // MARK: - 每个 agent

    private func card(_ item: AgentIntegration) -> some View {
        let source = item.source
        return VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                AgentSourceIcon(source: source, size: 15)
                    .foregroundStyle(tint(source))
                    .frame(width: 30, height: 30)
                    .background(tint(source).opacity(0.12), in: RoundedRectangle(cornerRadius: 8))
                    .accessibilityHidden(true)
                Text(source.title).font(DS.Typo.sectionTitle)
                StatusDot(color: color(item.state))
                Text(item.summary)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                Spacer(minLength: DS.Space.sm)
                pathMenu(source)
            }
            Divider().opacity(0.5)
            hookRow(item)
            skillRow(item)
            mcpRow(item)
        }
        .cardSurface()
    }

    private func hookRow(_ item: AgentIntegration) -> some View {
        let source = item.source
        let caption = HookActivityPresentation.caption(for: item.hookActivity)
        let failure = HookActivityPresentation.isFailure(item.hookActivity)
        let stale = HookActivityPresentation.isStale(item.hookActivity)
        return VStack(alignment: .leading, spacing: DS.Space.xs) {
            row(
                "Hook",
                state: item.hook.state,
                text: hookText(item),
                detail: item.hook.detail,
                help: item.hook.detail
            ) {
                if item.hook.isConfigured {
                    Button("重新写入") { model.installHook(source) }
                        .buttonStyle(.pressable)
                        .help("按当前 sift 路径重写 hook 命令")
                    Button("移除") { removal = .hook(source) }
                        .buttonStyle(.pressable)
                } else {
                    Button { model.installHook(source) } label: {
                        Label("写入", systemImage: "plus")
                    }
                    .buttonStyle(.pressableProminent)
                }
            }
            if item.hook.isConfigured {
                Text(caption)
                    .font(DS.Typo.caption)
                    .foregroundStyle(failure || stale ? DS.StatusColor.warn : .secondary)
                    .padding(.leading, 52)
                    .help(caption)
                    .accessibilityLabel(caption)
            }
        }
    }

    private func skillRow(_ item: AgentIntegration) -> some View {
        let source = item.source
        return row(
            "Skill",
            state: item.skills.state,
            text: item.skills.text,
            detail: source.skillsRoot.path,
            help: item.skills.note
        ) {
            if item.skills.state == .installed {
                Button("重新安装") { model.installSkills(source) }
                    .buttonStyle(.pressable)
                    .help("把内置 skill 重新写一遍，可修复被改坏的版本")
                Button("移除") { removal = .skills(source) }
                    .buttonStyle(.pressable)
            } else {
                Button { model.installSkills(source) } label: {
                    Label(item.skills.hasAny ? "更新" : "安装",
                          systemImage: item.skills.hasAny ? "arrow.triangle.2.circlepath" : "plus")
                }
                .buttonStyle(.pressableProminent)
                if item.skills.hasAny {
                    Button("移除") { removal = .skills(source) }
                        .buttonStyle(.pressable)
                }
            }
        }
    }

    private func mcpRow(_ item: AgentIntegration) -> some View {
        let source = item.source
        return row(
            "MCP",
            state: item.mcp.state,
            text: mcpText(item),
            detail: item.mcp.detail,
            help: item.mcp.detail
        ) {
            if item.mcp.pathWarning != nil {
                Button("同步") { model.requestMCPSync() }
                    .buttonStyle(.pressableProminent)
                    .help("按确认框只同步受影响的 Agent，写前备份")
            }
            if item.mcp.pathWarning != nil || item.mcp.state == .installed {
                Button("重新注册") { model.installMCP(source) }
                    .buttonStyle(.pressable)
                    .help("库路径换过之后重跑一次，让 agent 读到新的知识库")
                Button("移除") { removal = .mcp(source) }
                    .buttonStyle(.pressable)
            } else {
                Button { model.installMCP(source) } label: {
                    Label("注册", systemImage: "plus")
                }
                .buttonStyle(.pressableProminent)
            }
        }
    }

    private func row<Actions: View>(
        _ title: String,
        state: IntegrationState,
        text: String,
        detail: String,
        help: String,
        @ViewBuilder actions: () -> Actions
    ) -> some View {
        HStack(spacing: DS.Space.md) {
            Text(title)
                .font(DS.Typo.rowTitle)
                .foregroundStyle(.secondary)
                .frame(width: 44, alignment: .leading)
            StatusDot(color: color(state))
            VStack(alignment: .leading, spacing: 2) {
                Text(text).font(DS.Typo.body)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(help.isEmpty ? detail : help)
            }
            Spacer(minLength: DS.Space.sm)
            HStack(spacing: DS.Space.sm) {
                actions()
            }
            .disabled(busy)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func pathMenu(_ source: AgentSource) -> some View {
        Menu {
            Button("打开 Hook 配置") { model.openPath(source.hookConfigPath) }
            Button("打开 Skill 目录") { model.openPath(source.skillsRoot) }
            Button("打开 MCP 配置") { model.openPath(source.mcpConfigPath) }
            Divider()
            Button("复制 Hook 路径") { model.copyToPasteboard(source.hookConfigPath.path) }
        } label: {
            Label("配置位置", systemImage: "ellipsis.circle")
                .labelStyle(.iconOnly)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .help("查看或打开这个 agent 的配置文件")
    }

    // MARK: - 内置 Skill

    private var skills: some View {
        DisclosureGroup(isExpanded: $showSkills) {
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                if model.builtinSkills.isEmpty {
                    Text("读不到内置 Skill：确认 sift CLI 可用后点「刷新状态」。")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(model.builtinSkills) { spec in
                        HStack(alignment: .top, spacing: DS.Space.sm) {
                            Text(spec.name)
                                .font(DS.Typo.mono)
                                .frame(width: 150, alignment: .leading)
                            Text("v\(spec.version)")
                                .font(DS.Typo.caption)
                                .monospacedDigit()
                                .foregroundStyle(.secondary)
                                .frame(width: 52, alignment: .leading)
                            Text(spec.summary)
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 0)
                        }
                    }
                    Text("安装时会把上面这些 skill 一起写进所选 agent 的 skills 目录；移除时也只删这些内置 skill。")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.top, DS.Space.md)
        } label: {
            HStack {
                Label("内置 Skill（\(model.builtinSkills.count)）", systemImage: "books.vertical")
                    .font(DS.Typo.sectionTitle)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { showSkills.toggle() }
        }
        .cardSurface()
    }

    // MARK: - 日志与命令

    private var console: some View {
        LogConsole(minHeight: 180, title: String(localized: "配置日志", bundle: AppLanguage.currentBundle), showsProgress: false)
            .frame(height: 200)
    }

    private var notes: some View {
        DisclosureGroup(isExpanded: $showCommands) {
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                command("sift setup-hooks --claude", "写入 Claude Code 的 Stop hook")
                command("sift setup-skills --claude", "安装 5 个内置 skill")
                command("sift mcp install --agent claude", "注册 chatsift-wiki MCP")
                command("sift setup-hooks --remove", "移除全部 agent 的 hook")
                command("sift hook-status --clear", "清空本地 hook 运行记录")
                command("sift hook-status --audit", "关联最近有会话但无笔记的日期 / 来源（只读）")
                Text("写配置前 sift 会把原文件备份到同目录 .codex-backups/，只保留最近 20 份。Codex 的 hook 需要重启 codex 后在 /hooks 里手动信任，否则不会执行。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.top, DS.Space.md)
        } label: {
            HStack {
                Label("实际执行的命令", systemImage: "chevron.left.forwardslash.chevron.right")
                    .font(DS.Typo.sectionTitle)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { showCommands.toggle() }
        }
        .cardSurface()
    }

    private func command(_ text: String, _ note: LocalizedStringKey) -> some View {
        HStack(spacing: DS.Space.sm) {
            Text(verbatim: "$ " + text)
                .font(DS.Typo.mono)
                .textSelection(.enabled)
            Spacer(minLength: DS.Space.sm)
            Text(note)
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
        }
    }

    // MARK: - 占位与工具

    private var placeholder: some View {
        HStack(spacing: DS.Space.md) {
            if model.integrationsRefreshing {
                ProgressView().controlSize(.small)
                Text("正在读取各 agent 的配置…")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            } else {
                EmptyState(title: String(localized: "还没有读到配置", bundle: AppLanguage.currentBundle), detail: String(localized: "确认 sift CLI 可用后重新读取。", bundle: AppLanguage.currentBundle))
                Button("重新读取") { model.refreshIntegrations() }
                    .buttonStyle(.pressable)
            }
            Spacer(minLength: 0)
        }
        .cardSurface()
    }

    private func hookText(_ item: AgentIntegration) -> String {
        if item.hook.state == .needsTrust,
           item.hook.detail.contains("无法确认") || item.hook.detail.localizedCaseInsensitiveContains("unable to verify") {
            return String(localized: "已写入，信任待确认", bundle: AppLanguage.currentBundle)
        }
        return switch item.hook.state {
        case .installed: String(localized: "已配置", bundle: AppLanguage.currentBundle)
        case .needsTrust: String(localized: "已写入，尚未信任", bundle: AppLanguage.currentBundle)
        case .outdated: String(localized: "待更新", bundle: AppLanguage.currentBundle)
        case .missing: String(localized: "未配置", bundle: AppLanguage.currentBundle)
        case .broken: String(localized: "配置无法读取", bundle: AppLanguage.currentBundle)
        }
    }

    private func mcpText(_ item: AgentIntegration) -> String {
        if let warning = item.mcp.pathWarning, item.mcp.state != .broken {
            return warning
        }
        return switch item.mcp.state {
        case .installed: String(localized: "已注册", bundle: AppLanguage.currentBundle)
        case .outdated: String(localized: "MCP 仍指向旧库", bundle: AppLanguage.currentBundle)
        case .needsTrust: String(localized: "已注册", bundle: AppLanguage.currentBundle)
        case .missing: String(localized: "未注册", bundle: AppLanguage.currentBundle)
        case .broken: item.mcp.pathWarning ?? String(localized: "配置无法读取", bundle: AppLanguage.currentBundle)
        }
    }

    private func color(_ state: IntegrationState) -> Color {
        switch state {
        case .installed: DS.StatusColor.ok
        case .outdated, .needsTrust: DS.StatusColor.warn
        case .missing: DS.StatusColor.idle
        case .broken: DS.StatusColor.fail
        }
    }

    private func tint(_ source: AgentSource) -> Color {
        switch source {
        case .claude: .orange
        case .codex: .blue
        case .opencode: .teal
        case .gemini: .purple
        case .antigravity: .green
        }
    }

    private func perform(_ target: RemovalTarget) {
        switch target {
        case let .hook(source): model.removeHook(source)
        case let .skills(source): model.removeSkills(source)
        case let .mcp(source): model.removeMCP(source)
        case .all: model.removeAllIntegrations()
        }
    }
}

/// 移除前先确认：这一下会让对应 agent 不再自动捕获总结，或读不到 wiki。
private enum RemovalTarget: Identifiable {
    case hook(AgentSource)
    case skills(AgentSource)
    case mcp(AgentSource)
    case all

    var id: String {
        switch self {
        case let .hook(source): "hook-\(source.rawValue)"
        case let .skills(source): "skills-\(source.rawValue)"
        case let .mcp(source): "mcp-\(source.rawValue)"
        case .all: "all"
        }
    }

    var title: String {
        switch self {
        case let .hook(source): String(localized: "移除 \(source.title) 的 sift Hook？", bundle: AppLanguage.currentBundle)
        case let .skills(source): String(localized: "移除 \(source.title) 的内置 Skill？", bundle: AppLanguage.currentBundle)
        case let .mcp(source): String(localized: "移除 \(source.title) 的 chatsift-wiki MCP？", bundle: AppLanguage.currentBundle)
        case .all: String(localized: "移除全部 agent 的 sift 配置？", bundle: AppLanguage.currentBundle)
        }
    }

    var message: String {
        switch self {
        case let .hook(source):
            String(localized: "会从 \(source.hookConfigPath.path) 里删掉 sift 的 hook，其他 hook 保留；写前会备份原文件。", bundle: AppLanguage.currentBundle)
        case let .skills(source):
            String(localized: "会删掉 \(source.skillsRoot.path) 下的内置 sift skill，其他 skill 不受影响。", bundle: AppLanguage.currentBundle)
        case let .mcp(source):
            String(localized: "会从 \(source.mcpConfigPath.path) 里删掉 chatsift-wiki 这一项，其他 MCP 服务保留；写前会备份原文件。", bundle: AppLanguage.currentBundle)
        case .all:
            String(localized: "会删掉 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity 里 sift 的 hook、内置 skill 和 MCP 注册项；其他 hook、skill 和 MCP 服务不受影响，写前仍会备份。", bundle: AppLanguage.currentBundle)
        }
    }
}
