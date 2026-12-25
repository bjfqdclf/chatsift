import SwiftUI

struct DashboardView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.xl) {
                if model.binaryURL == nil { cliBanner }
                overview
                VStack(spacing: DS.Space.sm) {
                    CardHeader("今日来源", symbol: "square.stack.3d.up", trailing: AnyView(
                        Button { model.openTodayFolder() } label: {
                            Label("今日目录", systemImage: "folder")
                        }
                        .buttonStyle(.pressable)
                        .disabled(model.snapshot.dailyRoot == nil)
                        .help("今天还没有笔记时，打开上级目录")
                    ))
                    VStack(spacing: 0) {
                        ForEach(AgentSource.allCases) { source in
                            SourceRow(source: source)
                            if source != AgentSource.allCases.last {
                                Divider().padding(.leading, 54)
                            }
                        }
                    }
                    .cardSurface(padding: DS.Space.sm)
                }
                if let todo = model.snapshot.todoOverview {
                    todoSection(todo)
                }
                knowledge
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .onAppear { model.reload() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            model.reload()
        }
        .task {
            // 进入页面时 onAppear 已经刷过一次；一直停在总览页就每 60 秒补刷。
            // 窗口在后台时跳过，切回来 didBecomeActive 会刷新。
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(Self.autoRefreshInterval))
                guard !Task.isCancelled else { break }
                if NSApplication.shared.isActive {
                    model.reload()
                }
            }
        }
    }

    /// 停留在总览页时自动刷新内容库的间隔。
    static let autoRefreshInterval = 60

    private var cliBanner: some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            Image(systemName: "terminal.fill")
                .font(.system(size: 19))
                .foregroundStyle(DS.StatusColor.warn)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("还没有安装 sift CLI").font(DS.Typo.rowTitle)
                Text("总结、体检、图谱都靠它。装好后这里的来源状态才会动起来，之后可以在 CLI 页更新或卸载。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: DS.Space.sm)
            if model.isCLIRunning {
                ProgressView().controlSize(.small)
                Text(model.cliAction.map { "正在\($0.title)…" } ?? "")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            } else if model.uvURL != nil {
                Button { model.installCLI() } label: {
                    Label("一键安装", systemImage: "arrow.down.circle")
                }
                .buttonStyle(.pressableProminent)
                .help("运行 uv tool install")
            } else {
                Button { model.section = .cli } label: {
                    Label("先装 uv", systemImage: "shippingbox")
                }
                .buttonStyle(.pressableProminent)
                .help("安装 sift 需要 uv，CLI 页里有安装说明")
            }
            Button("CLI 页") { model.section = .cli }
                .buttonStyle(.pressable)
                .help("查看安装状态与命令")
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: DS.Radius.card))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.card)
                .strokeBorder(DS.StatusColor.warn.opacity(0.28))
        }
    }

    private var overview: some View {
        let progress = model.snapshot.todaySummaryProgress(for: model.orderedDefaults)
        let done = progress.done
        let total = progress.total
        let ratio = total > 0 ? CGFloat(done) / CGFloat(total) : 0
        return HStack(spacing: DS.Space.lg) {
            ZStack {
                Circle().stroke(Color.accentColor.opacity(0.14), lineWidth: 7)
                Circle().trim(from: 0, to: ratio)
                    .stroke(Color.accentColor.gradient, style: StrokeStyle(lineWidth: 7, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Text(total > 0 ? "\(done)/\(total)" : "—").font(DS.Typo.display(19)).monospacedDigit()
            }
            .frame(width: 68, height: 68)
            .animation(DS.Motion.state(reduceMotion), value: done)
            .accessibilityLabel(total > 0 ? "今天已总结 \(done) 个默认来源，共 \(total) 个" : "今天尚未选择默认来源")
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Text(total > 0 && done == total ? "今日总结已完成" : "今日总结")
                    .font(DS.Typo.display(23))
                Text("\(model.snapshot.today)  ·  累计 \(model.snapshot.totalNotes) 篇笔记")
                    .font(DS.Typo.body).foregroundStyle(.secondary).monospacedDigit()
            }
            Spacer()
            if model.isRunning {
                Button { model.section = .activity } label: {
                    Label("查看进度", systemImage: "waveform.path.ecg")
                }.buttonStyle(.pressableProminent)
            } else if model.binaryURL == nil || !model.snapshot.hasKnowledgeRoot {
                Button { model.section = model.binaryURL == nil ? .cli : .settings } label: {
                    Label(model.binaryURL == nil ? "安装 sift" : "配置知识库",
                          systemImage: model.binaryURL == nil ? "arrow.down.circle" : "gearshape")
                }.buttonStyle(.pressableProminent)
            } else {
                Button {
                    model.summarizeDate = Date()
                    model.section = .summarize
                } label: {
                    Label("选择来源", systemImage: "sparkles")
                }
                .buttonStyle(.pressableProminent)
                .help("前往总结页，保留当前来源选择")
            }
        }
        .padding(DS.Space.xl)
        .background {
            LinearGradient(colors: [.accentColor.opacity(0.13), .indigo.opacity(0.045)],
                           startPoint: .topLeading, endPoint: .bottomTrailing)
        }
        .clipShape(RoundedRectangle(cornerRadius: DS.Radius.card))
        .cardSurface(padding: 0)
    }

    private func todoSection(_ todo: TodoOverview) -> some View {
        let limit = 5
        let shown = todo.recentItems(limit: limit)
        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("未完成待办", symbol: "checklist", trailing: AnyView(
                HStack(spacing: DS.Space.sm) {
                    Text("\(todo.openCount) 条")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                    Button("查看全部") { model.openAllTodos() }
                        .buttonStyle(.pressable)
                        .help(todo.pageURL == nil ? "打开待办目录" : "打开跨天未完成待办总览")
                }
            ))
            VStack(alignment: .leading, spacing: 0) {
                if todo.openCount == 0 || shown.isEmpty {
                    Text("最近 \(todo.windowDays) 天没有未完成待办")
                        .font(DS.Typo.body)
                        .foregroundStyle(.tertiary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, DS.Space.sm)
                        .padding(.vertical, DS.Space.md)
                } else {
                    ForEach(Array(shown.enumerated()), id: \.offset) { index, item in
                        TodoRow(item: item) { model.openTodoItem(item) }
                        if index < shown.count - 1 || todo.openCount > shown.count {
                            Divider().padding(.leading, DS.Space.sm)
                        }
                    }
                    if todo.openCount > shown.count {
                        Text("还有 \(todo.openCount - shown.count) 条，点「查看全部」查看完整列表")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.horizontal, DS.Space.sm)
                            .padding(.vertical, DS.Space.sm)
                    }
                }
            }
            .cardSurface(padding: DS.Space.sm)
        }
    }

    private var knowledge: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("知识库", symbol: "externaldrive")
            HStack(spacing: DS.Space.md) {
                if let root = model.snapshot.knowledgeRoot {
                    Image(systemName: "folder.fill").font(.title2).foregroundStyle(.tint)
                    VStack(alignment: .leading, spacing: DS.Space.xs) {
                        Text(root.lastPathComponent).font(DS.Typo.rowTitle).lineLimit(1)
                        Text(root.path)
                            .font(DS.Typo.caption).foregroundStyle(.secondary)
                            .lineLimit(1).truncationMode(.middle).help(root.path).textSelection(.enabled)
                    }
                    Spacer()
                    Button("配置文件") { model.openConfigFile() }.buttonStyle(.pressable)
                    Button("打开目录") { model.openKnowledgeRoot() }.buttonStyle(.pressable)
                } else {
                    EmptyState(title: "还未连接知识库", detail: "在设置中填写 SIFT_HOME，指定 Obsidian 库的位置。")
                    Button("去设置") { model.section = .settings }.buttonStyle(.pressable)
                }
            }
            .cardSurface()
        }
    }
}

