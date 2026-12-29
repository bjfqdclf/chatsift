import SwiftUI

struct DashboardView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var todoExpanded = false
    @State private var handledExpanded = false
    @State private var sourceFilter: TodaySourceFilter = .default

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.xl) {
                if model.binaryURL == nil { cliBanner }
                overview
                todaySourcesSection
                if let todo = model.snapshot.todoOverview {
                    todoSection(todo)
                }
                usageEntry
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
        .alert("待办操作失败", isPresented: todoErrorPresented) {
            Button("知道了", role: .cancel) { model.clearTodoError(for: .dashboard) }
        } message: {
            Text(model.todoCompletionError ?? "")
        }
        .overlay(alignment: .bottom) {
            TodoUndoToast(surface: .dashboard)
                .padding(.bottom, DS.Space.lg)
        }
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
                Text(model.cliAction.map { String(localized: "正在\($0.title)…", bundle: AppLanguage.currentBundle) } ?? "")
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

    private var filteredTodaySources: [AgentSource] {
        TodaySourceFilter.filtered(
            AgentSource.allCases,
            defaults: model.defaultSources,
            isDone: { model.snapshot.todayNote($0) != nil },
            filter: sourceFilter
        )
    }

    private var todaySourcesSection: some View {
        let visible = filteredTodaySources
        let doneCount = AgentSource.allCases.filter { model.snapshot.todayNote($0) != nil }.count
        return VStack(spacing: DS.Space.sm) {
            CardHeader(String(localized: "今日来源", bundle: AppLanguage.currentBundle), symbol: "square.stack.3d.up", trailing: AnyView(
                HStack(spacing: DS.Space.sm) {
                    Text("已总结 \(doneCount)/\(AgentSource.allCases.count)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                    Button { model.openTodayFolder() } label: {
                        Label("今日目录", systemImage: "folder")
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.snapshot.dailyRoot == nil)
                    .help("今天还没有笔记时，打开上级目录")
                }
            ))
            VStack(spacing: DS.Space.sm) {
                HStack(spacing: DS.Space.xs) {
                    ForEach(TodaySourceFilter.allCases) { filter in
                        sourceFilterButton(filter)
                    }
                    Spacer(minLength: 0)
                    if sourceFilter != .default {
                        Button("恢复默认") { sourceFilter = .default }
                            .buttonStyle(.pressable)
                            .help("恢复为默认来源筛选")
                    }
                }
                .padding(.horizontal, DS.Space.xs)
                if visible.isEmpty {
                    EmptyState(
                        title: String(localized: "当前筛选下没有来源", bundle: AppLanguage.currentBundle),
                        detail: String(localized: "试试切换到「全部」，或为今天补充对应来源的总结。", bundle: AppLanguage.currentBundle)
                    )
                    .padding(.horizontal, DS.Space.sm)
                } else {
                    VStack(spacing: 0) {
                        ForEach(visible) { source in
                            SourceRow(source: source)
                            if source != visible.last {
                                Divider().padding(.leading, 54)
                            }
                        }
                    }
                }
            }
            .cardSurface(padding: DS.Space.sm)
        }
    }

    private func sourceFilterButton(_ filter: TodaySourceFilter) -> some View {
        let count = TodaySourceFilter.filtered(
            AgentSource.allCases,
            defaults: model.defaultSources,
            isDone: { model.snapshot.todayNote($0) != nil },
            filter: filter
        ).count
        let selected = sourceFilter == filter
        return Button {
            if reduceMotion {
                sourceFilter = filter
            } else {
                withAnimation(DS.Motion.state(reduceMotion)) { sourceFilter = filter }
            }
        } label: {
            HStack(spacing: 4) {
                Image(systemName: filter.symbol)
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(selected ? Color.accentColor : .secondary)
                    .accessibilityHidden(true)
                Text(filter.title)
                    .font(DS.Typo.caption)
                Text("\(count)")
                    .font(DS.Typo.caption)
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            }
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(
                selected ? Color.accentColor.opacity(0.13) : Color.primary.opacity(0.04),
                in: Capsule()
            )
            .overlay {
                Capsule().strokeBorder(
                    selected ? Color.accentColor.opacity(0.3) : Color.primary.opacity(0.06)
                )
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(filter.title)，\(count) 个来源")
        .accessibilityAddTraits(selected ? .isSelected : [])
        .help("按「\(filter.title)」筛选今日来源")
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
            CardHeader(String(localized: "未完成待办", bundle: AppLanguage.currentBundle), symbol: "checklist", trailing: AnyView(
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
                    if todo.ledgerUsed {
                        Text("今日核对 \(todo.todayReconcileCalls)/\(todo.todayReconcileLimit)")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                            .monospacedDigit()
                            .help("账本每日自动核对预算；点「立即核对」可手动触发 sift todo reconcile")
                    }
                    if todo.ledgerUsed {
                        Button {
                            model.runTodoReconcileNow()
                        } label: {
                            Label("立即核对", systemImage: "wand.and.stars")
                        }
                        .buttonStyle(.pressable)
                        .disabled(model.isRunning || model.binaryURL == nil)
                        .help("运行 sift todo reconcile：有证据变化才调用模型自动核销")
                    }
                    todoOptionsMenu(todo)
                    Button("查看全部") { model.openAllTodos() }
                        .buttonStyle(.pressable)
                        .help(todo.pageURL == nil ? "打开待办目录" : "打开跨天未完成待办总览")
                }
            ))
            if !todo.needsConfirmItems.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: DS.Space.sm) {
                        StatusPill(text: String(localized: "待确认", bundle: AppLanguage.currentBundle), tone: .warn, symbol: "questionmark.circle.fill")
                        Text("疑似已完成 \(todo.needsConfirmItems.count) 条")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, DS.Space.sm)
                    .padding(.vertical, DS.Space.xs)
                    ForEach(Array(todo.needsConfirmItems.enumerated()), id: \.element.id) { index, item in
                        HStack(alignment: .center, spacing: DS.Space.sm) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.displayText)
                                    .font(DS.Typo.body)
                                    .lineLimit(1)
                                    .truncationMode(.tail)
                                if !item.resolutionEvidence.isEmpty {
                                    Text("证据：\(item.resolutionEvidence)")
                                        .font(DS.Typo.caption)
                                        .foregroundStyle(.secondary)
                                        .lineLimit(1)
                                }
                            }
                            Spacer(minLength: DS.Space.sm)
                            Button("确认") { model.confirmTodo(item, from: .dashboard) }
                                .buttonStyle(.pressable)
                                .help("确认已完成")
                            Button("未完成") {
                                model.reopenTodo(item, note: "用户驳回疑似完成", from: .dashboard)
                            }
                            .buttonStyle(.pressable)
                            .help("驳回并写回未完成（同时写入防误判锁）")
                        }
                        .padding(.horizontal, DS.Space.sm)
                        .padding(.vertical, 6)
                        if index < todo.needsConfirmItems.count - 1 {
                            Divider().padding(.leading, DS.Space.sm)
                        }
                    }
                }
                .background {
                    RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                        .fill(DS.StatusColor.warn.opacity(0.08))
                }
            }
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
                            TodoItemRow(
                                item: item,
                                density: .regular,
                                onOpen: { model.openTodoItem(item) },
                                onComplete: { model.completeTodo(item, from: .dashboard) },
                                onPin: { model.toggleTodoPin(item, from: .dashboard) },
                                onSnooze: { model.snoozeTodo(item, days: 7, from: .dashboard) }
                            )
                            if index < shown.count - 1 {
                                Divider().padding(.leading, 44)
                            }
                        }
                    } else {
                        let preview = TodoOverview(
                            todoRoot: todo.todoRoot,
                            openCount: todo.items.count,
                            windowDays: todo.windowDays,
                            items: todo.items,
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
                                TodoItemRow(
                                    item: item,
                                    density: .regular,
                                    onOpen: { model.openTodoItem(item) },
                                    onComplete: { model.completeTodo(item, from: .dashboard) },
                                    onPin: { model.toggleTodoPin(item, from: .dashboard) },
                                    onSnooze: { model.snoozeTodo(item, days: 7, from: .dashboard) }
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

            if !todo.handledItems.isEmpty {
                handledSection(todo)
            }
        }
    }

    @ViewBuilder
    private func handledSection(_ todo: TodoOverview) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(.easeOut(duration: 0.15)) { handledExpanded.toggle() }
            } label: {
                HStack(spacing: DS.Space.xs) {
                    Image(systemName: handledExpanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.secondary)
                    Text("系统已自动处理（完成 \(todo.autoDoneCount) · 过期 \(todo.expiredCount)）")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                    Spacer()
                    if handledExpanded {
                        Text("一键恢复可撤回自动完成 / 过期")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.horizontal, DS.Space.xs)
            .padding(.vertical, 4)
            if handledExpanded {
                ForEach(Array(todo.handledItems.enumerated()), id: \.element.id) { index, item in
                    HStack(alignment: .center, spacing: DS.Space.sm) {
                        Text(item.status == "expired" ? "已过期" : "已完成")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Color.primary.opacity(0.06), in: Capsule())
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.text)
                                .font(DS.Typo.body)
                                .lineLimit(1)
                                .truncationMode(.tail)
                            if !item.resolutionEvidence.isEmpty {
                                Text(item.resolutionEvidence)
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.tertiary)
                                    .lineLimit(1)
                            }
                        }
                        Spacer(minLength: DS.Space.sm)
                        Button("恢复") {
                            model.reopenTodo(
                                item,
                                note: "用户恢复自动处理",
                                from: .dashboard
                            )
                        }
                        .buttonStyle(.pressable)
                        .help("恢复为未完成（写入防误判锁，避免自动核对再次误判）")
                    }
                    .padding(.horizontal, DS.Space.xs)
                    .padding(.vertical, 5)
                    if index < todo.handledItems.count - 1 {
                        Divider().padding(.leading, DS.Space.xs)
                    }
                }
                .padding(.top, 2)
            }
        }
        .padding(.horizontal, DS.Space.xs)
        .padding(.vertical, DS.Space.sm)
        .cardSurface(padding: DS.Space.sm)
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

    private var usageEntry: some View {
        HStack(spacing: DS.Space.md) {
            Image(systemName: "chart.bar.xaxis")
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(.tint)
                .frame(width: 34, height: 34)
                .background(Color.accentColor.opacity(0.12), in: RoundedRectangle(cornerRadius: 9))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text("模型用量")
                    .font(DS.Typo.rowTitle)
                Text("查看每次模型调用的操作、模型与 token 消耗")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: DS.Space.sm)
            Button {
                model.openModelUsage()
            } label: {
                Label("查看用量", systemImage: "arrow.right")
            }
            .buttonStyle(.pressable)
            .disabled(model.binaryURL == nil)
            .help(model.binaryURL == nil ? "先在设置中指定 sift 路径" : "打开活动页的模型用量分段")
        }
        .cardSurface(padding: DS.Space.md)
    }

    private var knowledge: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader(String(localized: "知识库", bundle: AppLanguage.currentBundle), symbol: "externaldrive")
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
                    EmptyState(title: String(localized: "还未连接知识库", bundle: AppLanguage.currentBundle), detail: String(localized: "在设置中填写 SIFT_HOME，指定 Obsidian 库的位置。", bundle: AppLanguage.currentBundle))
                    Button("去设置") { model.section = .settings }.buttonStyle(.pressable)
                }
            }
            .cardSurface()
        }
    }
}

