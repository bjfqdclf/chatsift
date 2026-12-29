import AppKit
import SwiftUI

/// 菜单栏控制中心（`.menuBarExtraStyle(.window)`）：
/// 展示今日概览、一键总结、图谱与定时任务状态、今日笔记快捷入口以及维护操作。
struct MenuBarContent: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var contentHeight: CGFloat = 0
    @State private var hoveringMissingCLI = false
    @State private var hoveringGraph = false
    @State private var hoveringSchedule = false
    @State private var handledExpanded = false

    private var todayDoneSources: [(source: AgentSource, note: NoteInfo)] {
        model.orderedDefaults.compactMap { source in
            guard let note = model.snapshot.todayNote(source) else { return nil }
            return (source, note)
        }
    }

    private var hasUpdateAvailable: Bool {
        model.appUpdateCheck.availableVersion != nil || model.updateCheck.availableVersion != nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            header
            TodoUndoToast(surface: .menuBar)
            if model.isRunning {
                runningBanner
            }
            if model.binaryURL == nil {
                missingCLIBanner
            } else {
                primaryAction
            }
            quickGrid
            todaySection
            if let todo = model.snapshot.todoOverview,
               todo.openCount > 0 || !todo.needsConfirmItems.isEmpty || !todo.handledItems.isEmpty {
                todoSection(todo)
            }
            Divider().opacity(0.45)
            utilityRows
            Divider().opacity(0.45)
            footer
        }
        .padding(DS.Space.md + 2)
        .frame(width: 340)
        .fixedSize(horizontal: false, vertical: true)
        .background(
            GeometryReader { proxy in
                Color.clear
                    .onAppear { contentHeight = proxy.size.height }
                    .onChange(of: proxy.size.height) { _, newValue in contentHeight = newValue }
            }
        )
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Color(nsColor: .windowBackgroundColor).ignoresSafeArea())
        .background(MenuBarWindowSync(targetHeight: contentHeight))
        .onAppear {
            model.reload()
            model.refreshSchedule()
        }
        .alert("待办操作失败", isPresented: todoErrorPresented) {
            Button("知道了", role: .cancel) { model.clearTodoError(for: .menuBar) }
        } message: {
            Text(model.todoCompletionError ?? "")
        }
    }

    private var todoErrorPresented: Binding<Bool> {
        Binding(
            get: { model.isPresentingTodoError(on: .menuBar) },
            set: {
                if !$0 { model.clearTodoError(for: .menuBar) }
            }
        )
    }

    // MARK: - 顶部品牌与主窗口入口

    private var header: some View {
        HStack(spacing: DS.Space.sm + 2) {
            BrandBadge(size: 30)
            VStack(alignment: .leading, spacing: 1.5) {
                Text("ChatSift")
                    .font(.system(size: 13.5, weight: .semibold))
                HStack(spacing: 5) {
                    StatusDot(color: model.binaryURL == nil ? DS.StatusColor.warn : DS.StatusColor.ok, size: 6)
                    Text("今天 · \(model.snapshot.today)")
                        .font(.system(size: 11.5).monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            Button {
                openMain(model.section)
            } label: {
                Label("主窗口", systemImage: "macwindow")
                    .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.pressable)
            .help("打开 ChatSift 主窗口")
        }
    }

    // MARK: - 实时运行中提示条

    private var runningBanner: some View {
        HStack(spacing: DS.Space.sm) {
            ProgressView()
                .controlSize(.small)
                .scaleEffect(0.85)
            VStack(alignment: .leading, spacing: 1) {
                Text(model.runningTask ?? String(localized: "正在运行…"))
                    .font(.system(size: 12, weight: .medium))
                    .lineLimit(1)
                if let detail = model.progress?.detail, !detail.isEmpty {
                    Text(detail)
                        .font(.system(size: 10.5))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
            }
            Spacer(minLength: 0)
            Button {
                openMain(.activity)
            } label: {
                Image(systemName: "arrow.up.right.square")
                    .font(.system(size: 12))
            }
            .buttonStyle(.pressable)
            .help("在主窗口「活动」页查看实时日志")

            Button {
                model.cancel()
            } label: {
                Text(model.isCancelling ? "中断中" : "中断")
                    .font(.system(size: 11.5, weight: .medium))
            }
            .buttonStyle(.pressable)
            .disabled(model.isCancelling)
            .help("中断当前运行的任务")
        }
        .padding(.horizontal, DS.Space.sm + 2)
        .padding(.vertical, DS.Space.sm)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color.accentColor.opacity(0.11))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.accentColor.opacity(0.24))
        }
    }

    // MARK: - 缺失 CLI 提示

    private var missingCLIBanner: some View {
        Button {
            openMain(.cli)
        } label: {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(DS.StatusColor.warn)
                VStack(alignment: .leading, spacing: 1) {
                    Text("未找到 sift CLI")
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(.primary)
                    Text("点击前往 CLI 页一键安装")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.tertiary)
            }
            .padding(.horizontal, DS.Space.md)
            .padding(.vertical, DS.Space.sm + 2)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .fill(DS.StatusColor.warn.opacity(hoveringMissingCLI ? 0.17 : 0.12))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .strokeBorder(DS.StatusColor.warn.opacity(hoveringMissingCLI ? 0.42 : 0.28))
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hoveringMissingCLI = $0 }
        .animation(.easeOut(duration: 0.12), value: hoveringMissingCLI)
    }

    // MARK: - 主动作：总结今天（点卡片进总览，点右侧按钮执行总结）

    private var primaryAction: some View {
        let progress = model.snapshot.todaySummaryProgress(for: model.orderedDefaults)
        let total = progress.total
        let done = progress.done
        let sourcesText = model.orderedDefaults.map(\.title).joined(separator: " · ")
        let canSummarize = !model.isRunning && !model.orderedDefaults.isEmpty

        return HStack(spacing: DS.Space.sm) {
            Button {
                openMain(.dashboard)
            } label: {
                HStack(spacing: DS.Space.sm + 2) {
                    Image(systemName: "wand.and.stars")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 30, height: 30)
                        .background(.white.opacity(0.18), in: RoundedRectangle(cornerRadius: 8, style: .continuous))

                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: DS.Space.xs) {
                            Text("总结今天")
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundStyle(.white)
                            if total > 0 {
                                Text("\(done)/\(total)")
                                    .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                    .foregroundStyle(.white.opacity(0.9))
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 1)
                                    .background(.white.opacity(0.18), in: Capsule())
                            }
                        }
                        Text(sourcesText.isEmpty ? String(localized: "尚未选择默认来源") : sourcesText)
                            .font(.system(size: 11))
                            .foregroundStyle(.white.opacity(0.84))
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }

                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("进入主窗口总览页面")

            SummarizeTriggerButton(disabled: !canSummarize) {
                model.summarizeToday()
            }
            .help(canSummarize ? "立即总结今天默认来源的对话" : (model.isRunning ? "已有任务正在运行" : "请先在设置中选择默认来源"))
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm + 2)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [Color.accentColor, Color.accentColor.opacity(0.86)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
        }
    }

    // MARK: - 快捷双卡：图谱 + 定时任务

    private var quickGrid: some View {
        HStack(spacing: DS.Space.sm) {
            graphTile
            scheduleTile
        }
    }

    private var graphTile: some View {
        let running = model.wikiState.url != nil
        return HStack(spacing: DS.Space.xs) {
            Button {
                openMain(.graph)
                if !running { model.startWiki() }
            } label: {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 5) {
                        Image(systemName: "point.3.connected.trianglepath.dotted")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(running ? DS.StatusColor.ok : Color.accentColor)
                        Spacer(minLength: 0)
                        StatusDot(color: running ? DS.StatusColor.ok : DS.StatusColor.idle, size: 6)
                    }
                    Text(running ? "查看图谱" : "启动图谱")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.primary)
                    Text(running ? "服务运行中" : "本地知识图谱")
                        .font(.system(size: 10.5))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(model.wikiState.isBusy)

            if running {
                Button {
                    model.stopWiki()
                } label: {
                    Image(systemName: "stop.circle.fill")
                        .font(.system(size: 15))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .help("停止本地图谱服务")
            }
        }
        .padding(.horizontal, DS.Space.sm + 2)
        .padding(.vertical, DS.Space.sm + 1)
        .frame(maxWidth: .infinity)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color.primary.opacity(hoveringGraph ? 0.08 : 0.045))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(
                    running
                        ? DS.StatusColor.ok.opacity(hoveringGraph ? 0.45 : 0.28)
                        : Color.primary.opacity(hoveringGraph ? 0.14 : 0.07)
                )
        }
        .onHover { hoveringGraph = $0 }
        .animation(.easeOut(duration: 0.12), value: hoveringGraph)
    }

    private var scheduleTile: some View {
        let state = model.scheduleState
        let dotColor: Color = state.isActive
            ? DS.StatusColor.ok
            : (state.configured && state.enabled ? DS.StatusColor.warn : DS.StatusColor.idle)
        let detail: String = if state.isActive {
            String(localized: "每天 \(state.time)")
        } else if state.configured && !state.enabled {
            String(localized: "已停用")
        } else if state.configured {
            String(localized: "调度未注册")
        } else {
            String(localized: "未配置")
        }

        return Button {
            openMain(.schedule)
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 5) {
                    Image(systemName: "clock.arrow.2.circlepath")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(state.isActive ? Color.accentColor : .secondary)
                    Spacer(minLength: 0)
                    StatusDot(color: dotColor, size: 6)
                }
                Text("定时任务")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.primary)
                Text(detail)
                    .font(.system(size: 10.5).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            .padding(.horizontal, DS.Space.sm + 2)
            .padding(.vertical, DS.Space.sm + 1)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .fill(Color.primary.opacity(hoveringSchedule ? 0.08 : 0.045))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .strokeBorder(Color.primary.opacity(hoveringSchedule ? 0.14 : 0.07))
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hoveringSchedule = $0 }
        .animation(.easeOut(duration: 0.12), value: hoveringSchedule)
        .help("前往主窗口管理定时任务")
    }

    // MARK: - 今日笔记与目录

    private var todaySection: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs + 2) {
            HStack(spacing: DS.Space.xs) {
                Text("今日笔记")
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                Button {
                    model.openTodayFolder()
                    dismiss()
                } label: {
                    Label("今日目录", systemImage: "folder")
                        .font(.system(size: 11))
                }
                .buttonStyle(.pressable)
                .disabled(model.snapshot.dailyRoot == nil)
                .help("在访达中打开今日笔记目录")

                Button {
                    model.openKnowledgeRoot()
                    dismiss()
                } label: {
                    Label("知识库", systemImage: "books.vertical")
                        .font(.system(size: 11))
                }
                .buttonStyle(.pressable)
                .disabled(model.snapshot.knowledgeRoot == nil)
                .help("在访达中打开知识库根目录")
            }

            if todayDoneSources.isEmpty {
                Text("今天还没有生成总结笔记")
                    .font(.system(size: 11.5))
                    .foregroundStyle(.tertiary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, DS.Space.sm + 2)
                    .padding(.vertical, DS.Space.sm)
                    .background {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .fill(Color.primary.opacity(0.03))
                    }
            } else {
                VStack(spacing: 2) {
                    ForEach(todayDoneSources, id: \.source.id) { item in
                        MenuBarRow(
                            symbol: "doc.text",
                            title: item.source.title,
                            trailingText: String(localized: "打开笔记"),
                            trailingSymbol: "arrow.up.right"
                        ) {
                            model.openNote(item.note)
                            dismiss()
                        }
                    }
                }
                .padding(4)
                .background {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .fill(Color.primary.opacity(0.035))
                }
            }
        }
    }

    // MARK: - 未完成待办

    private func todoSection(_ todo: TodoOverview) -> some View {
        let shown = todo.recentItems(limit: 3)
        return VStack(alignment: .leading, spacing: DS.Space.xs + 2) {
            HStack(spacing: DS.Space.xs) {
                Text("未完成待办")
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(.secondary)
                Text("\(todo.openCount) 条")
                    .font(.system(size: 11).monospacedDigit())
                    .foregroundStyle(.tertiary)
                Spacer(minLength: 0)
                if todo.ledgerUsed {
                    Text("\(todo.todayReconcileCalls)/\(todo.todayReconcileLimit)")
                        .font(.system(size: 10.5).monospacedDigit())
                        .foregroundStyle(.tertiary)
                        .help("今日已自动核对次数")
                    Button {
                        model.runTodoReconcileNow()
                    } label: {
                        Image(systemName: "wand.and.stars")
                            .font(.system(size: 11))
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.isRunning || model.binaryURL == nil)
                    .help("立即核对：运行 sift todo reconcile")
                    .accessibilityLabel("立即核对")
                }
                Button {
                    model.openAllTodos()
                    dismiss()
                } label: {
                    Label("查看全部", systemImage: "checklist")
                        .font(.system(size: 11))
                }
                .buttonStyle(.pressable)
                .help(todo.pageURL == nil ? "在访达中打开待办目录" : "打开跨天未完成待办总览")
            }
            if !todo.needsConfirmItems.isEmpty {
                VStack(spacing: 2) {
                    ForEach(todo.needsConfirmItems) { item in
                        HStack(spacing: DS.Space.xs) {
                            VStack(alignment: .leading, spacing: 1) {
                                Text(item.displayText)
                                    .font(.system(size: 11.5, weight: .medium))
                                    .lineLimit(1)
                                if !item.resolutionEvidence.isEmpty {
                                    Text("证据：\(item.resolutionEvidence)")
                                        .font(.system(size: 10))
                                        .foregroundStyle(.tertiary)
                                        .lineLimit(1)
                                }
                            }
                            Spacer(minLength: 0)
                            Button("确认") { model.confirmTodo(item, from: .menuBar) }
                                .buttonStyle(.pressable)
                            Button("未完成") {
                                model.reopenTodo(item, note: "用户驳回疑似完成", from: .menuBar)
                            }
                            .buttonStyle(.pressable)
                        }
                        .padding(.horizontal, 6)
                        .padding(.vertical, 4)
                    }
                }
                .padding(4)
                .background {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .fill(DS.StatusColor.warn.opacity(0.09))
                }
            }
            if !shown.isEmpty {
                VStack(spacing: 2) {
                    ForEach(Array(shown.enumerated()), id: \.element.id) { _, item in
                        TodoMenuBarRow(
                            item: item,
                            onOpen: {
                                model.openTodoItem(item)
                                dismiss()
                            },
                            onComplete: { model.completeTodo(item, from: .menuBar) },
                            onPin: { model.toggleTodoPin(item, from: .menuBar) },
                            onSnooze: { model.snoozeTodo(item, days: 7, from: .menuBar) }
                        )
                    }
                }
                .padding(4)
                .background {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .fill(Color.primary.opacity(0.035))
                }
            }
            if !todo.handledItems.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    Button {
                        withAnimation(.easeOut(duration: 0.15)) { handledExpanded.toggle() }
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: handledExpanded ? "chevron.down" : "chevron.right")
                                .font(.system(size: 9, weight: .semibold))
                            Text("系统已自动处理（完成 \(todo.autoDoneCount) · 过期 \(todo.expiredCount)）")
                                .font(.system(size: 10.5))
                            Spacer(minLength: 0)
                        }
                        .foregroundStyle(.secondary)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    if handledExpanded {
                        ForEach(todo.handledItems) { item in
                            HStack(spacing: DS.Space.xs) {
                                Text(item.status == "expired" ? "已过期" : "已完成")
                                    .font(.system(size: 10))
                                    .foregroundStyle(.secondary)
                                Text(item.text)
                                    .font(.system(size: 11))
                                    .lineLimit(1)
                                Spacer(minLength: 0)
                                Button("恢复") {
                                    model.reopenTodo(item, note: "用户恢复自动处理", from: .menuBar)
                                }
                                .buttonStyle(.pressable)
                                .help("恢复为未完成（防误判锁）")
                            }
                            .padding(.horizontal, 4)
                            .padding(.vertical, 2)
                        }
                    }
                }
                .padding(.horizontal, 4)
            }
        }
    }

    // MARK: - 维护与设置

    private var utilityRows: some View {
        VStack(spacing: 2) {
            MenuBarRow(
                symbol: "stethoscope",
                title: String(localized: "环境体检"),
                trailingText: model.binaryURL == nil ? String(localized: "需安装 CLI") : nil,
                disabled: model.binaryURL == nil || model.isRunning
            ) {
                openMain(.doctor)
                model.doctor()
            }

            MenuBarRow(
                symbol: "arrow.triangle.2.circlepath",
                title: model.updateMenuTitle,
                badgeColor: hasUpdateAvailable ? DS.StatusColor.warn : nil
            ) {
                model.checkForUpdates(manual: true)
            }

            MenuBarRow(
                symbol: "gearshape",
                title: String(localized: "设置…"),
                shortcut: "⌘,"
            ) {
                openMain(.settings)
            }
        }
    }

    // MARK: - 底栏版本与退出

    private var footer: some View {
        HStack(spacing: DS.Space.sm) {
            Text(versionLine)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(.tertiary)
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 0)
            Button {
                model.quit()
            } label: {
                HStack(spacing: 4) {
                    Text("退出")
                    Text("⌘Q")
                        .font(.system(size: 10.5))
                        .foregroundStyle(.tertiary)
                }
                .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.pressable)
            .keyboardShortcut("q")
            .help("退出 ChatSift（⌘Q）")
        }
    }

    /// 版本行：客户端 + CLI，方便一眼确认和装的是不是同一版。
    private var versionLine: String {
        guard let cli = model.cliVersion else {
            return "ChatSift \(BuildInfo.display)"
        }
        return "ChatSift \(BuildInfo.display) · sift \(cli)"
    }

    private func openMain(_ section: AppSection? = nil) {
        if let section { model.section = section }
        dismiss()
        WindowReopener.reopenMain()
    }
}