private struct TodoRow: View {
    let item: TodoOverviewItem
    let action: () -> Void

    private var priorityColor: Color {
        switch item.priority {
        case "高": DS.StatusColor.fail
        case "中": DS.StatusColor.warn
        case "低": DS.StatusColor.ok
        default: DS.StatusColor.idle
        }
    }

    private var accessibilityText: String {
        var parts = [item.day]
        if !item.priority.isEmpty { parts.append("优先级 \(item.priority)") }
        if !item.source.isEmpty { parts.append("来源 \(item.source)") }
        parts.append(item.text)
        return parts.joined(separator: "，")
    }

    var body: some View {
        Button(action: action) {
            HStack(alignment: .top, spacing: DS.Space.sm) {
                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    HStack(spacing: DS.Space.sm) {
                        Text(item.day)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .monospacedDigit()
                        if !item.priority.isEmpty {
                            HStack(spacing: 4) {
                                StatusDot(color: priorityColor, size: 6)
                                Text(item.priority)
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        if !item.source.isEmpty {
                            Text(item.source)
                                .font(DS.Typo.caption)
                                .foregroundStyle(.tertiary)
                                .lineLimit(1)
                        }
                    }
                    Text(item.text)
                        .font(DS.Typo.body)
                        .foregroundStyle(.primary)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: DS.Space.sm)
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.tertiary)
                    .padding(.top, 2)
                    .accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .hoverRow()
        .help("\(item.text)\n原待办：\(item.url.path)")
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilityText)
        .accessibilityHint("打开原待办文件")
    }
}

private struct SourceRow: View {
    @EnvironmentObject private var model: AppModel
    let source: AgentSource

    private var tint: Color {
        switch source {
        case .claude: .orange
        case .codex: .blue
        case .opencode: .teal
        case .gemini: .purple
        }
    }

    var body: some View {
        let today = model.snapshot.todayNote(source)
        let note = today ?? model.snapshot.latestNote(source)
        HStack(spacing: DS.Space.md) {
            Image(systemName: source.symbol)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(tint)
                .frame(width: 34, height: 34)
                .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 9))
                .accessibilityHidden(true)
            Text(source.title).font(DS.Typo.rowTitle).frame(width: 106, alignment: .leading)
            HStack(spacing: DS.Space.sm) {
                StatusDot(color: today == nil ? DS.StatusColor.idle : DS.StatusColor.ok)
                Text(today == nil ? "未总结" : "已总结")
                if let today {
                    Text(SiftDate.displayFormatter.string(from: today.modified)).monospacedDigit()
                } else if let note {
                    Text("最近 \(note.day)").monospacedDigit()
                }
            }
            .font(DS.Typo.body).foregroundStyle(.secondary)
            Spacer(minLength: 0)
            if let note {
                Button(today == nil ? "打开上次" : "打开笔记") { model.openNote(note) }
                    .buttonStyle(.pressable)
                    .help(note.url.path)
            }
            if today == nil {
                Button("去总结") {
                    model.summarizeSelection = [source]
                    model.summarizeDate = Date()
                    model.section = .summarize
                }
                .buttonStyle(.pressable)
                .disabled(model.isRunning)
                .help("预选今天的 \(source.title)，前往总结页")
            }
            if let note {
                Button { model.revealInFinder(note.url) } label: {
                    Label("在 Finder 中显示", systemImage: "magnifyingglass").labelStyle(.iconOnly)
                }
                .buttonStyle(.borderless)
                .help("在 Finder 中显示")
            }
        }
        .hoverRow()
    }
}
