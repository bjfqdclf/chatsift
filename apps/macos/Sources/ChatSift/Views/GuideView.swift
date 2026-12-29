import SwiftUI

/// 窗口内的指引浮层：半透明遮罩 + 居中卡片。
///
/// 用浮层而不是 `.sheet`：sheet 的高度只在第一次布局时量一次，换到内容更高的
/// 步骤（模型表单）不会重新撑开，内容就会压到底栏按钮上。
struct GuideOverlay: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ZStack {
            Color.black.opacity(0.28)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                // 吞掉点击：遮罩要挡住背后整页，不能把点击漏给下面的按钮。
                .onTapGesture {}
            GuideView()
                .environmentObject(model)
                .fixedSize(horizontal: false, vertical: true)
                .clipShape(RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous))
                .shadow(color: .black.opacity(0.28), radius: 30, y: 12)
        }
        .onExitCommand { model.dismissGuide() }
        .background {
            // 焦点在表单里时 Esc 也要能关掉：走 cancelAction，不依赖 onExitCommand 的响应链。
            Button("", action: { model.dismissGuide() })
                .keyboardShortcut(.cancelAction)
                .opacity(0)
                .frame(width: 0, height: 0)
                .accessibilityHidden(true)
        }
    }
}

/// 首次启动时的分步指引：CLI → 大模型 → Agent → 知识库 → 第一次总结。
///
/// 指引只做导航和解释，不替用户做决定：每一步都能跳到对应页面自己处理，
/// 跳过去时不算「看过了」，下次启动还会提醒。
struct GuideView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// 串联安装会连续切换 isRunning，延迟一下只扫最后一次。
    @State private var refreshTask: Task<Void, Never>?
    @State private var revealKey = false

    private var step: GuideStep { model.guideStep }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            header
            stepBar
            contentArea
            if let activity { activityStrip(activity) }
            footer
        }
        .padding(DS.Space.xl)
        .frame(width: 660)
        .background(Color(nsColor: .windowBackgroundColor))
        .animation(DS.Motion.state(reduceMotion), value: step)
        .onAppear {
            model.refreshMCPPathStatusIfNeeded()
            model.refreshIntegrations()
        }
        .onChange(of: model.isRunning) { _, running in
            // 指引里装的 Hook / Skill / MCP 跑完就重扫一遍，状态点立刻变绿。
            // 串联安装会连续切换 isRunning，延迟半秒只扫最后一次。
            refreshTask?.cancel()
            guard !running else { return }
            refreshTask = Task {
                try? await Task.sleep(for: .milliseconds(500))
                guard !Task.isCancelled else { return }
                model.refreshIntegrations()
            }
        }
        .onChange(of: model.isCLIRunning) { _, running in
            if !running { model.reload() }
        }
        .onChange(of: step) { _, _ in
            // 离开模型步骤就把 Key 重新盖起来，别让它挂在下一次打开的表单里。
            revealKey = false
        }
        .onDisappear { refreshTask?.cancel() }
    }

    /// 安装动作在指引里跑，进度也留在指引里：标题 + 最后一行输出。
    private var activity: (title: String, line: String)? {
        if let action = model.cliAction {
            return (String(localized: "正在\(action.title)…", bundle: AppLanguage.currentBundle), model.cliLogs.last?.text ?? "")
        }
        if let task = model.runningTask {
            return (task, model.logs.last?.text ?? "")
        }
        return nil
    }

    private func activityStrip(_ activity: (title: String, line: String)) -> some View {
        HStack(spacing: DS.Space.sm) {
            ProgressView().controlSize(.small)
            Text(activity.title)
                .font(DS.Typo.caption)
                .lineLimit(1)
            Spacer(minLength: DS.Space.sm)
            Text(activity.line)
                .font(DS.Typo.mono)
                .foregroundStyle(.tertiary)
                .lineLimit(1)
                .truncationMode(.middle)
                .frame(maxWidth: 330, alignment: .trailing)
                .help(activity.line)
        }
        .padding(.horizontal, DS.Space.sm)
        .padding(.vertical, 6)
        .background(Color.accentColor.opacity(0.09), in: RoundedRectangle(cornerRadius: DS.Radius.control))
    }

    // MARK: - 头部与步骤条

    private var header: some View {
        HStack(spacing: DS.Space.md) {
            BrandBadge(size: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text("新手指引").font(DS.Typo.sectionTitle)
                Text("几步把 ChatSift 跑起来").font(DS.Typo.caption).foregroundStyle(.secondary)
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

    /// 内容区高度随步骤变化：指引是窗口内的浮层，不像 sheet 那样只在第一次布局时定尺寸，
    /// 所以模型那步的表单变高也不会压到底栏上。
    private var contentArea: some View {
        content
            .id(step)
            .transition(.opacity)
    }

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
            String(localized: "左侧栏切换页面，⌘1–⌘7 是快捷键；这份指引随时能在「帮助 → 新手指引」重新打开。", bundle: AppLanguage.currentBundle)
        case .cli:
            String(localized: "装好之后 CLI 页还能检查是不是最新版，也能一键更新或卸载。", bundle: AppLanguage.currentBundle)
        case .model:
            String(localized: "Key 只通过子进程环境变量传给 sift，不写在命令行里；保存后写入 .env（0600），想换模型随时回来改。", bundle: AppLanguage.currentBundle)
        case .agents:
            String(localized: "五个 agent 可以分开装；Codex 的 hook 要重启 codex 后在 /hooks 里信任，否则不会执行。", bundle: AppLanguage.currentBundle)
        case .vault:
            String(localized: "只影响本 App，不改 sift 自己的配置；之后在设置页还能再换。", bundle: AppLanguage.currentBundle)
        case .firstRun:
            String(localized: "第一次跑会慢一些：总结要等 agent 回话，编译要逐篇写 wiki 页。", bundle: AppLanguage.currentBundle)
        }
    }

    private var blurb: String {
        switch step {
        case .welcome:
            String(localized: "ChatSift 把 Claude Code、Codex、OpenCode、Gemini CLI、Antigravity 里的对话整理成 Obsidian 笔记。", bundle: AppLanguage.currentBundle)
        case .cli:
            String(localized: "客户端只是外壳，总结、体检、图谱都交给 sift 子进程跑。装好之后总览里的来源状态才会动起来。", bundle: AppLanguage.currentBundle)
        case .model:
            String(localized: "合并汇总与编译 Wiki 走 OpenAI 兼容接口：填地址、Key 和模型名，保存前会真调一次对话接口。", bundle: AppLanguage.currentBundle)
        case .agents:
            String(localized: "让各个 agent 主动配合：每轮结束自动交回总结，也能用触发词手动召唤。", bundle: AppLanguage.currentBundle)
        case .vault:
            String(localized: "所有笔记写进 Obsidian 的一个目录。换库后需确认同步各 Agent 的 MCP 路径，写前会备份到 .codex-backups/；只影响本 App 的库设置，不改全局配置。", bundle: AppLanguage.currentBundle)
        case .firstRun:
            String(localized: "在总结页选好来源，点「运行全部」，剩下三步会依次执行。", bundle: AppLanguage.currentBundle)
        }
    }

    @ViewBuilder
    private var detail: some View {
        switch step {
        case .welcome: workflow
        case .cli: cliStatus
        case .model: modelForm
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

    private func flowCard(_ title: LocalizedStringKey, symbol: String, note: LocalizedStringKey) -> some View {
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
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            statusBox {
                if let binary = model.binaryURL {
                    let version = model.cliVersion.map { " \($0)" } ?? ""
                    statusRow(.ok, title: String(localized: "已安装 sift\(version)", bundle: AppLanguage.currentBundle), detail: binary.path)
                } else if model.uvURL != nil {
                    statusRow(.warn, title: String(localized: "还没装 sift", bundle: AppLanguage.currentBundle), detail: String(localized: "点右侧按钮直接装，装完这一步会自动变成「已安装」。", bundle: AppLanguage.currentBundle))
                } else {
                    statusRow(.warn, title: String(localized: "还没装 uv", bundle: AppLanguage.currentBundle), detail: String(localized: "sift 用 uv 安装。复制下面的命令到终端跑一遍，回来点「重新检测」。", bundle: AppLanguage.currentBundle))
                }
            } action: {
                if model.binaryURL == nil, model.uvURL != nil {
                    Button { model.installCLI() } label: {
                        Label("一键安装 sift", systemImage: "arrow.down.circle")
                    }
                    .buttonStyle(.pressableProminent)
                    .disabled(model.isCLIRunning)
                } else if model.binaryURL == nil {
                    Button("重新检测") {
                        model.refreshCLI()
                        model.reload()
                    }
                    .buttonStyle(.pressable)
                } else {
                    Button("重新安装") { model.installCLI() }
                        .buttonStyle(.pressable)
                        .disabled(model.isCLIRunning)
                        .help("uv tool install --force，不动现有配置")
                }
            }
            if model.binaryURL == nil, model.uvURL == nil {
                uvHint
            }
        }
    }

    /// 没装 uv 时的两条装法：能复制命令，也能直接打开文档。
    private var uvHint: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                Text(verbatim: "$ " + CLIManager.homebrewCommand)
                    .font(DS.Typo.mono)
                    .textSelection(.enabled)
                Button {
                    model.copyToPasteboard(CLIManager.homebrewCommand)
                } label: {
                    Label("复制", systemImage: "doc.on.doc").labelStyle(.iconOnly)
                }
                .buttonStyle(.pressable)
                .help("复制 brew 命令")
                Spacer(minLength: DS.Space.sm)
                Button("安装文档") { model.openUVDocs() }
                    .buttonStyle(.pressable)
            }
            Text("没有 Homebrew 时用官方脚本：curl -LsSf https://astral.sh/uv/install.sh | sh")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
                .textSelection(.enabled)
        }
        .padding(DS.Space.sm)
        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: DS.Radius.control))
    }

    // MARK: - 大模型

    /// 保存、测试都要跑 `sift model …`，CLI 不在或正在跑别的命令时先别动。
    private var modelUnavailable: Bool { model.isRunning || model.binaryURL == nil }

    private var modelForm: some View {
        VStack(alignment: .leading, spacing: 6) {
            fieldRow("接口地址") {
                TextField("https://api.example.com/v1", text: $model.modelBaseURL)
                    .textFieldStyle(.roundedBorder)
                    .accessibilityLabel("接口地址")
            }
            fieldRow("API Key") {
                Group {
                    if revealKey {
                        TextField("sk-…", text: $model.modelAPIKey)
                    } else {
                        SecureField("sk-…", text: $model.modelAPIKey)
                    }
                }
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("API Key")
                Button {
                    revealKey.toggle()
                } label: {
                    Image(systemName: revealKey ? "eye.slash" : "eye")
                        .frame(width: 18)
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                .help(revealKey ? "隐藏密钥" : "显示密钥")
            }
            fieldRow("模型") {
                TextField("模型名，如 gpt-4o-mini", text: $model.modelName)
                    .textFieldStyle(.roundedBorder)
                    .accessibilityLabel("模型名称")
                if model.modelList.isEmpty {
                    Button("获取列表") { model.listModels() }
                        .buttonStyle(.pressable)
                        .disabled(modelUnavailable
                                  || model.modelBaseURL.trimmingCharacters(in: .whitespaces).isEmpty
                                  || model.modelAPIKey.trimmingCharacters(in: .whitespaces).isEmpty)
                        .help("用当前地址与 Key 拉一次模型列表")
                } else {
                    Menu("选择") {
                        ForEach(model.modelList.prefix(60), id: \.self) { name in
                            Button(name) { model.modelName = name }
                        }
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                    .help("从拉到的 \(model.modelList.count) 个模型里选")
                }
            }
            Divider().opacity(0.5)
            HStack(spacing: DS.Space.sm) {
                modelStateLine
                Spacer(minLength: DS.Space.sm)
                Button("测试连接") { model.testModelConfig() }
                    .buttonStyle(.pressable)
                    .disabled(modelUnavailable || !model.modelConfigFilled)
                Button("保存并测试") {
                    revealKey = false
                    model.saveModelConfig()
                }
                .buttonStyle(.pressableProminent)
                .disabled(modelUnavailable || !model.modelConfigFilled)
                .help("先真调一次对话接口，通过后再写入 .env（0600）")
            }
        }
        .controlSize(.small)
        .padding(DS.Space.sm)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func fieldRow<Content: View>(_ title: LocalizedStringKey, @ViewBuilder content: () -> Content) -> some View {
        HStack(spacing: DS.Space.sm) {
            Text(title)
                .font(DS.Typo.rowTitle)
                .foregroundStyle(.secondary)
                .frame(width: 64, alignment: .leading)
            content()
        }
    }

    @ViewBuilder
    private var modelStateLine: some View {
        if let note = model.modelStatus {
            StatusDot(color: note.level == .ok ? DS.StatusColor.ok
                     : note.level == .fail ? DS.StatusColor.fail : DS.StatusColor.warn)
            Text(note.text)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
        } else if model.savedModel.isComplete {
            StatusDot(color: DS.StatusColor.ok)
            Text("已保存：\(model.savedModel.model) · \(model.savedModel.maskedKey)")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
        } else {
            Text("还没保存；合并汇总与编译 Wiki 会用到它")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var agentStatus: some View {
        let integrations = model.mergedIntegrations
        let total = integrations.count
        let hooks = integrations.filter { $0.hook.state == .installed }.count
        let skills = integrations.filter { $0.skills.state == .installed }.count
        let mcp = integrations.filter { $0.mcp.state == .installed }.count
        let allReady = total > 0 && hooks == total && skills == total && mcp == total
        return statusBox {
            if model.binaryURL == nil {
                statusRow(.idle, title: String(localized: "先装好 sift CLI", bundle: AppLanguage.currentBundle), detail: String(localized: "上一步装完，这里才能读写各 agent 的配置。", bundle: AppLanguage.currentBundle))
            } else if total == 0 {
                statusRow(.idle, title: String(localized: "正在读取各 agent 的配置…", bundle: AppLanguage.currentBundle), detail: String(localized: "读完会显示每一项在几台 agent 上就绪。", bundle: AppLanguage.currentBundle))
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
            Button { model.installAllIntegrations() } label: {
                Label(allReady ? "全部重新安装" : "接入全部 Agent",
                      systemImage: allReady ? "arrow.triangle.2.circlepath" : "puzzlepiece.extension")
            }
            .buttonStyle(.pressableProminent)
            .disabled(model.binaryURL == nil || model.isRunning)
            .help("依次写入 Hook、安装 Skill、注册 MCP；已装过的会覆盖成当前版本")
        }
    }

    private func agentLine(_ title: String, ready: Int, total: Int, note: LocalizedStringKey) -> some View {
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
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            statusBox {
                if let root = model.knowledgeRoot {
                    statusRow(.ok, title: String(localized: "知识库已就绪", bundle: AppLanguage.currentBundle), detail: root.path)
                } else {
                    statusRow(.warn, title: String(localized: "还没有指定知识库", bundle: AppLanguage.currentBundle), detail: String(localized: "选一个父目录，笔记会写到它下面的 chatsift-knowledge。", bundle: AppLanguage.currentBundle))
                }
            } action: {
                Button(model.knowledgeRoot == nil ? "选择目录…" : "更换目录…") {
                    model.chooseHomeDirectory()
                }
                .buttonStyle(.pressableProminent)
                .help("选择包含 chatsift-knowledge 的父目录，只影响本 App")
            }
            MCPSyncBanner()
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

    private func runbookLine(_ index: Int, _ text: LocalizedStringKey) -> some View {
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