/// 保持 `MenuBarExtra(.window)` 宿主窗口高度与内容精确贴合（顶部锚定），
/// 防止内容增高后再变矮时窗口底部残留多余高度或透明色块。
private struct MenuBarWindowSync: NSViewRepresentable {
    let targetHeight: CGFloat

    func makeNSView(context: Context) -> NSView {
        let view = NSView(frame: .zero)
        sync(view)
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        sync(view)
    }

    private func sync(_ view: NSView) {
        let desired = ceil(targetHeight)
        guard desired > 100 else { return }
        DispatchQueue.main.async {
            guard let window = view.window else { return }
            let currentFrame = window.frame
            let contentHeight = window.contentRect(forFrameRect: currentFrame).height
            guard abs(contentHeight - desired) > 1 else { return }
            let delta = desired - contentHeight
            var nextFrame = currentFrame
            nextFrame.size.height += delta
            nextFrame.origin.y -= delta
            window.setFrame(nextFrame, display: true)
        }
    }
}

/// 蓝色主卡右侧独立的「执行总结」按钮，与左侧点击进总览清晰分离、避免误触。
private struct SummarizeTriggerButton: View {
    let disabled: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: "play.fill")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: 30, height: 30)
                .background {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .fill(.white.opacity(hovering && !disabled ? 0.30 : 0.20))
                }
                .overlay {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .strokeBorder(.white.opacity(0.24))
                }
                .opacity(disabled ? 0.45 : 1)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(disabled)
        .onHover { hovering = $0 }
        .accessibilityLabel("立即总结今天")
    }
}

