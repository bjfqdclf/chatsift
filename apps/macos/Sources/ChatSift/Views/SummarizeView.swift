import SwiftUI

struct SummarizeView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var showingCalendar = false
    @State private var calendarSession = UUID()
    @State private var hoveringDate = false
    @State private var confirmingMissingRun = false
    @State private var pendingMissingRunSources: [AgentSource] = []

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                setupCard
                pipelineCard
                ingestCard
                plannedCommands
            }
            .padding(DS.Space.xl)
            // 和总览 / CLI / 集成页一致：限宽但居中，再撑满让 ScrollView 铺满窗口。
            // 只写 `maxWidth: 820, alignment: .leading` 会让 ScrollView 自己也缩到 820，
            // 窗口宽时右边留一条空白、滚动条还悬在中间。
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            actionBar
        }
        .task(id: selectedDay) {
            // 页面出现 / 选中日期变化：只读刷新该日覆盖，不改选择也不运行。
            model.refreshSummaryCoverage()
            // 首次出现自动只读预览；离开页面时取消在跑进程。
            if model.ingestPreviewState == .idle {
                model.refreshIngestPreview()
            }
            // 页面停留期间每 60 秒自动只读刷新覆盖；离开页面或切日时自动取消。
            while !Task.isCancelled {
                try? await Task.sleep(
                    nanoseconds: UInt64(SummaryCoverageRules.autoRefreshIntervalSeconds) * 1_000_000_000
                )
                guard !Task.isCancelled else { break }
                model.refreshSummaryCoverage()
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            model.refreshSummaryCoverage()
        }
        .onChange(of: model.snapshot.today) { _, _ in
            model.refreshSummaryCoverage()
        }
        .onDisappear {
            model.cancelIngestPreview()
        }
        .alert(
            "确认摄入原文？",
            isPresented: Binding(
                get: { model.ingestConfirmationPending },
                set: { shown in if !shown { model.cancelIngestConfirmation() } }
            )
        ) {
            Button("取消", role: .cancel) { model.cancelIngestConfirmation() }
            Button("摄入 \(model.ingestConfirmationCount) 篇原文") { model.confirmIngest() }
        } message: {
            Text(ingestConfirmationMessage)
        }
        .onChange(of: model.showsGuide) { _, shown in
            // 指引浮层打开时收掉月历，别让它浮在指引上面。
            if shown { showingCalendar = false }
        }
    }

    // MARK: - 日期与来源

    private var setupCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            dateSection
            Divider().opacity(0.55)
            sourceSection
        }
        .cardSurface()
    }

    private var dateSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("总结日期", symbol: "calendar", trailing: AnyView(
                Button {
                    model.reloadSummaryCoverage()
                } label: {
                    Label(SummaryCoverageRules.refreshButtonTitle, systemImage: "arrow.clockwise")
                        .fixedSize()
                }
                .buttonStyle(.pressable)
                .help(SummaryCoverageRules.refreshButtonHelp)
                .accessibilityHint(SummaryCoverageRules.refreshButtonHelp)
            ))
            HStack(spacing: DS.Space.sm) {
                dayArrow(-1)
                Button {
                    calendarSession = UUID()
                    showingCalendar = true
                } label: {
                    HStack(spacing: DS.Space.md) {
                        Text(selectedDay.replacingOccurrences(of: "-", with: "/"))
                            .font(DS.Typo.display(24))
                            .monospacedDigit()
                        Image(systemName: "chevron.down")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(.tint)
                    }
                    .padding(.horizontal, DS.Space.md)
                    .frame(height: 40)
                    .background(
                        Color.accentColor.opacity(hoveringDate ? 0.16 : 0.10),
                        in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    )
                    .overlay {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .strokeBorder(Color.accentColor.opacity(hoveringDate ? 0.38 : 0.18))
                    }
                    .animation(.easeOut(duration: 0.12), value: hoveringDate)
                }
                .buttonStyle(.plain)
                .onHover { hoveringDate = $0 }
                .help("打开月历选择总结日期")
                .popover(isPresented: $showingCalendar, arrowEdge: .bottom) {
                    SummaryCalendar(selection: model.summarizeDate, session: calendarSession) { date in
                        model.summarizeDate = date
                        showingCalendar = false
                    }
                    .id(calendarSession)
                }
                dayArrow(1)
                Spacer(minLength: 0)
                Button("昨天") { model.summarizeDate = SiftDate.offset(-1) }
                    .buttonStyle(.pressable)
                    .disabled(selectedDay == SiftDate.day(for: SiftDate.offset(-1)))
                Button("今天") { model.summarizeDate = Date() }
                    .buttonStyle(.pressable)
                    .disabled(selectedDay == SiftDate.today)
            }

            Label(dayStatus, systemImage: "info.circle")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            Text(SummaryCoverageRules.autoRefreshCaption)
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
        }
    }

    private func dayArrow(_ offset: Int) -> some View {
        let title = offset < 0 ? "前一天" : "后一天"
        return Button {
            model.summarizeDate = SiftDate.offset(offset, from: model.summarizeDate)
        } label: {
            Label(title, systemImage: offset < 0 ? "chevron.left" : "chevron.right")
                .labelStyle(.iconOnly)
                .frame(width: 14, height: 24)
        }
        .buttonStyle(.pressable)
        .help(title)
    }

    private var selectedDay: String { SiftDate.day(for: model.summarizeDate) }

    private var dayStatus: String {
        SummaryCoverageRules.dayStatus(
            load: model.summaryCoverage,
            day: selectedDay,
            today: model.snapshot.today,
            selection: model.summarizeSelection,
            selectedDayRunning: model.summaryCoverageDayIsRunning
        )
    }

    private var sourceSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("对话来源", symbol: "bubble.left.and.bubble.right", trailing: AnyView(
                HStack(spacing: DS.Space.sm) {
                    if model.summarizeSelection != model.defaultSources {
                        Button("恢复默认") { model.summarizeSelection = model.defaultSources }
                    }
                    Button(allSelected ? "清空" : "全选") {
                        model.setAllSources(selected: !allSelected)
                    }
                }
                .buttonStyle(.pressable)
            ))

            LazyVGrid(columns: [GridItem(.adaptive(minimum: 180), spacing: DS.Space.sm)], spacing: DS.Space.sm) {
                ForEach(AgentSource.allCases) { source in
                    SourceChip(
                        source: source,
                        selected: model.summarizeSelection.contains(source),
                        coverage: model.summaryCoverage,
                        day: selectedDay,
                        onToggle: { model.toggleSummarySource(source) },
                        onOpen: { note in model.openNote(note) }
                    )
                }
            }

            missingSourcesRow

            if case let .loaded(coverage) = model.summaryCoverage, !coverage.customNotes.isEmpty {
                customSourcesRow(coverage)
            }
        }
    }

    @ViewBuilder
    private func customSourcesRow(_ coverage: SummaryDayCoverage) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            Text("自定义来源（\(coverage.customNotes.count)）")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 180), spacing: DS.Space.sm)], spacing: DS.Space.sm) {
                ForEach(coverage.sortedCustomNotes) { item in
                    CustomSourceChip(name: item.name, note: item.note, day: selectedDay) { note in
                        model.openNote(note)
                    }
                }
            }
        }
    }

    private var missingSourcesRow: some View {
        let load = model.summaryCoverage
        let running = model.summaryCoverageDayIsRunning
        let candidates = model.missingSourceCandidates
        let onlyDefaults = model.missingSourcesOnlyDefaults
        let missing = model.missingSummarySources(for: load)
        let title = SummaryCoverageRules.missingButtonTitle(missingCount: missing.count)
        let reason = SummaryCoverageRules.missingButtonDisabledReason(
            load: load,
            selectedDayRunning: running,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        )
        let help = SummaryCoverageRules.missingButtonHelp(
            load: load,
            selectedDayRunning: running,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        )
        let runReason = SummaryCoverageRules.missingRunButtonDisabledReason(
            load: load,
            selectedDayRunning: running,
            anyRunning: model.isRunning,
            hasBinary: model.binaryURL != nil,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        )
        let runHelp = SummaryCoverageRules.missingRunButtonHelp(
            load: load,
            selectedDayRunning: running,
            anyRunning: model.isRunning,
            hasBinary: model.binaryURL != nil,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        )
        let caption = running
            ? SummaryCoverageRules.runningNotice
            : (reason ?? "只替换当前勾选，不会自动运行；核对后按「运行全部」或单步「运行」。")
        let scopeCaption = SummaryCoverageRules.missingScopeCaption(
            defaultSources: model.orderedDefaults,
            onlyDefaults: onlyDefaults
        )
        return VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                Button(title) {
                    _ = model.applyMissingSummarySources()
                }
                .buttonStyle(.pressable)
                .disabled(reason != nil)
                .help(help)
                .accessibilityLabel(title)
                .accessibilityHint(help)

                Button(SummaryCoverageRules.missingRunButtonTitle) {
                    pendingMissingRunSources = missing
                    confirmingMissingRun = true
                }
                .buttonStyle(.pressable)
                .disabled(runReason != nil)
                .help(runHelp)
                .accessibilityLabel(SummaryCoverageRules.missingRunButtonTitle)
                .accessibilityHint(runHelp)

                Toggle(SummaryCoverageRules.defaultOnlyToggleTitle, isOn: $model.missingSourcesOnlyDefaults)
                    .toggleStyle(.checkbox)
                    .font(DS.Typo.caption)
                    .help("开启后「只选缺失来源」只以默认来源为候选；关闭时使用全部四个内置来源")
            }

            Text(caption)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .help(running ? SummaryCoverageRules.runningNotice : help)
                .accessibilityLabel(caption)

            Text(scopeCaption)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(scopeCaption)
        }
        .alert("只选缺失并运行？", isPresented: $confirmingMissingRun) {
            Button("取消", role: .cancel) { confirmingMissingRun = false }
            Button("只选缺失并运行") {
                confirmingMissingRun = false
                _ = model.applyMissingSummarySourcesAndRun()
            }
        } message: {
            Text(SummaryCoverageRules.missingRunConfirmationMessage(missing: pendingMissingRunSources))
        }
    }

    private var allSelected: Bool {
        model.summarizeSelection.count == AgentSource.allCases.count
    }

    // MARK: - 流水线

    private var pipelineCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader("运行步骤", symbol: "arrow.triangle.branch")

            VStack(spacing: 0) {
                ForEach(Array(PipelineStep.allCases.enumerated()), id: \.element.id) { offset, step in
                    StepRow(step: step)
                    if offset < PipelineStep.allCases.count - 1 {
                        Divider().padding(.leading, 50).opacity(0.4)
                    }
                }
            }
            .cardSurface(padding: DS.Space.xs)
        }
    }

    private var actionBar: some View {
        VStack(spacing: 0) {
            Divider()
            HStack(spacing: DS.Space.md) {
                actionStatus
                Spacer(minLength: 0)

                if model.isRunning {
                    Button {
                        model.cancel()
                    } label: {
                        Label(model.isCancelling ? "中断中…" : "中断", systemImage: "stop.fill")
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.isCancelling)
                }

                Button {
                    model.runPipeline(PipelineStep.allCases)
                } label: {
                    Label("运行全部", systemImage: "play.fill")
                        .fixedSize()
                }
                .buttonStyle(.pressableProminent)
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(model.isRunning || model.binaryURL == nil || model.summarizeSelection.isEmpty)
                .help("依次运行总结、汇总和 Wiki 编译（⌘↩）")
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.md)
            // 和上面的卡片列同宽同位置，否则底栏内容会跑得比卡片更靠右。
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .background(.regularMaterial)
    }

    private var actionStatus: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            if model.isRunning {
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.mini)
                    Text(model.runningTask ?? "正在运行")
                        .font(DS.Typo.rowTitle)
                        .lineLimit(1)
                    if let queue = model.queueStatus {
                        Text("命令 \(queue.done)/\(queue.total)")
                            .monospacedDigit()
                            .fixedSize()
                    }
                }
            } else if model.binaryURL == nil {
                Button {
                    model.section = .cli
                } label: {
                    Label("未安装 sift · 前往安装", systemImage: "arrow.down.circle")
                }
                .buttonStyle(.pressable)
            } else if model.summarizeSelection.isEmpty {
                Label("选一个或多个来源后运行全部", systemImage: "info.circle")
            } else {
                HStack(spacing: DS.Space.sm) {
                    Label("\(selectedDay) · \(model.summarizeSelection.count) 个来源", systemImage: "calendar")
                    if let exit = model.lastExit {
                        StatusDot(color: exit == 0 ? DS.StatusColor.ok : DS.StatusColor.fail, size: 6)
                            .accessibilityHidden(true)
                        Text(exit == 0 ? "上次任务成功" : "上次退出码 \(exit)")
                    }
                }
                .monospacedDigit()
            }
        }
        .font(DS.Typo.caption)
        .foregroundStyle(.secondary)
        .lineLimit(1)
        .animation(DS.Motion.state(reduceMotion), value: model.lastExit)
    }

    // MARK: - 摄入原文

    private var ingestCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader("摄入原文", symbol: "tray.and.arrow.down", trailing: AnyView(
                Button("刷新预览") {
                    model.refreshIngestPreview()
                }
                .buttonStyle(.pressable)
                .disabled(model.binaryURL == nil || model.ingestPreviewState == .loading)
            ))

            ingestContent

            if model.binaryURL != nil, model.ingestPreview != nil {
                ingestActionRow
            }

            ingestToggle

            if let result = model.ingestResult {
                ingestResultSection(result)
            }
        }
        .cardSurface()
        .animation(DS.Motion.state(reduceMotion), value: model.ingestPreviewState)
    }

    @ViewBuilder
    private var ingestContent: some View {
        if model.binaryURL == nil {
            Button {
                model.section = .cli
            } label: {
                Label("未安装 sift · 前往安装", systemImage: "arrow.down.circle")
            }
            .buttonStyle(.pressable)
        } else {
            switch model.ingestPreviewState {
            case .idle:
                EmptyState(
                    title: "还没有预览",
                    detail: "点「刷新预览」只读扫描 raw/ 下待摄入的 Markdown（不调模型、不写盘）。"
                )
            case .loading:
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.small)
                    Text("正在扫描 raw/ 原文…")
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                }
                .padding(.vertical, DS.Space.md)
            case .empty:
                EmptyState(title: IngestCLI.emptyTitle, detail: IngestCLI.emptyDetail)
            case let .failed(message):
                HStack(alignment: .top, spacing: DS.Space.sm) {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .foregroundStyle(DS.StatusColor.warn)
                    Text(message)
                        .font(DS.Typo.body)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                .padding(.vertical, DS.Space.xs)
            case .loaded:
                if let response = model.ingestPreview {
                    ingestLoadedPreview(response)
                }
            }
        }
    }

    private func ingestLoadedPreview(_ response: IngestResponse) -> some View {
        let selectionEnabled = model.supportsIngestSelection
        let visible = IngestCLI.visibleItems(in: response)
        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            Text(model.ingestSummaryText)
                .font(DS.Typo.rowTitle)
                .fixedSize(horizontal: false, vertical: true)

            if selectionEnabled, model.ingestPendingCount > 0 {
                ingestSelectionControls
            }

            if let notice = model.ingestSelectionNotice {
                Text(notice)
                    .font(DS.Typo.caption)
                    .foregroundStyle(selectionEnabled ? DS.StatusColor.warn : Color.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(notice)
            }

            VStack(spacing: 0) {
                ForEach(Array(visible.enumerated()), id: \.offset) { offset, item in
                    VStack(alignment: .leading, spacing: DS.Space.xxs) {
                        HStack(spacing: DS.Space.sm) {
                            if selectionEnabled {
                                ingestSelectionControl(item)
                            }
                            if item.isFailed {
                                ingestBadge(label: "失败", color: DS.StatusColor.fail)
                            } else {
                                ingestBadge(label: item.status.label, color: ingestBadgeColor(item.status))
                            }
                            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                                Text(item.title)
                                    .font(DS.Typo.rowTitle)
                                    .lineLimit(1)
                                    .help(item.title)
                                Text(item.source)
                                    .font(DS.Typo.mono)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                                    .truncationMode(.middle)
                                    .help(item.source)
                            }
                            Spacer(minLength: 0)
                        }
                        .hoverRow()
                        if item.isFailed {
                            Text(IngestCLI.clipSingleLine(item.failureMessage))
                                .font(DS.Typo.caption)
                                .foregroundStyle(DS.StatusColor.fail)
                                .lineLimit(1)
                                .help(item.failureMessage)
                                .padding(.leading, selectionEnabled ? 26 : 0)
                                .padding(.bottom, DS.Space.xxs)
                        }
                    }
                    if offset < visible.count - 1 {
                        Divider().padding(.leading, DS.Space.sm).opacity(0.35)
                    }
                }
            }
            .cardSurface(padding: DS.Space.xs)

            if let hiddenNotice = model.ingestHiddenNotice {
                Text(hiddenNotice)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var ingestSelectionControls: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Space.sm) {
                ingestSelectionButtons
                Spacer(minLength: 0)
            }
            ingestSelectionButtons
        }
    }

    private var ingestSelectionButtons: some View {
        HStack(spacing: DS.Space.sm) {
            Button("全选待摄入") { model.selectAllIngest() }
                .buttonStyle(.pressable)
                .disabled(model.ingestSelectsAllPending)
                .accessibilityLabel("全选待摄入")
                .help("选中全部 \(model.ingestPendingCount) 篇待摄入原文（含未显示项）")
            Button("清空") { model.clearIngestSelection() }
                .buttonStyle(.pressable)
                .disabled(model.ingestSelectedCount == 0)
                .accessibilityLabel("清空")
                .help("清空当前按篇选择")
            Button("仅选新增") { model.selectOnlyNewIngest() }
                .buttonStyle(.pressable)
                .disabled(model.ingestNewCount == 0)
                .accessibilityLabel("仅选新增")
                .help("只选中状态为新增的 \(model.ingestNewCount) 篇原文")
        }
    }

    @ViewBuilder
    private func ingestSelectionControl(_ item: IngestItem) -> some View {
        if item.isFailed {
            Image(systemName: "square")
                .foregroundStyle(.tertiary)
                .frame(width: 18, height: 18)
                .accessibilityLabel("\(item.title)，\(item.source)，读取失败，不参与勾选，不会调用模型")
                .help("该篇读取失败，不参与勾选，不会调用模型")
        } else if item.status.isPending, let path = item.path {
            let selected = model.ingestSelectedPaths.contains(path)
            Button {
                model.toggleIngestSelection(item)
            } label: {
                Image(systemName: selected ? "checkmark.square.fill" : "square")
                    .foregroundStyle(selected ? Color.accentColor : Color.secondary)
                    .frame(width: 18, height: 18)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("选择原文：\(item.title)，\(item.source)")
            .accessibilityValue(selected ? "已选中" : "未选中")
            .accessibilityAddTraits(selected ? .isSelected : [])
            .help(selected ? "取消选择 \(item.source)" : "选择 \(item.source)")
        } else {
            Image(systemName: "square")
                .foregroundStyle(.tertiary)
                .frame(width: 18, height: 18)
                .accessibilityLabel("\(item.title)，\(item.source)，\(item.status.label)，不参与摄入，不会调用模型")
                .help("\(item.status.label)项不参与摄入，不会调用模型")
        }
    }

    private var ingestActionRow: some View {
        HStack(spacing: DS.Space.sm) {
            Button(model.ingestPrimaryTitle) {
                model.requestIngestConfirmation()
            }
            .buttonStyle(.pressableProminent)
            .disabled(!model.canRunIngest)
            .help(model.canRunIngest ? model.ingestPrimaryHelp : model.ingestPrimaryTitle)

            if model.isRunning {
                Text("当前有任务在运行，结束后再摄入")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
    }

    private var ingestConfirmationMessage: String {
        let base = """
        将逐篇调用模型，耗时并消耗额度。
        raw/ 原文只读，不会被修改、移动或删除。
        写入前会备份已有页面，并在发现手工改动时跳过该篇。
        中断影响：可能留下已写入的页面而本批 state 未推进，重跑会再次处理这些原文，不承诺回滚。
        """
        guard let selection = model.ingestConfirmationSelectionText else { return base }
        return selection + "\n" + base
    }

    private var ingestToggle: some View {
        VStack(alignment: .leading, spacing: DS.Space.xxs) {
            Toggle("运行全部时包含原文摄入", isOn: $model.includeIngestInPipeline)
                .font(DS.Typo.rowTitle)
            Text("默认关闭。开启后「运行全部」在总结 → 汇总 → 编译之后追加 sift ingest --json；上游全部为空或失败时仍按现有规则跳过后续（含摄入），可在本卡片单独运行摄入。")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func ingestBadgeColor(_ status: IngestStatus) -> Color {
        switch status {
        case .new: return .accentColor
        case .changed: return DS.StatusColor.warn
        case .unchanged, .unknown: return .secondary
        case .failed: return DS.StatusColor.fail
        }
    }

    private func ingestBadge(label: String, color: Color) -> some View {
        Text(label)
            .font(.system(size: 10.5, weight: .semibold))
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(color.opacity(0.14), in: Capsule())
            .foregroundStyle(color)
            .fixedSize()
    }

    private func ingestResultSection(_ result: IngestResponse) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            Divider().opacity(0.55)
            HStack(spacing: DS.Space.sm) {
                Text("上次摄入结果")
                    .font(DS.Typo.rowTitle)
                if result.failureCount > 0 {
                    ingestBadge(label: "\(result.failureCount) 篇失败", color: DS.StatusColor.fail)
                }
                Spacer(minLength: 0)
            }
            VStack(spacing: 0) {
                ForEach(Array(result.items.enumerated()), id: \.offset) { offset, item in
                    ingestResultRow(item, root: result.root)
                    if offset < result.items.count - 1 {
                        Divider().padding(.leading, DS.Space.sm).opacity(0.35)
                    }
                }
            }
            .cardSurface(padding: DS.Space.xs)
            if let notice = model.ingestOpenNotice {
                Text(notice)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func ingestResultRow(_ item: IngestItem, root: String) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                if item.isFailed {
                    ingestBadge(label: "失败", color: DS.StatusColor.fail)
                } else {
                    ingestBadge(label: item.status.label, color: ingestBadgeColor(item.status))
                }
                VStack(alignment: .leading, spacing: DS.Space.xxs) {
                    Text(item.title)
                        .font(DS.Typo.rowTitle)
                        .lineLimit(1)
                    Text(item.source)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                Spacer(minLength: 0)
            }
            if item.isFailed {
                Text(IngestCLI.clipSingleLine(item.failureMessage))
                    .font(DS.Typo.caption)
                    .foregroundStyle(DS.StatusColor.fail)
                    .lineLimit(1)
                    .help(item.failureMessage)
            } else if item.pages.isEmpty, !item.log.isEmpty {
                Text(IngestCLI.clipSingleLine(item.log))
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if !item.pages.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: DS.Space.xs) {
                        ForEach(item.pages, id: \.self) { path in
                            Button {
                                model.openIngestPage(path)
                            } label: {
                                Label(IngestCLI.displayPath(path, root: root), systemImage: "doc.text")
                                    .font(DS.Typo.caption)
                                    .lineLimit(1)
                            }
                            .buttonStyle(.pressable)
                            .contextMenu {
                                Button("打开") { model.openIngestPage(path) }
                                Button("在 Finder 中显示") { model.revealIngestPage(path) }
                            }
                            .help(path)
                        }
                    }
                }
            }
        }
        .hoverRow()
    }

    // MARK: - 等价命令

    private var plannedCommands: some View {
        HStack(alignment: .top, spacing: DS.Space.sm) {
            DisclosureGroup {
                Text(plannedText)
                    .font(DS.Typo.mono)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.top, DS.Space.sm)
            } label: {
                Text("查看待执行命令")
                    .font(DS.Typo.rowTitle)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            Button {
                model.section = .activity
            } label: {
                Label("打开活动页", systemImage: "bolt.horizontal")
                    .fixedSize()
            }
            .buttonStyle(.pressable)
        }
    }

    private var plannedText: String {
        model.plannedText(for: model.summarizeDate)
    }
}

// MARK: - 组件

/// 翻月只改变浏览位置。点选日期时才修改任务。
private struct SummaryCalendar: View {
    @EnvironmentObject private var model: AppModel
    let selection: Date
    let session: UUID
    let select: (Date) -> Void
    @State private var monthOffset = 0
    @State private var hovered: Date?
    @State private var monthLoads: [String: SummaryCoverageLoad] = [:]

    private static let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        return calendar
    }()

    private static func monthKey(_ date: Date) -> String {
        let calendar = Self.calendar
        return String(
            format: "%04d-%02d",
            calendar.component(.year, from: date),
            calendar.component(.month, from: date)
        )
    }

    var body: some View {
        let calendar = Self.calendar
        let month = calendar.date(byAdding: .month, value: monthOffset, to: selection) ?? selection
        let first = calendar.dateInterval(of: .month, for: month)?.start ?? month
        let leading = calendar.component(.weekday, from: first) - 1
        let today = Date()
        let year = calendar.component(.year, from: month)
        let monthNumber = calendar.component(.month, from: month)
        let taskKey = "\(session.uuidString)-\(Self.monthKey(month))"
        VStack(spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                Text(verbatim: "\(year)年\(monthNumber)月")
                    .font(DS.Typo.display(21))
                Spacer()
                Button("今天") { select(today) }
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(.tint)
                monthArrow(-1)
                monthArrow(1)
            }
            .padding(.leading, DS.Space.md)
            Grid(horizontalSpacing: 0, verticalSpacing: 2) {
                GridRow {
                    ForEach(["日", "一", "二", "三", "四", "五", "六"], id: \.self) { weekday in
                        Text(weekday).font(.system(size: 14, weight: .medium))
                            .foregroundStyle(.secondary).frame(height: 30)
                    }
                }
                ForEach(0..<6, id: \.self) { row in
                    GridRow {
                        ForEach(0..<7, id: \.self) { column in
                            let index = row * 7 + column - leading
                            let date = SiftDate.offset(index, from: first)
                            dayButton(date, month: month, today: today)
                        }
                    }
                }
            }
        }
        .buttonStyle(.plain)
        .frame(width: 7 * 46)
        .padding(DS.Space.lg)
        .fixedSize()
        .task(id: taskKey) {
            // 打开 / 翻月按显示月批量只读扫描；旧月份响应丢弃。
            monthLoads = [:]
            let days = SummaryCoverageRules.daysInMonth(year: year, month: monthNumber)
            let loads = await model.refreshSummaryMonthLoads(days: days)
            guard !Task.isCancelled else { return }
            let currentMonth = calendar.date(byAdding: .month, value: monthOffset, to: selection) ?? selection
            guard Self.monthKey(currentMonth) == Self.monthKey(month) else { return }
            monthLoads = loads
        }
    }

    private func monthArrow(_ offset: Int) -> some View {
        let title = offset < 0 ? "上个月" : "下个月"
        return Button { monthOffset += offset } label: {
            Label(title, systemImage: offset < 0 ? "chevron.left" : "chevron.right")
                .labelStyle(.iconOnly)
                .font(.system(size: 16, weight: .semibold))
                .frame(width: 36, height: 36)
                .contentShape(Rectangle())
        }
        .help(title)
    }

    private func dayButton(_ date: Date, month: Date, today: Date) -> some View {
        let calendar = Self.calendar
        let selected = calendar.isDate(date, inSameDayAs: selection)
        let current = calendar.isDate(date, inSameDayAs: today)
        let inMonth = calendar.isDate(date, equalTo: month, toGranularity: .month)
        let day = calendar.component(.day, from: date)
        let dayKey = SiftDate.day(for: date)
        let load = inMonth ? (monthLoads[dayKey] ?? .loading) : .loading
        let marker = inMonth ? SummaryCoverageRules.calendarMarker(for: load) : .none
        let help = inMonth ? SummaryCoverageRules.calendarHelp(day: dayKey, load: load) : nil
        let markerColor: Color = marker == .complete ? Color.accentColor : DS.StatusColor.warn
        let markerSize: CGFloat = marker == .complete ? 5 : 4
        return Button { select(date) } label: {
            VStack(spacing: 1) {
                Text(String(day))
                    .font(.system(size: 17, weight: selected || current ? .bold : .medium))
                    .monospacedDigit()
                    .foregroundStyle(selected ? Color.white : current ? Color.accentColor : Color.primary)
                Circle()
                    .fill(selected ? Color.white : markerColor)
                    .frame(width: markerSize, height: markerSize)
                    .opacity(marker == .none ? 0 : 1)
                    .accessibilityHidden(true)
            }
            .opacity(inMonth || selected || current ? 1 : 0.42)
            .frame(width: 38, height: 38)
            .background(selected ? Color.accentColor : Color.primary.opacity(hovered == date ? 0.09 : 0), in: Circle())
            .frame(width: 46, height: 42)
            .contentShape(Rectangle())
        }
        .onHover { inside in
            if inside { hovered = date } else if hovered == date { hovered = nil }
        }
        .help(help ?? "")
        .accessibilityLabel(SummaryCoverageRules.calendarAccessibilityLabel(day: dayKey, load: load))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct SourceChip: View {
    let source: AgentSource
    let selected: Bool
    let coverage: SummaryCoverageLoad?
    let day: String
    let onToggle: () -> Void
    let onOpen: (NoteInfo) -> Void

    @State private var hovering = false
    @State private var characterCount: Int?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// 兼容设置页等只需要勾选状态的调用点（不显示覆盖状态与打开按钮）。
    init(source: AgentSource, selected: Bool, action: @escaping () -> Void) {
        self.init(
            source: source,
            selected: selected,
            coverage: nil,
            day: "",
            onToggle: action,
            onOpen: { _ in }
        )
    }

    init(
        source: AgentSource,
        selected: Bool,
        coverage: SummaryCoverageLoad?,
        day: String,
        onToggle: @escaping () -> Void,
        onOpen: @escaping (NoteInfo) -> Void
    ) {
        self.source = source
        self.selected = selected
        self.coverage = coverage
        self.day = day
        self.onToggle = onToggle
        self.onOpen = onOpen
    }

    private var note: NoteInfo? { coverage?.note(for: source) }
    private var statusText: String? {
        coverage.map { SummaryCoverageRules.statusText(for: $0, source: source) }
    }
    private var metaText: String? {
        note.map { SummaryCoverageRules.noteMetaText(for: $0, characterCount: characterCount) }
    }
    private var metaTaskKey: String {
        "\(note?.url.path ?? "")|\(note?.modified.timeIntervalSince1970 ?? 0)|\(note?.bytes ?? 0)"
    }

    private var statusSymbol: String {
        guard let coverage else { return "" }
        switch coverage {
        case .loading:
            return "clock"
        case .unavailable:
            return "exclamationmark.triangle"
        case .loaded:
            return note != nil ? "doc.text.fill" : "doc"
        }
    }

    private var statusColor: Color {
        guard let coverage else { return .secondary }
        switch coverage {
        case .loading, .unavailable:
            return .secondary
        case .loaded:
            return note != nil ? Color.accentColor : .secondary
        }
    }

    private var selectionAccessibilityLabel: String {
        let parts = [source.title, statusText, metaText].compactMap { $0 }
        return parts.joined(separator: "，")
    }

    private var selectionHelp: String {
        var text = source.title
        if let statusText { text += "：\(statusText)" }
        if let metaText { text += "；\(metaText)" }
        return text + "；点击切换勾选，不会运行"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.xs) {
                // 选择按钮与打开按钮是并列的独立可点击目标，避免按钮嵌套。
                Button(action: onToggle) {
                    HStack(spacing: DS.Space.sm) {
                        Image(systemName: source.symbol)
                            .foregroundStyle(selected ? Color.accentColor : .secondary)
                            .frame(width: 15)
                        Text(source.title)
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Spacer(minLength: 0)
                        Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                            .foregroundStyle(selected ? Color.accentColor : .secondary)
                            .accessibilityHidden(true)
                    }
                    .font(DS.Typo.rowTitle)
                    .frame(minHeight: 24)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(selectionHelp)
                .accessibilityLabel(selectionAccessibilityLabel)
                .accessibilityValue(selected ? "已选" : "未选")
                .accessibilityAddTraits(selected ? .isSelected : [])

                if let note {
                    Button { onOpen(note) } label: {
                        Image(systemName: "arrow.up.right.square")
                            .font(.system(size: 12, weight: .semibold))
                            .frame(width: 24, height: 24)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(Color.accentColor)
                    .help("\(SummaryCoverageRules.openButtonTitle)：\(note.url.path)" + (metaText.map { "\n\($0)" } ?? ""))
                    .accessibilityLabel(SummaryCoverageRules.openAccessibilityLabel(source: source, day: day))
                    .accessibilityHint(note.url.path)
                }
            }

            if let statusText {
                HStack(spacing: DS.Space.xs) {
                    Image(systemName: statusSymbol)
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(statusColor)
                    Text(statusText)
                        .font(DS.Typo.caption)
                        .foregroundStyle(statusColor)
                        .lineLimit(1)
                }
                .accessibilityHidden(true)
            }

            if let metaText {
                Text(metaText)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(metaText)
                    .accessibilityHidden(true)
            }
        }
        .padding(.horizontal, DS.Space.sm)
        .padding(.vertical, DS.Space.xs)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.control)
                .fill(selected ? Color.accentColor.opacity(0.13) : Color.primary.opacity(hovering ? 0.08 : 0.04))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.control)
                .strokeBorder(selected ? Color.accentColor.opacity(0.55) : Color.primary.opacity(0.08))
                .allowsHitTesting(false)
        }
        .onHover { hovering = $0 }
        .animation(DS.Motion.state(reduceMotion), value: selected)
        .animation(DS.Motion.state(reduceMotion), value: statusText)
        .task(id: metaTaskKey) {
            guard let note else {
                characterCount = nil
                return
            }
            characterCount = nil
            let url = note.url
            let count = await Task.detached(priority: .utility) {
                SummaryCoverageRules.noteCharacterCount(at: url)
            }.value
            guard !Task.isCancelled else { return }
            characterCount = count
        }
    }
}

