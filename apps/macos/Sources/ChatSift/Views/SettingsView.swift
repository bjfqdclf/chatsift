import AppKit
import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var revealKey = false
    @State private var confirmClear = false
    @State private var showModels = false
    /// 点「获取模型」后等列表回来再开弹窗；只有这一条路径会自动弹。
    @State private var fetchThenShowPicker = false
    @State private var filter = ""
    @State private var advanced = false
    @FocusState private var editingPath: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                if model.binaryURL == nil {
                    HStack {
                        Label("未找到 sift，请先安装 CLI，或手动选择可执行文件。", systemImage: "exclamationmark.triangle")
                        Spacer()
                        Button("选择 sift…", action: pickBinary).buttonStyle(.pressable)
                        Button { model.section = .cli } label: {
                            Label("去安装", systemImage: "arrow.down.circle")
                        }
                        .buttonStyle(.pressableProminent)
                        .help("在 CLI 页一键安装 sift")
                    }
                    .cardSurface()
                }
                connection
                preferences
                DisclosureGroup(isExpanded: $advanced) {
                    advancedSettings.padding(.top, DS.Space.lg)
                } label: {
                    HStack(spacing: DS.Space.sm) {
                        Label("高级设置", systemImage: "slider.horizontal.3").font(DS.Typo.sectionTitle)
                        Spacer()
                        if !advanced {
                            Text("路径、图谱端口和环境变量").font(DS.Typo.caption).foregroundStyle(.secondary)
                        }
                    }
                    .contentShape(Rectangle())
                    .onTapGesture { advanced.toggle() }
                }
                .cardSurface()
                about
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .onAppear {
            // 设置页打开时若检查缺失或知识库环境已变化，补一次只读检查。
            model.refreshMCPPathStatusIfNeeded()
            model.refreshNotificationAuthorization()
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            model.refreshNotificationAuthorization()
        }
        .onChange(of: editingPath) { _, focused in if focused == nil { model.reload() } }
        .onDisappear {
            revealKey = false
            if editingPath != nil { model.reload() }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification)) { _ in
            revealKey = false
        }
        .onChange(of: model.showsGuide) { _, shown in
            // 指引盖住整页时把弹层都收掉：不然它们会浮在指引上面，看着像自己弹出来的。
            guard shown else { return }
            showModels = false
            fetchThenShowPicker = false
            revealKey = false
            editingPath = nil
        }
    }

    private var changed: Bool {
        ModelConfig(baseURL: model.modelBaseURL, apiKey: model.modelAPIKey, model: model.modelName) != model.savedModel
    }

    private var unavailable: Bool { model.isRunning || model.binaryURL == nil }

    private var connection: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                CardHeader(String(localized: "接入模型", bundle: AppLanguage.currentBundle), symbol: "cpu")
                StatusDot(color: changed ? DS.StatusColor.warn : model.savedModel.isComplete ? DS.StatusColor.ok : DS.StatusColor.idle)
                Text(changed ? "未保存" : model.savedModel.isComplete ? "已保存" : "未配置")
                    .font(DS.Typo.caption).foregroundStyle(.secondary).fixedSize()
                Menu {
                    Button(changed ? "放弃修改并重新读取" : "重新读取配置") {
                        revealKey = false
                        model.reloadModelConfig()
                    }.disabled(model.isRunning)
                    Button("打开 .env") { model.openConfigFile() }
                    Divider()
                    Button("清除模型配置…", role: .destructive) { confirmClear = true }
                        .disabled(unavailable || model.savedModel == ModelConfig())
                } label: {
                    Label("更多模型操作", systemImage: "ellipsis.circle").labelStyle(.iconOnly)
                }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .help("重新读取、打开 .env 或清除配置")
            }
            VStack(spacing: DS.Space.md) {
                row("接口地址") {
                    TextField("OpenAI 兼容地址，例如 https://example.com/v1", text: $model.modelBaseURL)
                        .accessibilityLabel("接口地址")
                }
                row("API Key") {
                    Group {
                        if revealKey {
                            TextField("输入 API Key", text: $model.modelAPIKey)
                        } else {
                            SecureField("输入 API Key", text: $model.modelAPIKey)
                        }
                    }.accessibilityLabel("API Key")
                    Button { revealKey.toggle() } label: {
                        Label(revealKey ? "隐藏密钥" : "显示密钥", systemImage: revealKey ? "eye.slash" : "eye")
                            .labelStyle(.iconOnly).frame(width: 20)
                    }
                    .buttonStyle(.borderless)
                    .help(revealKey ? "隐藏密钥" : "显示密钥")
                }
                row("模型") {
                    TextField("输入模型名，或从列表中选择", text: $model.modelName)
                        .accessibilityLabel("模型名称")
                    Button {
                        if model.modelList.isEmpty {
                            fetchThenShowPicker = true
                            model.listModels()
                        } else {
                            showModels = true
                        }
                    } label: {
                        Label(model.modelList.isEmpty ? "获取模型" : "选择模型", systemImage: "list.bullet")
                            .fixedSize()
                    }
                    .buttonStyle(.pressable)
                    .disabled(unavailable || model.modelBaseURL.trimmingCharacters(in: .whitespaces).isEmpty ||
                              model.modelAPIKey.trimmingCharacters(in: .whitespaces).isEmpty)
                    .popover(isPresented: $showModels) { modelPicker }
                    .onChange(of: model.modelList) { _, names in
                        // 只认「在本页点的获取模型」这一次：指引里拉到的列表也会改 modelList，
                        // 不能跟着替背后这个页面把弹窗弹出来。
                        guard fetchThenShowPicker else { return }
                        fetchThenShowPicker = false
                        guard !names.isEmpty, !model.showsGuide else { return }
                        showModels = true
                    }
                    .onChange(of: model.runningTask) { _, task in
                        // 拉取失败时列表不会变，标记别一直挂着。
                        if task == nil { fetchThenShowPicker = false }
                    }
                }
            }
            .controlSize(.large)
            .disabled(model.isRunningModelTask)
            Divider()
            HStack(spacing: DS.Space.sm) {
                if model.isRunningModelTask, let task = model.runningTask {
                    ProgressView().controlSize(.small)
                    Text(task)
                } else if let status = model.modelStatus {
                    StatusDot(color: status.level == .fail ? DS.StatusColor.fail : status.level == .warn ? DS.StatusColor.warn : DS.StatusColor.ok)
                    Text(status.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(model.modelConfigFilled ? "测试会向当前接口发送一次请求。" : "填写地址与密钥后，可获取模型列表。")
                }
                Spacer()
                if changed {
                    Button("撤销修改") { revealKey = false; model.reloadModelConfig() }
                        .buttonStyle(.pressable).disabled(model.isRunning)
                }
                Button("测试连接") { model.testModelConfig() }
                    .buttonStyle(.pressable)
                    .disabled(unavailable || !model.modelConfigFilled)
                if changed || !model.savedModel.isComplete {
                    Button("保存并测试") {
                        revealKey = false
                        model.saveModelConfig()
                    }
                    .buttonStyle(.pressableProminent)
                    .disabled(unavailable || !model.modelConfigFilled)
                    .help("先测试连接，通过后再写入 .env")
                }
            }
            .font(DS.Typo.caption).foregroundStyle(.secondary)
        }
        .cardSurface()
        .alert("清除已保存的模型配置？", isPresented: $confirmClear) {
            Button("取消", role: .cancel) {}
            Button("清除", role: .destructive) { revealKey = false; model.clearModelConfig() }
        } message: {
            Text("将从 .env 移除接口地址、API Key 和模型名，并丢弃当前修改。")
        }
    }

    private var modelPicker: some View {
        let names = model.modelList.filter { filter.isEmpty || $0.localizedCaseInsensitiveContains(filter) }
        return VStack(spacing: DS.Space.sm) {
            HStack {
                TextField("搜索模型", text: $filter)
                Button {
                    showModels = false
                    model.listModels()
                } label: { Label("刷新模型列表", systemImage: "arrow.clockwise").labelStyle(.iconOnly) }
                .disabled(unavailable)
            }
            if names.isEmpty {
                Text("没有匹配的模型").foregroundStyle(.secondary).padding()
            } else {
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(names, id: \.self) { name in
                            Button {
                                model.modelName = name
                                showModels = false
                            } label: {
                                HStack {
                                    Text(name).lineLimit(1).truncationMode(.middle)
                                    Spacer()
                                    if model.modelName == name { Image(systemName: "checkmark").foregroundStyle(.tint) }
                                }
                                .hoverRow().contentShape(Rectangle())
                            }
                            .buttonStyle(.plain).help(name)
                        }
                    }
                }.frame(height: min(280, CGFloat(names.count) * 36))
            }
        }
        .frame(width: 320).padding()
        .onDisappear { filter = "" }
    }

    private var preferences: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader(String(localized: "常用设置", bundle: AppLanguage.currentBundle), symbol: "gearshape")
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                HStack {
                    Text("默认来源").font(DS.Typo.rowTitle)
                    Spacer()
                    Text("已选 \(model.defaultSources.count) 项 · 至少保留一项")
                        .font(DS.Typo.caption).foregroundStyle(.secondary)
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 145), spacing: DS.Space.sm)], spacing: DS.Space.sm) {
                    ForEach(AgentSource.allCases) { source in
                        SourceChip(source: source, selected: model.defaultSources.contains(source)) {
                            model.toggleDefaultSource(source)
                        }
                        .disabled(model.defaultSources == [source])
                        .help(model.defaultSources == [source] ? String(localized: "先选其他来源，再取消这一项", bundle: AppLanguage.currentBundle) : source.title)
                    }
                }
                Text("总结页默认勾选这些来源，菜单栏「总结今天」会依次运行。")
                    .font(DS.Typo.caption).foregroundStyle(.secondary)
            }
            Divider()
            row("知识库") {
                if let root = model.knowledgeRoot {
                    Image(systemName: "folder.fill").foregroundStyle(.tint)
                    path(root.path)
                    Button("打开") { model.openKnowledgeRoot() }.buttonStyle(.pressable)
                } else {
                    Text("尚未配置").foregroundStyle(.secondary)
                    Spacer()
                }
                Button("选择目录…", action: model.chooseHomeDirectory).buttonStyle(.pressable)
                    .help("选择包含 chatsift-knowledge 的目录，仅在本 App 中生效；换库后需确认同步各 Agent 的 MCP 路径")
            }
            MCPSyncBanner()
            Divider()
            row("Dock 图标") {
                Text(model.hidesDockIcon ? "已隐藏，只在菜单栏常驻" : "显示在 Dock 与 ⌘Tab")
                    .font(DS.Typo.caption).foregroundStyle(.secondary)
                Spacer()
                // 开关本身不带文字，靠左边的说明和 tooltip 说清楚；对齐到行尾，和「知识库」的按钮同列。
                Toggle("", isOn: showDockIcon)
                    .toggleStyle(.switch)
                    .labelsHidden()
                    .accessibilityLabel("显示 Dock 图标")
                    .help("关掉后只在菜单栏常驻，Dock 与 ⌘Tab 里都不再出现；退出请用菜单栏的「退出 ChatSift」")
            }
            Divider()
            row("界面语言") {
                Spacer()
                Picker("界面语言", selection: languageBinding) {
                    ForEach(AppLanguage.allCases) { option in
                        Text(option.displayName).tag(option)
                    }
                }
                .pickerStyle(.menu)
                .labelsHidden()
                .fixedSize()
                .accessibilityLabel("界面语言")
            }
            Divider()
            row("任务通知") {
                VStack(alignment: .leading, spacing: DS.Space.xxs) {
                    Text("定时任务与长任务完成 / 失败时发送系统通知；权限由系统控制。")
                        .font(DS.Typo.caption).foregroundStyle(.secondary)
                    if model.notificationsEnabled && model.notificationAuthorizationStatus == .denied {
                        Text("系统通知未授权，可在系统设置中开启；任务仍会正常执行。")
                            .font(DS.Typo.caption).foregroundStyle(.tertiary)
                    }
                }
                Spacer()
                Toggle("", isOn: notificationsBinding)
                    .toggleStyle(.switch)
                    .labelsHidden()
                    .accessibilityLabel("任务通知")
                    .help("关闭后长任务与定时任务都不再发送系统通知")
            }
        }
        .cardSurface()
    }

    private var languageBinding: Binding<AppLanguage> {
        Binding(
            get: { model.appLanguage },
            set: { model.setAppLanguage($0) }
        )
    }

    private var notificationsBinding: Binding<Bool> {
        Binding(
            get: { model.notificationsEnabled },
            set: { model.setNotificationsEnabled($0) }
        )
    }

    private var advancedSettings: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            row("sift 路径") {
                TextField("自动探测", text: $model.binaryPathSetting)
                    .focused($editingPath, equals: "binary")
                    .onSubmit { model.reload() }
                Button("选择…", action: pickBinary).buttonStyle(.pressable)
                if !model.binaryPathSetting.isEmpty {
                    Button("恢复自动") { model.binaryPathSetting = ""; model.reload() }.buttonStyle(.pressable)
                }
            }
            row("当前") {
                StatusDot(color: model.binaryURL == nil ? DS.StatusColor.fail : DS.StatusColor.ok)
                path(model.binaryURL?.path ?? String(localized: "未找到 sift", bundle: AppLanguage.currentBundle))
                Button("重新探测") { model.reload() }.buttonStyle(.pressable)
                Button("安装 / 更新…") { model.section = .cli }.buttonStyle(.pressable)
                    .help("打开 CLI 页")
            }
            if model.binaryURL == nil {
                Text(verbatim: "uv tool install git+https://github.com/bjfqdclf/chatsift")
                    .font(DS.Typo.mono).textSelection(.enabled)
            }
            row("SIFT_HOME") {
                TextField("沿用 .env 配置，仅覆盖本 App 的路径", text: $model.homeOverride)
                    .focused($editingPath, equals: "home")
                    .onSubmit { model.reload() }
                if !model.homeOverride.isEmpty {
                    Button("恢复默认") { model.homeOverride = ""; model.reload() }.buttonStyle(.pressable)
                }
            }
            row("图谱端口") {
                TextField("8766", value: $model.webPort, format: .number.grouping(.never))
                    .frame(width: 90).monospacedDigit()
                Stepper("图谱端口", value: $model.webPort, in: 1024...65535).labelsHidden()
                Text("下次启动图谱时生效").font(DS.Typo.caption).foregroundStyle(.secondary)
            }
            Divider()
            DisclosureGroup("生效环境") {
                let env = model.envForDisplay
                ForEach(["SIFT_HOME", "SIFT_VAULT", "SIFT_WEB_PORT", "CHATSIFT_BIN", "SIFT_API_BASE_URL", "SIFT_API_MODEL"], id: \.self) { key in
                    HStack {
                        Text(key).frame(width: 160, alignment: .leading)
                        path(env[key] ?? "—")
                    }
                    .font(DS.Typo.mono).padding(.top, DS.Space.sm)
                }
            }
        }
    }

    private var about: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader(String(localized: "关于", bundle: AppLanguage.currentBundle), symbol: "info.circle")
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                row("客户端") {
                    Text(BuildInfo.display)
                        .font(DS.Typo.mono).textSelection(.enabled)
                    Spacer()
                    Text("ChatSift").font(DS.Typo.caption).foregroundStyle(.secondary)
                }
                row("sift CLI") {
                    if let cli = model.cliVersion {
                        Text(cli).font(DS.Typo.mono).textSelection(.enabled)
                    } else {
                        Text(model.binaryURL == nil ? "未找到 sift" : "读取中…")
                            .font(DS.Typo.mono).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if model.binaryURL == nil {
                        Button("选择 sift…", action: pickBinary).buttonStyle(.pressable)
                    }
                }
                row("更新") {
                    updateSummary
                    Spacer(minLength: DS.Space.sm)
                    if model.appUpdateCheck.availableVersion != nil {
                        Button("一键更新客户端") { model.updateApp() }
                            .buttonStyle(.pressableProminent)
                            .disabled(model.appUpdatePhase.isBusy || model.isRunning || model.isCLIRunning)
                            .help("下载安装包、替换自身并自动重启")
                    }
                    Button(model.appUpdateCheck == .checking ? "检查中…" : "检查更新") {
                        model.checkForUpdates(manual: true)
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.appUpdateCheck == .checking)
                    .help("向 GitHub 查最新 Release，同时检查客户端与 CLI")
                    if model.updateCheckFailed {
                        Button("下载页") { model.openDownloadPage() }
                            .buttonStyle(.pressable)
                            .help("接口被限流时，直接从官网下载最新版")
                    }
                }
                row("新手指引") {
                    Text("CLI、Agent、知识库和第一次总结的分步说明")
                        .font(DS.Typo.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("重新打开") { model.presentGuide() }
                        .buttonStyle(.pressable)
                        .help("再看一遍新手指引（⌘?）")
                }
            }
        }
        .cardSurface()
    }

    /// 开关的正向语义：「显示 Dock 图标」。偏好里存的是反面（隐藏），这里翻一次。
    private var showDockIcon: Binding<Bool> {
        Binding(
            get: { !model.hidesDockIcon },
            set: { model.setHidesDockIcon(!$0) }
        )
    }

    /// 「更新」一行：客户端与 CLI 各自一句状态，检查失败的原因放在 tooltip 里。
    private var updateSummary: some View {
        VStack(alignment: .leading, spacing: DS.Space.xxs) {
            updateLine(name: String(localized: "客户端", bundle: AppLanguage.currentBundle), state: model.appUpdateCheck)
            updateLine(name: "sift CLI", state: model.updateCheck)
        }
        .help(updateHelp)
    }

    private func updateLine(name: String, state: VersionCheck) -> some View {
        HStack(spacing: DS.Space.xs) {
            StatusDot(color: updateColor(state))
            Text(updateText(name: name, state: state))
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func updateColor(_ state: VersionCheck) -> Color {
        switch state {
        case .idle, .checking: DS.StatusColor.idle
        case .upToDate: DS.StatusColor.ok
        case .outdated: DS.StatusColor.warn
        case .failed: DS.StatusColor.fail
        }
    }

    private func updateText(name: String, state: VersionCheck) -> String {
        switch state {
        case .idle: String(localized: "\(name)：还没检查", bundle: AppLanguage.currentBundle)
        case .checking: String(localized: "\(name)：检查中…", bundle: AppLanguage.currentBundle)
        case let .upToDate(version): String(localized: "\(name)：已是最新（\(version)）", bundle: AppLanguage.currentBundle)
        case let .outdated(version): String(localized: "\(name)：可更新到 \(version)", bundle: AppLanguage.currentBundle)
        case .failed: String(localized: "\(name)：检查失败", bundle: AppLanguage.currentBundle)
        }
    }

    /// 只有失败时给原因；平时点「检查更新」自己会说话，不堆说明。
    private var updateHelp: String {
        if case let .failed(reason) = model.appUpdateCheck { return String(localized: "上次检查失败：\(reason)", bundle: AppLanguage.currentBundle) }
        if case let .failed(reason) = model.updateCheck { return String(localized: "上次检查失败：\(reason)", bundle: AppLanguage.currentBundle) }
        if let at = model.lastUpdateCheckAt {
            return String(localized: "上次检查：\(at.formatted(date: .abbreviated, time: .shortened))", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "自动每 6 小时检查一次；有新版会弹窗提示", bundle: AppLanguage.currentBundle)
    }

    private func row<Content: View>(_ title: LocalizedStringKey, @ViewBuilder content: () -> Content) -> some View {
        HStack(spacing: DS.Space.md) {
            Text(title).font(DS.Typo.rowTitle).frame(width: 82, alignment: .leading)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func path(_ value: String) -> some View {
        Text(value).font(DS.Typo.mono).foregroundStyle(.secondary)
            .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading).help(value)
    }

    private func pickBinary() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = false
        panel.prompt = String(localized: "选择 sift", bundle: AppLanguage.currentBundle)
        panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".local/bin")
        if panel.runModal() == .OK, let url = panel.url {
            model.binaryPathSetting = url.path
            model.reload()
        }
    }
}