/// 菜单栏未完成待办行：单行精炼标题，点击只读跳转到源待办；支持详情展开、置顶与 +7 天。
private struct TodoMenuBarRow: View {
    let item: TodoOverviewItem
    let onOpen: () -> Void
    let onComplete: () -> Void
    let onPin: () -> Void
    let onSnooze: () -> Void

    @State private var hovering = false
    @State private var detailsExpanded = false

    private var priorityColor: Color {
        switch item.priority {
        case "高": DS.StatusColor.fail
        case "中": DS.StatusColor.warn
        case "低": DS.StatusColor.ok
        default: DS.StatusColor.idle
        }
    }

    private var hasDetails: Bool {
        !item.detail.isEmpty || !item.duplicateDays.isEmpty || !item.dueAt.isEmpty
            || !item.expiresAt.isEmpty || item.mentions > 1
    }

    private var accessibilityText: String {
        var parts = [item.day]
        if item.pinned { parts.append(String(localized: "已置顶")) }
        if !item.priority.isEmpty { parts.append(String(localized: "优先级 \(item.priority)")) }
        if !item.source.isEmpty { parts.append(String(localized: "来源 \(item.source)")) }
        if !item.project.isEmpty { parts.append(String(localized: "项目 \(item.project)")) }
        parts.append(item.text)
        return parts.joined(separator: "，")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 2) {
                Button(action: onComplete) {
                    Image(systemName: "circle")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(.secondary)
                        .frame(width: 22, height: 26)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("标记为完成（点击即完成，5 秒内可撤销）")
                .accessibilityLabel("标记完成：\(item.text)")

                Button(action: onOpen) {
                    HStack(alignment: .top, spacing: DS.Space.sm) {
                        Image(systemName: item.pinned ? "pin.fill" : "checklist")
                            .font(.system(size: 12))
                            .foregroundStyle(.secondary)
                            .frame(width: 18)
                        VStack(alignment: .leading, spacing: 1.5) {
                            HStack(spacing: 5) {
                                Text(item.day)
                                    .font(.system(size: 10.5).monospacedDigit())
                                    .foregroundStyle(.secondary)
                                if !item.priority.isEmpty {
                                    StatusDot(color: priorityColor, size: 5.5)
                                    Text(item.priority)
                                        .font(.system(size: 10.5))
                                        .foregroundStyle(.secondary)
                                }
                                if !item.source.isEmpty {
                                    Text(item.source)
                                        .font(.system(size: 10.5))
                                        .foregroundStyle(.tertiary)
                                        .lineLimit(1)
                                }
                                if item.isExpiringSoon {
                                    Text("临期")
                                        .font(.system(size: 9.5, weight: .semibold))
                                        .foregroundStyle(DS.StatusColor.warn)
                                } else if !item.dueAt.isEmpty {
                                    Text("截止 \(item.dueAt)")
                                        .font(.system(size: 10).monospacedDigit())
                                        .foregroundStyle(.tertiary)
                                }
                            }
                            Text(item.displayText)
                                .font(.system(size: 12.5, weight: .medium))
                                .foregroundStyle(.primary)
                                .lineLimit(1)
                                .truncationMode(.tail)
                                .multilineTextAlignment(.leading)
                        }
                        Spacer(minLength: 0)
                        Image(systemName: "arrow.up.right")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(.tertiary)
                            .padding(.top, 2)
                            .accessibilityHidden(true)
                    }
                    .padding(.horizontal, DS.Space.sm)
                    .padding(.vertical, 5)
                    .background {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .fill(Color.primary.opacity(hovering ? 0.07 : 0))
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .onHover { hovering = $0 }
                .help("\(item.text)\n原待办：\(item.url.path)")
                .accessibilityElement(children: .combine)
                .accessibilityLabel(accessibilityText)
                .accessibilityHint("打开 \(item.day) 的待办笔记")

                if item.isLedgerItem {
                    Button(action: onSnooze) {
                        Text("+7")
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(.secondary)
                            .frame(width: 22, height: 26)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .opacity(hovering ? 1 : 0.55)
                    .help("延期 7 天")
                    .accessibilityLabel("延期 7 天：\(item.text)")
                }
                Button(action: onPin) {
                    Image(systemName: item.pinned ? "pin.fill" : "pin")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(item.pinned ? DS.StatusColor.warn : .secondary)
                        .frame(width: 20, height: 26)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .opacity(hovering || item.pinned ? 1 : 0.55)
                .help(item.pinned ? "取消置顶" : "置顶这条待办")

                if hasDetails {
                    Button {
                        withAnimation(.easeOut(duration: 0.15)) { detailsExpanded.toggle() }
                    } label: {
                        Image(systemName: detailsExpanded ? "chevron.up" : "chevron.down")
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(.secondary)
                            .frame(width: 18, height: 26)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(detailsExpanded ? "收起详情" : "展开详情")
                }
            }
            if detailsExpanded {
                VStack(alignment: .leading, spacing: 2) {
                    if !item.detail.isEmpty {
                        Text(item.detail)
                    }
                    if !item.dueAt.isEmpty || !item.expiresAt.isEmpty {
                        HStack(spacing: DS.Space.sm) {
                            if !item.dueAt.isEmpty { Text("截止：\(item.dueAt)") }
                            if !item.expiresAt.isEmpty { Text("有效期至：\(item.expiresAt)") }
                        }
                        .monospacedDigit()
                    }
                    if !item.duplicateDays.isEmpty {
                        Text("另见：\(item.duplicateDays.joined(separator: "、"))")
                    }
                }
                .font(.system(size: 10.5))
                .foregroundStyle(.secondary)
                .padding(.leading, 32)
                .padding(.trailing, DS.Space.sm)
                .padding(.vertical, 4)
            }
        }
        .contextMenu {
            Button(item.pinned ? "取消置顶" : "置顶这条待办") { onPin() }
            if item.isLedgerItem {
                Button("延期 7 天") { onSnooze() }
            }
            Button("标记为完成") { onComplete() }
        }
    }
}

/// 菜单栏面板内的统一列表行：带悬浮高亮、图标、状态点或快捷键提示。
private struct MenuBarRow: View {
    let symbol: String
    let title: String
    var trailingText: String? = nil
    var trailingSymbol: String? = nil
    var shortcut: String? = nil
    var badgeColor: Color? = nil
    var disabled: Bool = false
    let action: () -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: symbol)
                    .font(.system(size: 12.5))
                    .foregroundStyle(.secondary)
                    .frame(width: 18)

                Text(title)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(.primary)
                    .lineLimit(1)

                if let badgeColor {
                    StatusDot(color: badgeColor, size: 6)
                }

                Spacer(minLength: 0)

                if let trailingText {
                    Text(trailingText)
                        .font(.system(size: 11))
                        .foregroundStyle(.tertiary)
                }
                if let trailingSymbol {
                    Image(systemName: trailingSymbol)
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(.tertiary)
                }
                if let shortcut {
                    Text(shortcut)
                        .font(.system(size: 11))
                        .foregroundStyle(.tertiary)
                }
            }
            .padding(.horizontal, DS.Space.sm)
            .padding(.vertical, 6)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .fill(Color.primary.opacity(hovering && !disabled ? 0.07 : 0))
            }
            .opacity(disabled ? 0.45 : 1)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(disabled)
        .onHover { hovering = $0 }
    }
}
