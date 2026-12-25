import SwiftUI

struct DashboardView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var todoExpanded = false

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
        .alert("标记为完成？", isPresented: todoCompletionPresented) {
            Button("取消", role: .cancel) { model.cancelTodoCompletion() }
            Button("完成") { model.confirmTodoCompletion() }
        } message: {
            Text(todoCompletionMessage)
        }
        .alert("待办操作失败", isPresented: todoErrorPresented) {
            Button("知道了", role: .cancel) { model.clearTodoError(for: .dashboard) }
        } message: {
            Text(model.todoCompletionError ?? "")
        }
    }

    private var todoCompletionPresented: Binding<Bool> {
        Binding(
            get: { model.isPresentingTodoCompletion(on: .dashboard) },
            set: {
                if !$0 && model.isPresentingTodoCompletion(on: .dashboard) {
                    model.cancelTodoCompletion()
                }
            }
        )
    }

    private var todoCompletionMessage: String {
        guard let item = model.pendingTodoCompletion?.item else { return "" }
        return "\(item.day) · \(item.text)\n\n原待办文件会先备份到 .backups/todo，再把这一行改为 - [x]。"
    }

    private var todoErrorPresented: Binding<Bool> {
        Binding(
            get: { model.isPresentingTodoError(on: .dashboard) },
            set: {
                if !$0 { model.clearTodoError(for: .dashboard) }
            }
        )
    }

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

    private let todoDefaultLimit = 5

    private func todoSection(_ todo: TodoOverview) -> some View {
        let shown = todoExpanded ? todo.items : todo.recentItems(limit: todoDefaultLimit)
        let filtered = !todo.config.priority.isEmpty || todo.config.highOnly
        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("未完成待办", symbol: "checklist", trailing: AnyView(
                HStack(spacing: DS.Space.sm) {
                    if todo.unfilteredCount > todo.openCount {
                        Text("已筛选 · 共 \(todo.unfilteredCount) 条")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                            .monospacedDigit()
                    }
                    Text("\(todo.openCount) 条")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                    todoOptionsMenu(todo)
                    Button("查看全部") { model.openAllTodos() }
                        .buttonStyle(.pressable)
                        .help(todo.pageURL == nil ? "打开待办目录" : "打开跨天未完成待办总览")
                }
            ))
            VStack(alignment: .leading, spacing: 0) {
                if todo.openCount == 0 || shown.isEmpty {
                    Text(filtered && todo.unfilteredCount > 0
                         ? "当前筛选下没有未完成待办（共 \(todo.unfilteredCount) 条未显示）"
                         : "最近 \(todo.windowDays) 天没有未完成待办")
                        .font(DS.Typo.body)
                        .foregroundStyle(.tertiary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, DS.Space.sm)
                        .padding(.vertical, DS.Space.md)
                        .accessibilityLabel(filtered && todo.unfilteredCount > 0
                                           ? "当前筛选下没有未完成待办"
                                           : "最近 \(todo.windowDays) 天没有未完成待办")
                } else {
                    if todo.config.groupBy == .day {
                        ForEach(Array(shown.enumerated()), id: \.element.id) { index, item in
                            TodoRow(
                                item: item,
                                onOpen: { model.openTodoItem(item) },
                                onComplete: { model.requestCompleteTodo(item, from: .dashboard) },
                                onPin: { model.toggleTodoPin(item, from: .dashboard) }
                            )
                            if index < shown.count - 1 {
                                Divider().padding(.leading, 44)
                            }
                        }
                    } else {
                        let preview = TodoOverview(
                            todoRoot: todo.todoRoot,
                            openCount: shown.count,
                            windowDays: todo.windowDays,
                            items: shown,
                            pageURL: todo.pageURL,
                            config: todo.config,
                            unfilteredCount: todo.unfilteredCount
                        )
                        ForEach(Array(preview.groupedItems(by: todo.config.groupBy).enumerated()), id: \.element.id) { sectionIndex, section in
                            if sectionIndex > 0 { Divider() }
                            Text(section.title)
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, DS.Space.sm)
                                .padding(.top, DS.Space.sm)
                                .padding(.bottom, DS.Space.xs)
                            ForEach(Array(section.items.enumerated()), id: \.element.id) { index, item in
                                TodoRow(
                                    item: item,
                                    onOpen: { model.openTodoItem(item) },
                                    onComplete: { model.requestCompleteTodo(item, from: .dashboard) },
                                    onPin: { model.toggleTodoPin(item, from: .dashboard) }
                                )
                                if index < section.items.count - 1 {
                                    Divider().padding(.leading, 44)
                                }
                            }
                        }
                    }
                    if todo.openCount > todoDefaultLimit {
                        Divider().padding(.leading, DS.Space.sm)
                        HStack(spacing: DS.Space.sm) {
                            if !todoExpanded {
                                Text("还有 \(todo.openCount - shown.count) 条，点「展开全部」或「查看全部」")
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.secondary)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            Button(todoExpanded ? "收起" : "展开全部（\(todo.openCount) 条）") {
                                withAnimation(.easeOut(duration: 0.15)) { todoExpanded.toggle() }
                            }
                            .buttonStyle(.pressable)
                            .help(todoExpanded ? "只显示最近 5 条" : "在总览页内联展开全部待办")
                        }
                        .padding(.horizontal, DS.Space.sm)
                        .padding(.vertical, DS.Space.sm)
                    }
                }
            }
            .cardSurface(padding: DS.Space.sm)
        }
    }

    @ViewBuilder
    private func todoOptionsMenu(_ todo: TodoOverview) -> some View {
        let config = todo.config
        Menu {
            Menu("窗口") {
                ForEach([7, 14, 30], id: \.self) { days in
                    Button {
                        model.updateTodoConfig(from: .dashboard) { $0.windowDays = days }
                    } label: {
                        if todo.windowDays == days {
                            Label("最近 \(days) 天", systemImage: "checkmark")
                        } else {
                            Text("最近 \(days) 天")
                        }
                    }
                }
            }
            Menu("优先级") {
                Button {
                    model.updateTodoConfig(from: .dashboard) { $0.priority = ""; $0.highOnly = false }
                } label: {
                    if config.priority.isEmpty && !config.highOnly {
                        Label("全部", systemImage: "checkmark")
                    } else {
                        Text("全部")
                    }
                }
                Button {
                    model.updateTodoConfig(from: .dashboard) { $0.highOnly.toggle(); if $0.highOnly { $0.priority = "" } }
                } label: {
                    if config.highOnly {
                        Label("仅高优先级", systemImage: "checkmark")
                    } else {
                        Text("仅高优先级")
                    }
                }
                ForEach(["高", "中", "低"], id: \.self) { priority in
                    Button {
                        model.updateTodoConfig(from: .dashboard) { $0.priority = priority; $0.highOnly = false }
                    } label: {
                        if config.priority == priority {
                            Label("只看「\(priority)」", systemImage: "checkmark")
                        } else {
                            Text("只看「\(priority)」")
                        }
                    }
                }
            }
            Menu("分组") {
                ForEach(TodoGrouping.allCases) { grouping in
                    Button {
                        model.updateTodoConfig(from: .dashboard) { $0.groupBy = grouping }
                    } label: {
                        if config.groupBy == grouping {
                            Label(grouping.title, systemImage: "checkmark")
                        } else {
                            Text(grouping.title)
                        }
                    }
                }
            }
            Button {
                model.updateTodoConfig(from: .dashboard) { $0.remind.toggle() }
            } label: {
                if config.remind {
                    Label("每日提醒（已开）", systemImage: "checkmark")
                } else {
                    Text("每日提醒")
                }
            }
            Button {
                model.updateTodoConfig(from: .dashboard) { $0.dedupe.toggle() }
            } label: {
                if config.dedupe {
                    Label("跨天去重（已开）", systemImage: "checkmark")
                } else {
                    Text("跨天去重")
                }
            }
        } label: {
            Label("选项", systemImage: "slider.horizontal.3")
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .help("调整待办窗口、优先级过滤、分组与去重（写入 .chatsift-todo.json）")
        .accessibilityLabel("待办视图选项")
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
    let onOpen: () -> Void
    let onComplete: () -> Void
    let onPin: () -> Void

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
        if item.pinned { parts.append("已置顶") }
        if !item.priority.isEmpty { parts.append("优先级 \(item.priority)") }
        if !item.source.isEmpty { parts.append("来源 \(item.source)") }
        if !item.project.isEmpty { parts.append("项目 \(item.project)") }
        parts.append(item.text)
        if !item.duplicateDays.isEmpty { parts.append("另见 \(item.duplicateDays.joined(separator: "、"))") }
        return parts.joined(separator: "，")
    }

    var body: some View {
        HStack(alignment: .top, spacing: DS.Space.xs) {
            Button(action: onComplete) {
                Image(systemName: "circle")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 26, height: 28)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("标记为完成（会先备份原文件并确认）")
            .accessibilityLabel("标记完成：\(item.text)")
            .accessibilityHint("先备份原待办文件，再把这一行改为已完成")

            Button(action: onOpen) {
                HStack(alignment: .top, spacing: DS.Space.sm) {
                    VStack(alignment: .leading, spacing: DS.Space.xs) {
                        HStack(spacing: DS.Space.sm) {
                            if item.pinned {
                                Image(systemName: "pin.fill")
                                    .font(.system(size: 9))
                                    .foregroundStyle(DS.StatusColor.warn)
                                    .accessibilityHidden(true)
                            }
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
                            if !item.project.isEmpty {
                                Text("项目：\(item.project)")
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.tertiary)
                                    .lineLimit(1)
                            }
                        }
                        Text(item.displayText)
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
            .accessibilityHint("打开 \(item.day) 的待办笔记")
        }
        .padding(.trailing, DS.Space.xs)
        .contextMenu {
            Button(item.pinned ? "取消置顶" : "置顶这条待办") { onPin() }
            Button("标记为完成…") { onComplete() }
            Button("打开原待办") { onOpen() }
        }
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