/// 自定义来源芯片：非可总结来源，仅展示已有笔记并提供独立打开入口。
struct CustomSourceChip: View {
    let name: String
    let note: NoteInfo
    let day: String
    let onOpen: (NoteInfo) -> Void

    @State private var hovering = false
    @State private var characterCount: Int?

    private var metaText: String {
        SummaryCoverageRules.noteMetaText(for: note, characterCount: characterCount)
    }

    private var metaTaskKey: String {
        "\(note.url.path)|\(note.modified.timeIntervalSince1970)|\(note.bytes)"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.xs) {
                Image(systemName: "doc.text")
                    .foregroundStyle(.secondary)
                    .frame(width: 15)
                Text(name)
                    .font(DS.Typo.rowTitle)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(name)
                Spacer(minLength: 0)
                Button { onOpen(note) } label: {
                    Image(systemName: "arrow.up.right.square")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(width: 24, height: 24)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(Color.accentColor)
                .help("\(SummaryCoverageRules.openButtonTitle)：\(note.url.path)\n\(metaText)")
                .accessibilityLabel(SummaryCoverageRules.customOpenAccessibilityLabel(name: name, day: day))
                .accessibilityHint(note.url.path)
            }

            HStack(spacing: DS.Space.xs) {
                Image(systemName: "doc.text.fill")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(Color.accentColor)
                Text(SummaryCoverageRules.statusHasNote)
                    .font(DS.Typo.caption)
                    .foregroundStyle(Color.accentColor)
                    .lineLimit(1)
            }
            .accessibilityHidden(true)

            Text(metaText)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
                .help(metaText)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, DS.Space.sm)
        .padding(.vertical, DS.Space.xs)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.control)
                .fill(Color.primary.opacity(hovering ? 0.08 : 0.04))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.control)
                .strokeBorder(Color.primary.opacity(0.08))
                .allowsHitTesting(false)
        }
        .onHover { hovering = $0 }
        .help("\(name)：\(SummaryCoverageRules.statusHasNote)；\(note.url.path)")
        .accessibilityLabel(SummaryCoverageRules.customSourceAccessibilityLabel(name: name, day: day))
        .task(id: metaTaskKey) {
            characterCount = nil
            let url = note.url
            let count = await Task.detached(priority: .utility) {
                SummaryCoverageRules.noteCharacterCount(at: url)
            }.value
            guard !Task.isCancelled else { return }
            characterCount = count
        }
    }
}

