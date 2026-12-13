import SwiftUI

/// 首次启动时的分步指引：CLI → Agent → 知识库 → 第一次总结。
///
/// 指引只做导航和解释，不替用户做决定：每一步都能跳到对应页面自己处理，
/// 跳过去时不算「看过了」，下次启动还会提醒。
struct GuideView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var step: GuideStep { model.guideStep }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            header
            stepBar
            content
                .id(step)
                .transition(.opacity)
            footer
        }
        .padding(DS.Space.xl)
        .frame(width: 660)
        .background(Color(nsColor: .windowBackgroundColor))
        .animation(DS.Motion.state(reduceMotion), value: step)
    }

    // MARK: - 头部与步骤条

    private var header: some View {
        HStack(spacing: DS.Space.md) {
            BrandBadge(size: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text("新手指引").font(DS.Typo.sectionTitle)
                Text("四步把 ChatSift 跑起来").font(DS.Typo.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: DS.Space.sm)
            Text("\(step.rawValue + 1) / \(GuideStep.count)")
                .font(DS.Typo.caption)
                .monospacedDigit()
                .foregroundStyle(.secondary)
            Button {
                model.dismissGuide()
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .semibold))
                    .frame(width: 22, height: 22)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .foregroundStyle(.secondary)
            .help("关闭指引（Esc）")
            .keyboardShortcut(.cancelAction)
        }
    }

    private var stepBar: some View {
        HStack(spacing: DS.Space.xs) {
            ForEach(GuideStep.allCases) { item in
                let current = item == step
                Button {
                    model.jumpToGuideStep(item)
                } label: {
                    HStack(spacing: DS.Space.xs) {
                        Text("\(item.rawValue + 1)")
                            .font(.system(size: 10, weight: .semibold, design: .rounded))
                            .monospacedDigit()
                            .foregroundStyle(current ? Color.accentColor : .secondary)
                        Text(item.shortTitle)
                            .font(.system(size: 11.5, weight: current ? .semibold : .regular))
                            .foregroundStyle(current ? Color.primary : .secondary)
                    }
                    .padding(.horizontal, DS.Space.sm)
                    .padding(.vertical, 5)
                    .background {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .fill(current ? Color.accentColor.opacity(0.14) : Color.primary.opacity(0.04))
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(item.title)
            }
            Spacer(minLength: 0)
        }
    }

    // MARK: - 内容

    @ViewBuilder
    private var content: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.md) {
                Image(systemName: step.symbol)
                    .font(.system(size: 21, weight: .medium))
                    .foregroundStyle(.tint)
                    .frame(width: 44, height: 44)
                    .background(Color.accentColor.opacity(0.12), in: RoundedRectangle(cornerRadius: DS.Radius.well))
                    .accessibilityHidden(true)
                Text(step.title).font(DS.Typo.display(22))
                Spacer(minLength: 0)
            }

            Text(blurb)
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            detail
            Spacer(minLength: DS.Space.sm)
            Text(note)
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, minHeight: 210, alignment: .topLeading)
    }

    /// 每步底部的一行补充说明，顺便把内容区和底栏之间的留白撑开。
    private var note: String {
        switch step {
        case .welcome:
            "左侧栏切换页面，⌘1–⌘7 是快捷键；这份指引随时能在「帮助 → 新手指引」重新打开。"
        case .cli:
            "装好之后 CLI 页还能检查是不是最新版，也能一键更新或卸载。"
        case .agents:
            "四个 agent 可以分开装；Codex 的 hook 要重启 codex 后在 /hooks 里信任，否则不会执行。"
        case .vault:
            "库路径来自 sift 的配置；设置页可以覆盖它，只影响这个客户端。"
        case .firstRun:
            "第一次跑会慢一些：总结要等 agent 回话，编译要逐篇写 wiki 页。"
        }
    }

    private var blurb: String {
        switch step {
        case .welcome:
            "ChatSift 把 Claude Code、Codex、OpenCode、Gemini CLI 里的对话整理成 Obsidian 笔记。"
        case .cli:
            "客户端只是外壳，总结、体检、图谱都交给 sift 子进程跑。装好之后总览里的来源状态才会动起来。"
        case .agents:
            "让各个 agent 主动配合：每轮结束自动交回总结，也能用触发词手动召唤。"
        case .vault:
            "所有笔记写进 Obsidian 的一个目录。换库之后要重新注册 MCP，agent 才能读到新路径。"
        case .firstRun:
            "在总结页选好来源，点「运行全部」，剩下三步会依次执行。"
        }
    }

    @ViewBuilder
    private var detail: some View {
        switch step {
        case .welcome: workflow
        case .cli: cliStatus
        case .agents: agentStatus
        case .vault: vaultStatus
        case .firstRun: runbook
        }
    }

    private var workflow: some View {
        HStack(spacing: DS.Space.sm) {
            flowCard("总结", symbol: "text.bubble", note: "读当天会话，按来源写一篇日记")
            flowCard("合并", symbol: "arrow.triangle.merge", note: "多个来源合成 wiki 与 TODO")
            flowCard("编译", symbol: "square.stack.3d.up", note: "拆成概念、技能、决策页并互链")
        }
    }

    private func flowCard(_ title: String, symbol: String, note: String) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.xs) {
                Image(systemName: symbol)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.tint)
                    .accessibilityHidden(true)
                Text(title).font(DS.Typo.rowTitle)
            }
            Text(note)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    // MARK: - 各步状态

    private var cliStatus: some View {
        statusBox {
            if let binary = model.binaryURL {
                let version = model.cliVersion.map { " \($0)" } ?? ""
                statusRow(.ok, title: "已安装 sift\(version)", detail: binary.path)
            } else if model.uvURL != nil {
                statusRow(.warn, title: "还没装 sift", detail: "本机已有 uv，可以在 CLI 页一键安装。")
            } else {
                statusRow(.warn, title: "还没装 uv", detail: "CLI 页给了 brew 与官方脚本两种装法，先装 uv 再装 sift。")
            }
        } action: {
            Button("去 CLI 页") { model.openSectionFromGuide(.cli) }
                .buttonStyle(.pressable)
                .help("安装或更新 sift")
        }
    }

    private var agentStatus: some View {
        let total = model.integrations.count
        let hooks = model.integrations.filter { $0.hook.state == .installed }.count
        let skills = model.integrations.filter { $0.skills.state == .installed }.count
        let mcp = model.integrations.filter { $0.mcp.state == .installed }.count
        return statusBox {
            if total == 0 {
                statusRow(.idle, title: "正在读取各 agent 的配置…", detail: "装好 CLI 后这一步才有内容。")
            } else {
                VStack(spacing: DS.Space.sm) {
                    agentLine("Hook", ready: hooks, total: total,
                              note: "每轮结束自动把总结交回来")
                    agentLine("Skill", ready: skills, total: total,
                              note: "提供 /sift-daily-summary 等触发词")
                    agentLine("MCP", ready: mcp, total: total,
                              note: "让 agent 只读检索 wiki")
                }
            }
        } action: {
            Button("去集成页") { model.openSectionFromGuide(.integrations) }
                .buttonStyle(.pressable)
                .help("安装、更新或移除 Hook / Skill / MCP")
        }
    }

    private func agentLine(_ title: String, ready: Int, total: Int, note: String) -> some View {
        HStack(spacing: DS.Space.sm) {
            Text(title)
                .font(DS.Typo.rowTitle)
                .frame(width: 44, alignment: .leading)
            StatusDot(color: ready == total ? DS.StatusColor.ok : ready == 0 ? DS.StatusColor.idle : DS.StatusColor.warn)
            Text(note).font(DS.Typo.caption).foregroundStyle(.secondary)
            Spacer(minLength: DS.Space.sm)
            Text("\(ready)/\(total)")
                .font(DS.Typo.mono)
                .monospacedDigit()
                .foregroundStyle(.secondary)
        }
    }

    private var vaultStatus: some View {
        statusBox {
            if let root = model.knowledgeRoot {
                statusRow(.ok, title: "知识库已就绪", detail: root.path)
            } else {
                statusRow(.warn, title: "还没有指定知识库", detail: "默认写到 Obsidian 里的 chatsift 目录，想换位置在设置页改。")
            }
        } action: {
            Button("去设置") { model.openSectionFromGuide(.settings) }
                .buttonStyle(.pressable)
                .help("调整知识库、来源与模型")
        }
    }

    private var runbook: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            runbookLine(1, "在总结页勾选来源；默认来源可以在设置里改。")
            runbookLine(2, "点「运行全部」：总结 → 合并 → 编译依次执行，失败会停在原地。")
            runbookLine(3, "跑完在总览看今日笔记，图谱页浏览编译出来的 wiki。")
        }
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func runbookLine(_ index: Int, _ text: String) -> some View {
        HStack(alignment: .top, spacing: DS.Space.sm) {
            Text("\(index)")
                .font(.system(size: 10, weight: .semibold, design: .rounded))
                .monospacedDigit()
                .foregroundStyle(.secondary)
                .frame(width: 16, height: 16)
                .background(Color.primary.opacity(0.06), in: Circle())
            Text(text)
                .font(DS.Typo.body)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: - 底栏

    private var footer: some View {
        HStack(spacing: DS.Space.sm) {
            Button("跳过") { model.dismissGuide() }
                .buttonStyle(.pressable)
                .help("关闭指引；之后可从「帮助 → 新手指引」重新打开")
            Spacer(minLength: DS.Space.sm)
            if let previous = step.previous {
                Button("上一步") { model.jumpToGuideStep(previous) }
                    .buttonStyle(.pressable)
            }
            if step.isLast {
                Button("去总结页") { model.openSectionFromGuide(.summarize) }
                    .buttonStyle(.pressable)
                Button("开始使用") { model.dismissGuide() }
                    .buttonStyle(.pressableProminent)
                    .keyboardShortcut(.defaultAction)
            } else {
                Button("下一步") { model.advanceGuide() }
                    .buttonStyle(.pressableProminent)
                    .keyboardShortcut(.defaultAction)
            }
        }
    }

    // MARK: - 小工具

    private func statusBox<Rows: View, Actions: View>(
        @ViewBuilder rows: () -> Rows,
        @ViewBuilder action: () -> Actions
    ) -> some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                rows()
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            action()
                .fixedSize()
        }
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func statusRow(_ state: StatusLevel, title: String, detail: String) -> some View {
        HStack(alignment: .top, spacing: DS.Space.sm) {
            StatusDot(color: state.color)
                .padding(.top, 5)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(DS.Typo.rowTitle)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .truncationMode(.middle)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private enum StatusLevel {
        case ok
        case warn
        case idle

        var color: Color {
            switch self {
            case .ok: DS.StatusColor.ok
            case .warn: DS.StatusColor.warn
            case .idle: DS.StatusColor.idle
            }
        }
    }
}