/// 点击即完成后的 5 秒撤销 Toast（Dashboard 与菜单栏共用）。
struct TodoUndoToast: View {
    @EnvironmentObject private var model: AppModel
    let surface: TodoPresentationSurface

    var body: some View {
        if let undo = model.todoUndo, undo.surface == surface {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(DS.StatusColor.ok)
                Text(undo.message)
                    .font(DS.Typo.caption)
                    .lineLimit(1)
                Spacer(minLength: DS.Space.sm)
                Button("撤销") { model.undoTodoCompletion() }
                    .buttonStyle(.pressableProminent)
                    .help("撤销这次完成，恢复为未完成")
                Button {
                    model.dismissTodoUndo()
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .help("关闭提示")
            }
            .padding(.horizontal, DS.Space.md)
            .padding(.vertical, DS.Space.sm)
            .frame(maxWidth: 420)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08))
            }
            .shadow(color: .black.opacity(0.12), radius: 10, y: 4)
            .transition(.move(edge: .bottom).combined(with: .opacity))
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
        case .antigravity: .green
        }
    }

    var body: some View {
        let today = model.snapshot.todayNote(source)
        let note = today ?? model.snapshot.latestNote(source)
        HStack(spacing: DS.Space.md) {
            AgentSourceIcon(source: source, size: 16)
                .foregroundStyle(tint)
                .frame(width: 34, height: 34)
                .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 9))
                .accessibilityHidden(true)
            Text(source.title).font(DS.Typo.rowTitle).frame(width: 106, alignment: .leading)
            HStack(spacing: DS.Space.sm) {
                StatusPill(
                    text: today == nil ? String(localized: "未总结", bundle: AppLanguage.currentBundle) : String(localized: "已总结", bundle: AppLanguage.currentBundle),
                    tone: today == nil ? .neutral : .ok,
                    symbol: today == nil ? "circle.dashed" : "checkmark.circle.fill"
                )
                if let today {
                    Text(SiftDate.displayFormatter.string(from: today.modified))
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                } else if let note {
                    Text("最近 \(note.day)")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }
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