/// 单步：说清这一步做什么、写到哪里，右侧单独「运行」。
private struct StepRow: View {
    @EnvironmentObject private var model: AppModel
    let step: PipelineStep

    var body: some View {
        HStack(spacing: DS.Space.md) {
            Image(systemName: step.symbol)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(Color.accentColor)
                .frame(width: 30, height: 30)
                .background(Color.accentColor.opacity(0.10), in: RoundedRectangle(cornerRadius: DS.Radius.control))
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                Text("\(step.index). \(step.title)")
                    .font(DS.Typo.rowTitle)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: DS.Space.sm)

            Button("运行") {
                model.runPipeline([step])
            }
            .buttonStyle(.pressable)
            .disabled(model.isRunning || model.binaryURL == nil || !enabledNow)
            .accessibilityLabel("运行\(step.title)")
            .help("只运行\(step.title)")
        }
        .hoverRow()
    }

    private var enabledNow: Bool {
        step == .summarize ? !model.summarizeSelection.isEmpty : true
    }

    private var detail: String {
        switch step {
        case .summarize:
            let count = model.summarizeSelection.count
            return count == 0
                ? "还没选来源"
                : "\(count) 个来源，依次跑 → \(step.writesTo)"
        default:
            return "\(step.command) → \(step.writesTo)"
        }
    }
}
