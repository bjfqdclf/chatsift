import SwiftUI

struct SummarizeView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var showingCalendar = false
    @State private var calendarSession = UUID()
    @State private var showingStatusInfo = false
    @State private var hoveringDate = false
    @State private var confirmingMissingRun = false
    @State private var pendingMissingRunSources: [AgentSource] = []
    @State private var ingestExpanded = false
    @State private var commandsExpanded = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                workspaceCard
                pipelineCard
                ingestCard
                footerUtilities
            }
            .padding(DS.Space.xl)
            // 和总览 / CLI / 集成页一致：限宽但居中，再撑满让 ScrollView 铺满窗口。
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
        .onChange(of: model.ingestResult != nil) { _, hasResult in
            if hasResult {
                withAnimation(DS.Motion.state(reduceMotion)) {
                    ingestExpanded = true
                }
            }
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
        .alert("只选缺失并运行？", isPresented: $confirmingMissingRun) {
            Button("取消", role: .cancel) { confirmingMissingRun = false }
            Button("只选缺失并运行") {
                confirmingMissingRun = false
                _ = model.applyMissingSummarySourcesAndRun()
            }
        } message: {
            Text(SummaryCoverageRules.missingRunConfirmationMessage(missing: pendingMissingRunSources))
        }
        .onChange(of: model.showsGuide) { _, shown in
            // 指引浮层打开时收掉浮层，别让它浮在指引上面。
            if shown {
                showingCalendar = false
                showingStatusInfo = false
            }
        }
    }

    // MARK: - 主工作区：日期与来源

    private var workspaceCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            dateToolbar
            Divider().opacity(0.45)
            sourceSection
        }
        .cardSurface()
    }

    private var dateToolbar: some View {
        HStack(spacing: DS.Space.sm) {
            // 日期切换组
            HStack(spacing: DS.Space.xs) {
                dayArrow(-1)
                Button {
                    calendarSession = UUID()
                    showingCalendar = true
                } label: {
                    HStack(spacing: DS.Space.sm) {
                        Image(systemName: "calendar")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(.tint)
                        Text(selectedDay.replacingOccurrences(of: "-", with: "/"))
                            .font(DS.Typo.display(18))
                            .monospacedDigit()
                        Image(systemName: "chevron.down")
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(.secondary)
                    }
                    .padding(.horizontal, DS.Space.md)
                    .frame(height: 34)
                    .background(
                        Color.accentColor.opacity(hoveringDate ? 0.14 : 0.08),
                        in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    )
                    .overlay {
                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                            .strokeBorder(Color.accentColor.opacity(hoveringDate ? 0.35 : 0.16))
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
            }

            HStack(spacing: DS.Space.xs) {
                Button("昨天") { model.summarizeDate = SiftDate.offset(-1) }
                    .buttonStyle(.pressable)
                    .disabled(selectedDay == SiftDate.day(for: SiftDate.offset(-1)))
                Button("今天") { model.summarizeDate = Date() }
                    .buttonStyle(.pressable)
                    .disabled(selectedDay == SiftDate.today)
            }

            Spacer(minLength: DS.Space.sm)

            // 覆盖状态摘要胶囊 + 详情提示 + 刷新按钮
            HStack(spacing: DS.Space.xs) {
                coverageSummaryPill

                Button {
                    showingStatusInfo.toggle()
                } label: {
                    Image(systemName: "info.circle")
                        .font(.system(size: 13))
                        .foregroundStyle(.secondary)
                        .frame(width: 26, height: 26)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(dayStatus)
                .accessibilityLabel("查看当日覆盖与写入说明")
                .popover(isPresented: $showingStatusInfo, arrowEdge: .bottom) {
                    VStack(alignment: .leading, spacing: DS.Space.sm) {
                        Text("当日覆盖与写入说明")
                            .font(DS.Typo.rowTitle)
                        Text(dayStatus)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(SummaryCoverageRules.autoRefreshCaption)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                    }
                    .padding(DS.Space.md)
                    .frame(width: 300, alignment: .leading)
                }

                Button {
                    model.reloadSummaryCoverage()
                } label: {
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 12, weight: .medium))
                        .frame(width: 14, height: 14)
                }
                .buttonStyle(.pressable)
                .help(SummaryCoverageRules.refreshButtonHelp)
                .accessibilityLabel(SummaryCoverageRules.refreshButtonTitle)
                .accessibilityHint(SummaryCoverageRules.refreshButtonHelp)
            }
        }
    }

    private var coverageSummaryPill: some View {
        let total = AgentSource.allCases.count
        return HStack(spacing: 6) {
            if model.summaryCoverageDayIsRunning {
                ProgressView().controlSize(.mini)
                Text("运行中")
                    .foregroundStyle(.secondary)
            } else {
                switch model.summaryCoverage {
                case .loading:
                    ProgressView().controlSize(.mini)
                    Text("检查中")
                        .foregroundStyle(.secondary)
                case .unavailable:
                    StatusDot(color: DS.StatusColor.warn, size: 6)
                    Text("无法检查")
                        .foregroundStyle(.secondary)
                case let .loaded(coverage):
                    let covered = coverage.coveredCount
                    let isComplete = covered == total
                    StatusDot(
                        color: isComplete ? DS.StatusColor.ok : (covered > 0 ? Color.accentColor : DS.StatusColor.idle),
                        size: 6
                    )
                    Text(isComplete ? "已齐全 \(covered)/\(total)" : "已有 \(covered)/\(total)")
                        .monospacedDigit()
                        .foregroundStyle(covered > 0 ? .primary : .secondary)
                }
            }
        }
        .font(DS.Typo.caption)
        .padding(.horizontal, 9)
        .frame(height: 26)
        .background(Color.primary.opacity(0.05), in: Capsule())
        .help(dayStatus)
    }

    private func dayArrow(_ offset: Int) -> some View {
        let title = offset < 0 ? String(localized: "前一天", bundle: AppLanguage.currentBundle) : String(localized: "后一天", bundle: AppLanguage.currentBundle)
        return Button {
            model.summarizeDate = SiftDate.offset(offset, from: model.summarizeDate)
        } label: {
            Label(title, systemImage: offset < 0 ? "chevron.left" : "chevron.right")
                .labelStyle(.iconOnly)
                .frame(width: 14, height: 22)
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

    // MARK: - 对话来源

    private var sourceSection: some View {
        let load = model.summaryCoverage
        let running = model.summaryCoverageDayIsRunning
        let candidates = model.missingSourceCandidates
        let onlyDefaults = model.missingSourcesOnlyDefaults
        let missing = model.missingSummarySources(for: load)
        let missingTitle = missing.count > 0
            ? (onlyDefaults ? String(localized: "选缺失（\(missing.count)·默认）", bundle: AppLanguage.currentBundle) : String(localized: "选缺失（\(missing.count)）", bundle: AppLanguage.currentBundle))
            : String(localized: "选缺失", bundle: AppLanguage.currentBundle)
        let missingReason = SummaryCoverageRules.missingButtonDisabledReason(
            load: load,
            selectedDayRunning: running,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        )
        let missingHelp = SummaryCoverageRules.missingButtonHelp(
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
        let scopeCaption = SummaryCoverageRules.missingScopeCaption(
            defaultSources: model.orderedDefaults,
            onlyDefaults: onlyDefaults
        )

        return VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                HStack(spacing: DS.Space.sm) {
                    Image(systemName: "bubble.left.and.bubble.right")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.tint)
                    Text("对话来源")
                        .font(DS.Typo.sectionTitle)
                        .tracking(-0.1)
                    Text("已选 \(model.summarizeSelection.count)/\(AgentSource.allCases.count)")
                        .font(DS.Typo.caption)
                        .monospacedDigit()
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(Color.primary.opacity(0.055), in: Capsule())
                }

                Spacer(minLength: DS.Space.sm)

                HStack(spacing: DS.Space.xs) {
                    Button(missingTitle) {
                        _ = model.applyMissingSummarySources()
                    }
                    .buttonStyle(.pressable)
                    .disabled(missingReason != nil)
                    .help(missingHelp)
                    .accessibilityLabel(SummaryCoverageRules.missingButtonTitle(missingCount: missing.count))
                    .accessibilityHint(missingHelp)

                    if model.summarizeSelection != model.defaultSources {
                        Button("恢复默认") {
                            model.summarizeSelection = model.defaultSources
                        }
                        .buttonStyle(.pressable)
                    }

                    Button(allSelected ? "清空" : "全选") {
                        model.setAllSources(selected: !allSelected)
                    }
                    .buttonStyle(.pressable)

                    Menu {
                        Button {
                            pendingMissingRunSources = missing
                            confirmingMissingRun = true
                        } label: {
                            Label(SummaryCoverageRules.missingRunButtonTitle, systemImage: "play")
                        }
                        .disabled(runReason != nil)

                        Divider()

                        Toggle(SummaryCoverageRules.defaultOnlyToggleTitle, isOn: $model.missingSourcesOnlyDefaults)

                        Text(scopeCaption)
                    } label: {
                        Image(systemName: "ellipsis")
                            .font(.system(size: 12, weight: .semibold))
                            .frame(width: 24, height: 24)
                            .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                            .overlay {
                                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                                    .strokeBorder(Color.primary.opacity(0.06))
                            }
                    }
                    .menuStyle(.borderlessButton)
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .help("更多来源操作（补跑缺失、缺失范围设置）")
                    .accessibilityLabel("更多来源操作")
                }
            }

            LazyVGrid(
                columns: [GridItem(.adaptive(minimum: 220, maximum: .infinity), spacing: DS.Space.sm)],
                spacing: DS.Space.sm
            ) {
                ForEach(AgentSource.allCases) { source in
                    SourceChip(
                        source: source,
                        selected: model.summarizeSelection.contains(source),
                        coverage: model.summaryCoverage,
                        day: selectedDay,
                        onToggle: { model.toggleSummarySource(source) },
                        onSelectOnly: { model.summarizeSelection = [source] },
                        onOpen: { note in model.openNote(note) }
                    )
                }
            }

            if case let .loaded(coverage) = model.summaryCoverage, !coverage.customNotes.isEmpty {
                customSourcesRow(coverage)
            }

            if let exclusionCaption = SummaryExclusionNotice.caption(
                counts: model.summarizeExcludedCounts,
                excludedAll: model.summarizeExcludedAll
            ) {
                Text(exclusionCaption)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(
                        SummaryExclusionNotice.accessibilityLabel(
                            counts: model.summarizeExcludedCounts,
                            excludedAll: model.summarizeExcludedAll
                        ) ?? exclusionCaption
                    )
            }

            if let notice = model.secretWarningNotice, let caption = notice.caption() {
                Text(caption)
                    .font(DS.Typo.caption)
                    .foregroundStyle(model.secretWarningIsRedacted ? Color.secondary : DS.StatusColor.warn)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(notice.accessibilityLabel() ?? caption)
            }
        }
    }

    @ViewBuilder
    private func customSourcesRow(_ coverage: SummaryDayCoverage) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            Text("自定义来源（\(coverage.customNotes.count)）")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            LazyVGrid(
                columns: [GridItem(.adaptive(minimum: 220, maximum: .infinity), spacing: DS.Space.sm)],
                spacing: DS.Space.sm
            ) {
                ForEach(coverage.sortedCustomNotes) { item in
                    CustomSourceChip(name: item.name, note: item.note, day: selectedDay) { note in
                        model.openNote(note)
                    }
                }
            }
        }
        .padding(.top, DS.Space.xs)
    }

    private var allSelected: Bool {
        model.summarizeSelection.count == AgentSource.allCases.count
    }

    // MARK: - 流水线

    private var pipelineCard: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader(
                String(localized: "运行步骤", bundle: AppLanguage.currentBundle),
                symbol: "arrow.triangle.branch",
                trailing: model.includeIngestInPipeline ? AnyView(
                    Label("运行全部含原文摄入", systemImage: "tray.and.arrow.down")
                        .font(DS.Typo.caption)
                        .foregroundStyle(Color.accentColor)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(Color.accentColor.opacity(0.10), in: Capsule())
                ) : nil
            )

            HStack(spacing: DS.Space.xs) {
                ForEach(Array(PipelineStep.allCases.enumerated()), id: \.element.id) { offset, step in
                    PipelineStepTile(step: step)
                    if offset < PipelineStep.allCases.count - 1 {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(.tertiary)
                            .accessibilityHidden(true)
                    }
                }
            }
        }
        .cardSurface()
    }

    // MARK: - 摄入原文（可折叠次级工具）

    private var ingestCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: DS.Space.sm) {
                Button {
                    withAnimation(DS.Motion.state(reduceMotion)) {
                        ingestExpanded.toggle()
                    }
                } label: {
                    HStack(spacing: DS.Space.sm) {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(.secondary)
                            .rotationEffect(.degrees(ingestExpanded ? 90 : 0))
                            .frame(width: 14)

                        Image(systemName: "tray.and.arrow.down")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(.tint)

                        Text("摄入原文")
                            .font(DS.Typo.sectionTitle)
                            .tracking(-0.1)

                        ingestHeaderBadge

                        if model.includeIngestInPipeline {
                            Text("已加入运行全部")
                                .font(.system(size: 10.5, weight: .medium))
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color.primary.opacity(0.06), in: Capsule())
                        }

                        Spacer(minLength: DS.Space.sm)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("摄入原文，点击展开或收起")

                if ingestExpanded {
                    Button("刷新预览") {
                        model.refreshIngestPreview()
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.binaryURL == nil || model.ingestPreviewState == .loading)
                }
            }

            if ingestExpanded {
                VStack(alignment: .leading, spacing: DS.Space.md) {
                    Divider().opacity(0.45).padding(.top, DS.Space.md)

                    ingestContent

                    if model.binaryURL != nil, model.ingestPreview != nil {
                        ingestActionRow
                    }

                    ingestToggle

                    if let result = model.ingestResult {
                        ingestResultSection(result)
                    }
                }
                .transition(.opacity)
            }
        }
        .cardSurface()
        .animation(DS.Motion.state(reduceMotion), value: model.ingestPreviewState)
        .animation(DS.Motion.state(reduceMotion), value: ingestExpanded)
    }

    @ViewBuilder
    private var ingestHeaderBadge: some View {
        if model.binaryURL == nil {
            Text("未安装 sift")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
        } else {
            switch model.ingestPreviewState {
            case .idle:
                Text("raw/")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            case .loading:
                HStack(spacing: 4) {
                    ProgressView().controlSize(.mini)
                    Text("扫描中…")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                }
            case .empty:
                Text("无待摄入")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            case .failed:
                ingestBadge(label: String(localized: "扫描失败", bundle: AppLanguage.currentBundle), color: DS.StatusColor.warn)
            case .loaded:
                if model.ingestPendingCount > 0 {
                    ingestBadge(label: String(localized: "\(model.ingestPendingCount) 篇待摄入", bundle: AppLanguage.currentBundle), color: Color.accentColor)
                } else {
                    Text("全部已同步")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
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
                    title: String(localized: "还没有预览", bundle: AppLanguage.currentBundle),
                    detail: String(localized: "点「刷新预览」只读扫描 raw/ 下待摄入的 Markdown（不调模型、不写盘）。", bundle: AppLanguage.currentBundle)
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
                                ingestBadge(label: String(localized: "失败", bundle: AppLanguage.currentBundle), color: DS.StatusColor.fail)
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
        let base = String(localized: """
        将逐篇调用模型，耗时并消耗额度。
        raw/ 原文只读，不会被修改、移动或删除。
        写入前会备份已有页面，并在发现手工改动时跳过该篇。
        中断影响：可能留下已写入的页面而本批 state 未推进，重跑会再次处理这些原文，不承诺回滚。
        """, bundle: AppLanguage.currentBundle)
        guard let selection = model.ingestConfirmationSelectionText else { return base }
        return selection + "\n" + base
    }

    private var ingestToggle: some View {
        VStack(alignment: .leading, spacing: DS.Space.xxs) {
            Toggle("运行全部时包含原文摄入", isOn: $model.includeIngestInPipeline)
                .font(DS.Typo.rowTitle)
            Text("默认关闭。开启后「运行全部」在总结 → 汇总 → 编译之后追加 sift ingest --json；上游全部为空或失败时跳过后续。")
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
                    ingestBadge(label: String(localized: "\(result.failureCount) 篇失败", bundle: AppLanguage.currentBundle), color: DS.StatusColor.fail)
                }
                Spacer(minLength: 0)
            }
            if let notice = model.secretWarningNotice, let caption = notice.caption() {
                Text(caption)
                    .font(DS.Typo.caption)
                    .foregroundStyle(model.secretWarningIsRedacted ? Color.secondary : DS.StatusColor.warn)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(notice.accessibilityLabel() ?? caption)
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
                    ingestBadge(label: String(localized: "失败", bundle: AppLanguage.currentBundle), color: DS.StatusColor.fail)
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

    // MARK: - 底部工具栏与等价命令

    private var footerUtilities: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                Button {
                    withAnimation(DS.Motion.state(reduceMotion)) {
                        commandsExpanded.toggle()
                    }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 10, weight: .semibold))
                            .rotationEffect(.degrees(commandsExpanded ? 90 : 0))
                        Image(systemName: "terminal")
                            .font(.system(size: 11.5))
                        Text("待执行命令")
                            .font(DS.Typo.caption)
                    }
                    .foregroundStyle(.secondary)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)

                Spacer(minLength: 0)

                Button {
                    model.section = .activity
                } label: {
                    Label("活动记录", systemImage: "bolt.horizontal")
                        .fixedSize()
                }
                .buttonStyle(.pressable)
            }

            if commandsExpanded {
                HStack(alignment: .top, spacing: DS.Space.sm) {
                    Text(plannedText)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)

                    CopyButton(help: String(localized: "复制待执行命令", bundle: AppLanguage.currentBundle)) {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(plannedText, forType: .string)
                    }
                }
                .padding(DS.Space.md)
                .background(
                    Color.primary.opacity(0.035),
                    in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                )
                .overlay {
                    RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                        .strokeBorder(Color.primary.opacity(0.06))
                }
                .transition(.opacity)
            }
        }
    }

    private var plannedText: String {
        model.plannedText(for: model.summarizeDate)
    }

    // MARK: - 底部常驻执行栏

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
                    Text(model.runningTask ?? String(localized: "正在运行", bundle: AppLanguage.currentBundle))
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
                Label("请先选择至少一个来源", systemImage: "info.circle")
            } else {
                HStack(spacing: DS.Space.sm) {
                    Label(
                        "\(selectedDay.replacingOccurrences(of: "-", with: "/")) · \(model.summarizeSelection.count) 个来源",
                        systemImage: "calendar"
                    )
                    if model.includeIngestInPipeline {
                        Text("+ 原文摄入")
                            .foregroundStyle(Color.accentColor)
                    }
                    if let exit = model.lastExit {
                        let status = ExitStatusPresentation.describe(code: exit)
                        StatusDot(color: exit == 0 ? DS.StatusColor.ok : DS.StatusColor.fail, size: 6)
                            .accessibilityHidden(true)
                        Text(exit == 0 ? "上次成功" : "上次\(status.title)")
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
}

// MARK: - 紧凑元数据格式

private enum SourceCardMetaFormatter {
    static let compactDate: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = SiftDate.shanghai
        formatter.dateFormat = "MM/dd HH:mm"
        return formatter
    }()

    static func compactText(for note: NoteInfo, characterCount: Int?) -> String {
        let time = compactDate.string(from: note.modified)
        let size = characterCount.map { String(localized: "\($0) 字", bundle: AppLanguage.currentBundle) } ?? "\(note.bytes) B"
        return "\(time) · \(size)"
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
                Text("\(String(year))年\(monthNumber)月")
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
                    let weekdays = [
                        String(localized: "日", bundle: AppLanguage.currentBundle),
                        String(localized: "一", bundle: AppLanguage.currentBundle),
                        String(localized: "二", bundle: AppLanguage.currentBundle),
                        String(localized: "三", bundle: AppLanguage.currentBundle),
                        String(localized: "四", bundle: AppLanguage.currentBundle),
                        String(localized: "五", bundle: AppLanguage.currentBundle),
                        String(localized: "六", bundle: AppLanguage.currentBundle),
                    ]
                    ForEach(Array(weekdays.enumerated()), id: \.offset) { _, weekday in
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
        let title = offset < 0 ? String(localized: "上个月", bundle: AppLanguage.currentBundle) : String(localized: "下个月", bundle: AppLanguage.currentBundle)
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

/// 固定尺寸的来源卡片（带覆盖状态时固定 78pt 高，彻底消除有/无笔记切换造成的卡片高度跳动）；
/// 在设置页等无 `coverage` 的调用点保持紧凑单行样式。
struct SourceChip: View {
    static let cardHeight: CGFloat = 78

    let source: AgentSource
    let selected: Bool
    let coverage: SummaryCoverageLoad?
    let day: String
    let onToggle: () -> Void
    let onSelectOnly: (() -> Void)?
    let onOpen: (NoteInfo) -> Void

    @State private var hovering = false
    @State private var hoveringOpen = false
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
            onSelectOnly: nil,
            onOpen: { _ in }
        )
    }

    init(
        source: AgentSource,
        selected: Bool,
        coverage: SummaryCoverageLoad?,
        day: String,
        onToggle: @escaping () -> Void,
        onSelectOnly: (() -> Void)? = nil,
        onOpen: @escaping (NoteInfo) -> Void
    ) {
        self.source = source
        self.selected = selected
        self.coverage = coverage
        self.day = day
        self.onToggle = onToggle
        self.onSelectOnly = onSelectOnly
        self.onOpen = onOpen
    }

    private var note: NoteInfo? { coverage?.note(for: source) }
    private var statusText: String? {
        coverage.map { SummaryCoverageRules.statusText(for: $0, source: source) }
    }
    private var fullMetaText: String? {
        note.map { SummaryCoverageRules.noteMetaText(for: $0, characterCount: characterCount) }
    }
    private var compactMetaText: String? {
        note.map { SourceCardMetaFormatter.compactText(for: $0, characterCount: characterCount) }
    }
    private var metaTaskKey: String {
        "\(note?.url.path ?? "")|\(note?.modified.timeIntervalSince1970 ?? 0)|\(note?.bytes ?? 0)"
    }

    private var selectionAccessibilityLabel: String {
        let parts = [source.title, statusText, fullMetaText].compactMap { $0 }
        return parts.joined(separator: "，")
    }

    private var selectionHelp: String {
        var text = source.title
        if let statusText { text += "：\(statusText)" }
        if let fullMetaText { text += "；\(fullMetaText)" }
        return text + String(localized: "；点击切换勾选，不会运行", bundle: AppLanguage.currentBundle)
    }

    var body: some View {
        Group {
            if coverage != nil {
                fixedSummaryCard
            } else {
                compactToggleChip
            }
        }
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

    /// 设置页等紧凑单行勾选样式
    private var compactToggleChip: some View {
        Button(action: onToggle) {
            HStack(spacing: DS.Space.sm) {
                AgentSourceIcon(source: source, size: 14)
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
            .padding(.horizontal, DS.Space.sm)
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, minHeight: 32, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .fill(selected ? Color.accentColor.opacity(0.13) : Color.primary.opacity(hovering ? 0.08 : 0.04))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .strokeBorder(selected ? Color.accentColor.opacity(0.55) : Color.primary.opacity(0.08))
                    .allowsHitTesting(false)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(selectionHelp)
        .accessibilityLabel(selectionAccessibilityLabel)
        .accessibilityValue(selected ? "已选" : "未选")
        .accessibilityAddTraits(selected ? .isSelected : [])
        .animation(DS.Motion.state(reduceMotion), value: selected)
    }

    /// 总结页固定尺寸卡片：无论有无笔记，高度、对齐、勾选位置完全一致。
    private var fixedSummaryCard: some View {
        ZStack(alignment: .bottomTrailing) {
            Button(action: onToggle) {
                VStack(alignment: .leading, spacing: 0) {
                    // 顶部：来源图标 + 名称 + 固定右侧勾选圆点
                    HStack(spacing: DS.Space.sm) {
                        AgentSourceIcon(source: source, size: 13.5)
                            .foregroundStyle(selected ? Color.accentColor : .secondary)
                            .frame(width: 24, height: 24)
                            .background(
                                (selected ? Color.accentColor.opacity(0.14) : Color.primary.opacity(0.06)),
                                in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                            )
                        Text(source.title)
                            .font(DS.Typo.rowTitle)
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Spacer(minLength: DS.Space.xs)
                        Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                            .font(.system(size: 15))
                            .foregroundStyle(selected ? Color.accentColor : Color.secondary.opacity(0.65))
                            .accessibilityHidden(true)
                    }

                    Spacer(minLength: 0)

                    // 底部：固定高度状态行（右侧为打开按钮预留空间，避免文字重叠）
                    HStack(spacing: 6) {
                        footerStatusContent
                        Spacer(minLength: 0)
                    }
                    .frame(height: 22)
                    .padding(.trailing, note != nil ? 58 : 0)
                    .accessibilityHidden(true)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .frame(maxWidth: .infinity, minHeight: Self.cardHeight, maxHeight: Self.cardHeight, alignment: .leading)
                .background {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .fill(selected ? Color.accentColor.opacity(0.10) : Color.primary.opacity(hovering ? 0.065 : 0.032))
                }
                .overlay {
                    RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                        .strokeBorder(
                            selected ? Color.accentColor.opacity(0.55) : Color.primary.opacity(hovering ? 0.14 : 0.08),
                            lineWidth: selected ? 1.2 : 1
                        )
                        .allowsHitTesting(false)
                }
                .contentShape(RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous))
            }
            .buttonStyle(.plain)
            .help(selectionHelp)
            .accessibilityLabel(selectionAccessibilityLabel)
            .accessibilityValue(selected ? "已选" : "未选")
            .accessibilityAddTraits(selected ? .isSelected : [])
            .contextMenu {
                Button(selected ? "取消勾选" : "勾选来源") { onToggle() }
                if let onSelectOnly {
                    Button("仅选此来源") { onSelectOnly() }
                }
                if let note {
                    Divider()
                    Button("打开笔记") { onOpen(note) }
                }
            }

            // 独立的「打开」胶囊按钮，不嵌套在勾选按钮内，不挤压顶部对齐
            if let note {
                Button { onOpen(note) } label: {
                    HStack(spacing: 3) {
                        Text(SummaryCoverageRules.openButtonTitle)
                        Image(systemName: "arrow.up.right")
                            .font(.system(size: 9.5, weight: .semibold))
                    }
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(Color.accentColor)
                    .padding(.horizontal, 8)
                    .frame(height: 22)
                    .background(
                        Color.accentColor.opacity(hoveringOpen ? 0.18 : 0.10),
                        in: Capsule()
                    )
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .onHover { hoveringOpen = $0 }
                .padding(.trailing, 10)
                .padding(.bottom, 10)
                .help("\(SummaryCoverageRules.openButtonTitle)：\(note.url.path)" + (fullMetaText.map { "\n\($0)" } ?? ""))
                .accessibilityLabel(SummaryCoverageRules.openAccessibilityLabel(source: source, day: day))
                .accessibilityHint(note.url.path)
            }
        }
        .frame(height: Self.cardHeight)
        .onHover { hovering = $0 }
        .animation(DS.Motion.state(reduceMotion), value: selected)
        .animation(DS.Motion.state(reduceMotion), value: statusText)
    }

    @ViewBuilder
    private var footerStatusContent: some View {
        switch coverage {
        case .loading:
            ProgressView().controlSize(.mini)
            Text(SummaryCoverageRules.statusChecking)
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
                .lineLimit(1)
        case .unavailable:
            StatusDot(color: DS.StatusColor.warn, size: 6)
            Text(SummaryCoverageRules.statusUnavailable)
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
                .lineLimit(1)
        case .loaded:
            if let compactMetaText {
                StatusDot(color: DS.StatusColor.ok, size: 6)
                Text(compactMetaText)
                    .font(.system(size: 11.5))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
            } else {
                StatusDot(color: DS.StatusColor.idle, size: 6)
                Text(SummaryCoverageRules.statusNoNote)
                    .font(.system(size: 11.5))
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
            }
        case nil:
            EmptyView()
        }
    }
}

/// 自定义来源芯片：与内置来源卡片保持完全一致的固定尺寸。
struct CustomSourceChip: View {
    let name: String
    let note: NoteInfo
    let day: String
    let onOpen: (NoteInfo) -> Void

    @State private var hovering = false
    @State private var hoveringOpen = false
    @State private var characterCount: Int?

    private var fullMetaText: String {
        SummaryCoverageRules.noteMetaText(for: note, characterCount: characterCount)
    }

    private var compactMetaText: String {
        SourceCardMetaFormatter.compactText(for: note, characterCount: characterCount)
    }

    private var metaTaskKey: String {
        "\(note.url.path)|\(note.modified.timeIntervalSince1970)|\(note.bytes)"
    }

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: DS.Space.sm) {
                    Image(systemName: "doc.text")
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(.secondary)
                        .frame(width: 24, height: 24)
                        .background(
                            Color.primary.opacity(0.06),
                            in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                        )
                    Text(name)
                        .font(DS.Typo.rowTitle)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .help(name)
                    Spacer(minLength: 0)
                }

                Spacer(minLength: 0)

                HStack(spacing: 6) {
                    StatusDot(color: DS.StatusColor.ok, size: 6)
                    Text(compactMetaText)
                        .font(.system(size: 11.5))
                        .monospacedDigit()
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                    Spacer(minLength: 0)
                }
                .frame(height: 22)
                .padding(.trailing, 58)
                .accessibilityHidden(true)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(
                maxWidth: .infinity,
                minHeight: SourceChip.cardHeight,
                maxHeight: SourceChip.cardHeight,
                alignment: .leading
            )
            .background {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .fill(Color.primary.opacity(hovering ? 0.065 : 0.032))
            }
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                    .strokeBorder(Color.primary.opacity(hovering ? 0.14 : 0.08))
                    .allowsHitTesting(false)
            }

            Button { onOpen(note) } label: {
                HStack(spacing: 3) {
                    Text(SummaryCoverageRules.openButtonTitle)
                    Image(systemName: "arrow.up.right")
                        .font(.system(size: 9.5, weight: .semibold))
                }
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(Color.accentColor)
                .padding(.horizontal, 8)
                .frame(height: 22)
                .background(
                    Color.accentColor.opacity(hoveringOpen ? 0.18 : 0.10),
                    in: Capsule()
                )
                .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .onHover { hoveringOpen = $0 }
            .padding(.trailing, 10)
            .padding(.bottom, 10)
            .help("\(SummaryCoverageRules.openButtonTitle)：\(note.url.path)\n\(fullMetaText)")
            .accessibilityLabel(SummaryCoverageRules.customOpenAccessibilityLabel(name: name, day: day))
            .accessibilityHint(note.url.path)
        }
        .frame(height: SourceChip.cardHeight)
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

/// 水平流水线步骤卡片：步骤清晰，悬浮或点击右侧按钮即可单步运行。
private struct PipelineStepTile: View {
    @EnvironmentObject private var model: AppModel
    @State private var hovering = false
    let step: PipelineStep

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: 6) {
                Text("\(step.index)")
                    .font(.system(size: 10.5, weight: .bold))
                    .monospacedDigit()
                    .foregroundStyle(Color.accentColor)
                    .frame(width: 18, height: 18)
                    .background(Color.accentColor.opacity(0.12), in: Circle())
                    .accessibilityHidden(true)

                Text(step.title)
                    .font(DS.Typo.rowTitle)
                    .lineLimit(1)

                Spacer(minLength: 4)

                Button {
                    model.runPipeline([step])
                } label: {
                    Image(systemName: "play.fill")
                        .font(.system(size: 10))
                        .frame(width: 22, height: 22)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.pressable)
                .disabled(model.isRunning || model.binaryURL == nil || !enabledNow)
                .accessibilityLabel("运行\(step.title)")
                .help("仅运行\(step.title)（写入 \(step.writesTo)）")
            }

            Text(shortDetail)
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.tail)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, minHeight: 68, maxHeight: 68, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .fill(Color.primary.opacity(hovering ? 0.055 : 0.03))
        }
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(hovering ? 0.12 : 0.065))
        }
        .onHover { hovering = $0 }
        .help("\(step.index). \(step.title)\n\(step.command) → \(step.writesTo)")
    }

    private var enabledNow: Bool {
        step == .summarize ? !model.summarizeSelection.isEmpty : true
    }

    private var shortDetail: String {
        switch step {
        case .summarize:
            let count = model.summarizeSelection.count
            return count == 0 ? String(localized: "尚未选择来源", bundle: AppLanguage.currentBundle) : String(localized: "已选 \(count) 个来源", bundle: AppLanguage.currentBundle)
        case .digest:
            return "DailySiftWiki & TODO"
        case .compile:
            return String(localized: "更新 wiki/ 页面与索引", bundle: AppLanguage.currentBundle)
        }
    }
}
