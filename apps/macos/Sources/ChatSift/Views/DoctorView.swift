import SwiftUI

/// 体检页两个分页：环境体检 / Wiki 体检。
enum DoctorTab: String, CaseIterable, Identifiable {
    case checks
    case wiki

    var id: String { rawValue }

    var title: String {
        switch self {
        case .checks: String(localized: "环境体检", bundle: AppLanguage.currentBundle)
        case .wiki: String(localized: "Wiki 体检", bundle: AppLanguage.currentBundle)
        }
    }

    var symbol: String {
        switch self {
        case .checks: "stethoscope"
        case .wiki: "checklist"
        }
    }
}

struct DoctorView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tab: DoctorTab = .checks
    @State private var filter: DoctorCheck.Level?
    @State private var showLogs = false
    @State private var lintFilter: LintLevel?
    @State private var lintQuery = ""
    @State private var lintLimit = WikiLintCLI.pageSize
    @State private var nearDuplicateLimit = WikiLintCLI.pageSize
    @State private var confirmGenerateReport = false

    private let levels: [DoctorCheck.Level] = [.fail, .warn, .ok]

    private var checking: Bool { model.progress?.command == "doctor" }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                CapsuleTabPicker(
                    selection: $tab,
                    options: DoctorTab.allCases,
                    accessibilityLabel: String(localized: "体检内容", bundle: AppLanguage.currentBundle),
                    title: \.title,
                    symbol: \.symbol,
                    dotColor: { item in
                        if item == .checks && checking && tab != .checks { return Color.accentColor }
                        if item == .wiki && model.wikiLintState.isLoading && tab != .wiki { return Color.accentColor }
                        return nil
                    }
                )

                switch tab {
                case .checks:
                    header
                    logDrawer
                    if model.doctorChecks.isEmpty {
                        emptyResults
                    } else {
                        results
                    }
                case .wiki:
                    logDrawer
                    wikiLintSection
                }
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .onChange(of: checking) { _, active in
            if active { filter = nil }
        }
        .onChange(of: lintQuery) { _, _ in
            lintLimit = WikiLintCLI.pageSize
        }
        .onChange(of: model.wikiLintNearDuplicatesState) { _, _ in
            nearDuplicateLimit = WikiLintCLI.pageSize
        }
        .onChange(of: model.wikiLintState) { _, state in
            switch state {
            case .loading:
                lintLimit = WikiLintCLI.pageSize
                lintQuery = ""
                nearDuplicateLimit = WikiLintCLI.pageSize
            case let .loaded(response):
                let counts = WikiLintCLI.displayCounts(for: response)
                if let level = lintFilter, counts.count(for: level) == 0 {
                    lintFilter = nil
                }
                lintLimit = WikiLintCLI.pageSize
            case .idle, .fallback, .failed:
                lintFilter = nil
                lintQuery = ""
                lintLimit = WikiLintCLI.pageSize
                nearDuplicateLimit = WikiLintCLI.pageSize
            }
        }
        .alert("生成完整报告并写入知识库？", isPresented: $confirmGenerateReport) {
            Button("取消", role: .cancel) {}
            Button("生成并打开") { model.generateWikiLintReport() }
        } message: {
            Text("将运行 sift wiki lint，把完整检查报告写入 outputs/lint.md；如存在错误会按 CLI 行为记录失败日志。成功完成后自动打开报告，全程不调用模型。")
        }
        .sheet(isPresented: $model.showsWikiFixSheet) {
            WikiFixPlanSheet().environmentObject(model)
        }
        .sheet(isPresented: $model.showsWikiDedupeSheet) {
            WikiDedupePlanSheet().environmentObject(model)
        }
    }

    /// 底部日志抽屉：默认折叠，展开后显示完整运行日志。
    private var logDrawer: some View {
        DisclosureGroup(isExpanded: $showLogs) {
            LogConsole(minHeight: 220, showsProgress: false)
                .frame(height: 240)
                .padding(.top, DS.Space.md)
        } label: {
            HStack {
                Label("运行日志", systemImage: "text.alignleft")
                    .font(DS.Typo.sectionTitle)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { showLogs.toggle() }
        }
        .cardSurface()
    }

    private var header: some View {
        HStack(spacing: DS.Space.lg) {
            Image(systemName: "stethoscope")
                .font(.system(size: 23, weight: .medium))
                .foregroundStyle(.tint)
                .frame(width: 48, height: 48)
                .background(Color.accentColor.opacity(0.13), in: RoundedRectangle(cornerRadius: DS.Radius.well))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("环境体检").font(DS.Typo.display(22))
                Text("检查知识库、Agent、Hook、Skill 和模型配置。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if checking {
                ProgressView().controlSize(.small)
                Button(model.isCancelling ? "中断中…" : "中断体检") { model.cancel() }
                    .buttonStyle(.pressable)
                    .disabled(model.isCancelling)
            } else if model.binaryURL == nil {
                Button("去设置") { model.section = .settings }
                    .buttonStyle(.pressableProminent)
            } else {
                Button {
                    filter = nil
                    model.doctor()
                } label: {
                    Label(model.doctorChecks.isEmpty ? "开始体检" : "重新体检", systemImage: "play.fill")
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.isRunning)
                .help(model.isRunning ? "等待当前任务结束" : "运行只读体检")
            }
            toolsMenu
        }
        .cardSurface()
    }

    private var toolsMenu: some View {
        Menu {
            Button("Wiki 体检") {
                tab = .wiki
                showLogs = true
                model.wikiLint()
            }
            Divider()
            Button("Agent 集成…") { model.section = .integrations }
            Divider()
            Button("打开会话排除规则…") { model.openExclusionsFile() }
        } label: {
            Label("更多体检操作", systemImage: "ellipsis.circle")
                .labelStyle(.iconOnly)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(model.isRunning || model.binaryURL == nil)
        .help("Wiki 体检、Agent 集成与会话排除规则")
    }

    private var emptyResults: some View {
        let latest = model.history.first { $0.command == "doctor" }
        return EmptyState(
            title: checking ? String(localized: "正在检查…", bundle: AppLanguage.currentBundle) : String(localized: "暂无体检结果", bundle: AppLanguage.currentBundle),
            detail: model.binaryURL == nil ? String(localized: "在设置中指定 sift 路径后即可开始体检。", bundle: AppLanguage.currentBundle)
                : latest == nil || checking ? String(localized: "体检结果会在这里按失败、提醒和通过显示。", bundle: AppLanguage.currentBundle)
                : String(localized: "最近一次体检没有返回检查项，可展开运行日志查看详情。", bundle: AppLanguage.currentBundle)
        )
        .cardSurface()
    }

    private var results: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.md) {
                ForEach(levels, id: \.self) { level in
                    filterTile(level, count: model.doctorChecks.filter { $0.level == level }.count)
                }
            }
            HStack {
                CardHeader(String(localized: "检查结果", bundle: AppLanguage.currentBundle), symbol: "list.bullet.clipboard")
                if checking {
                    Text("检查中…").font(DS.Typo.caption).foregroundStyle(.secondary)
                } else if let latest = model.history.first(where: { $0.command == "doctor" }), latest.cancelled {
                    Text("体检已中断").font(DS.Typo.caption).foregroundStyle(.secondary)
                }
                if filter != nil {
                    Button("显示全部") { filter = nil }.buttonStyle(.pressable)
                }
            }
            ForEach(filter.map { [$0] } ?? levels, id: \.self) { level in
                let checks = model.doctorChecks.filter { $0.level == level }
                if !checks.isEmpty {
                    checkGroup(level, checks: checks)
                }
            }
        }
    }

    private func filterTile(_ level: DoctorCheck.Level, count: Int) -> some View {
        let selected = filter == level
        return DoctorFilterTile(
            symbol: symbol(level),
            label: label(level),
            color: color(level),
            count: count,
            selected: selected
        ) {
            filter = selected ? nil : level
        }
    }

    private func checkGroup(_ level: DoctorCheck.Level, checks: [DoctorCheck]) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            Label(label(level), systemImage: symbol(level))
                .font(DS.Typo.sectionTitle)
                .foregroundStyle(color(level))
            ForEach(checks) { check in
                if check.id != checks.first?.id {
                    Divider().opacity(0.5)
                }
                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    Text(check.title).font(DS.Typo.rowTitle)
                    if !check.detail.isEmpty {
                        Text(check.detail)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                }
                .padding(.vertical, DS.Space.xs)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .cardSurface()
    }

    private func label(_ level: DoctorCheck.Level) -> String {
        switch level {
        case .fail: String(localized: "失败", bundle: AppLanguage.currentBundle)
        case .warn: String(localized: "提醒", bundle: AppLanguage.currentBundle)
        case .ok: String(localized: "通过", bundle: AppLanguage.currentBundle)
        }
    }

    private func color(_ level: DoctorCheck.Level) -> Color {
        switch level {
        case .fail: DS.StatusColor.fail
        case .warn: DS.StatusColor.warn
        case .ok: DS.StatusColor.ok
        }
    }

    private func symbol(_ level: DoctorCheck.Level) -> String {
        switch level {
        case .fail: "xmark.octagon"
        case .warn: "exclamationmark.triangle"
        case .ok: "checkmark.circle"
        }
    }

    // MARK: - Wiki 检查（只读结构化）

    private var lintPrimaryTitle: String {
        if case .idle = model.wikiLintState { return String(localized: "检查 Wiki", bundle: AppLanguage.currentBundle) }
        return String(localized: "重新检查", bundle: AppLanguage.currentBundle)
    }

    private var wikiLintSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: "checklist")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.tint)
                Text("Wiki 检查")
                    .font(DS.Typo.sectionTitle)
                    .tracking(-0.1)
                Text("只读检查页面结构与链接，不写文件、不调用模型")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                Spacer(minLength: DS.Space.sm)
                if model.knowledgeRoot != nil {
                    Button("打开 lint 报告") { model.openWikiLintReport() }
                        .buttonStyle(.pressable)
                        .help("打开 outputs/lint.md；结构化检查使用 --dry-run，不更新此报告")
                    Button("生成并打开…") { confirmGenerateReport = true }
                        .buttonStyle(.pressable)
                        .disabled(model.isRunning || model.binaryURL == nil)
                        .help(model.binaryURL == nil
                            ? "先在设置中指定 sift 路径"
                            : model.isRunning
                                ? "等待当前主任务结束"
                                : "确认后运行 sift wiki lint 写入 outputs/lint.md，并自动打开")
                        .accessibilityLabel("生成完整报告并打开")
                }
                lintHeaderActions
                Button("AI 修复…") {
                    model.startWikiFixPlan()
                }
                .buttonStyle(.pressable)
                .disabled(model.binaryURL == nil || model.wikiFlowBusy)
                .help(model.binaryURL == nil
                    ? "先在设置中指定 sift 路径"
                    : model.wikiFlowBusy
                        ? "已有 Wiki 模型操作进行中"
                        : "先生成只读修复计划，确认后写入并自动备份")
                .accessibilityLabel("AI 修复 Wiki")
            }
            if let notice = model.wikiLintOpenNotice {
                Label(notice, systemImage: "info.circle")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            lintStateContent
        }
        .cardSurface()
    }

    @ViewBuilder
    private var lintHeaderActions: some View {
        if model.wikiLintState.isLoading {
            ProgressView()
                .controlSize(.small)
            Text("检查中…")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            Button("取消") { model.cancelWikiLint() }
                .buttonStyle(.pressable)
        } else {
            Button {
                model.checkWiki()
            } label: {
                Label(lintPrimaryTitle, systemImage: "play.fill")
            }
            .buttonStyle(.pressableProminent)
            .disabled(model.binaryURL == nil)
            .help(model.binaryURL == nil
                ? "先在设置中指定 sift 路径"
                : "运行只读 Wiki 检查（--json --dry-run）")
        }
    }

    @ViewBuilder
    private var lintStateContent: some View {
        switch model.wikiLintState {
        case .idle:
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Text("点击「检查 Wiki」只读扫描页面结构、frontmatter、双链与 TODO，不会修改知识库或调用模型。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                if model.binaryURL == nil {
                    Text("先在「设置」里指定 sift 路径后即可检查。")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Button {
                        model.checkWiki()
                    } label: {
                        Label("检查 Wiki", systemImage: "play.fill")
                    }
                    .buttonStyle(.pressableProminent)
                }
            }
        case .loading:
            HStack(spacing: DS.Space.sm) {
                ProgressView()
                    .controlSize(.small)
                Text("正在只读检查 Wiki…")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case let .loaded(response):
            loadedWikiLint(response)
        case let .fallback(message):
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Text(message.isEmpty ? WikiLintCLI.fallbackMessage : message)
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                Button("使用日志方式检查") { runWikiLogFallback() }
                    .buttonStyle(.pressable)
            }
        case let .failed(message):
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(DS.Typo.body)
                    .foregroundStyle(DS.StatusColor.warn)
                    .textSelection(.enabled)
                HStack(spacing: DS.Space.sm) {
                    Button("重试") { model.checkWiki() }
                        .buttonStyle(.pressableProminent)
                        .disabled(model.binaryURL == nil)
                    Button("使用日志方式检查") { runWikiLogFallback() }
                        .buttonStyle(.pressable)
                }
            }
        }
    }

    @ViewBuilder
    private func loadedWikiLint(_ response: LintResponse) -> some View {
        let counts = WikiLintCLI.displayCounts(for: response)
        let filtered = WikiLintCLI.orderedIssues(response.issues, level: lintFilter, query: lintQuery)
        let visible = WikiLintCLI.visibleIssues(
            response.issues,
            level: lintFilter,
            limit: lintLimit,
            query: lintQuery
        )
        let groups = WikiLintCLI.visibleGroups(
            response.issues,
            level: lintFilter,
            limit: lintLimit,
            query: lintQuery
        )
        VStack(alignment: .leading, spacing: DS.Space.md) {
            Text(WikiLintCLI.summaryText(pages: response.pages, counts: counts))
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
            HStack(spacing: DS.Space.md) {
                ForEach(LintLevel.allCases) { level in
                    DoctorFilterTile(
                        symbol: lintSymbol(level),
                        label: level.label,
                        color: lintColor(level),
                        count: counts.count(for: level),
                        selected: lintFilter == level
                    ) {
                        selectLintFilter(level)
                    }
                }
            }
            if !response.issues.isEmpty {
                lintFilterBar(filteredCount: filtered.count)
            }
            if let empty = WikiLintCLI.emptyMessage(for: response) {
                Text(empty)
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.vertical, DS.Space.sm)
            } else if filtered.isEmpty {
                HStack(spacing: DS.Space.sm) {
                    Text("没有匹配的问题")
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                    Button("清除筛选") { clearLintFilters() }
                        .buttonStyle(.pressable)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, DS.Space.sm)
            } else {
                VStack(alignment: .leading, spacing: DS.Space.md) {
                    ForEach(groups) { group in
                        lintGroup(group)
                    }
                }
                HStack(spacing: DS.Space.sm) {
                    Text("已显示 \(visible.count) / 共 \(filtered.count) 条")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: DS.Space.sm)
                    if visible.count < filtered.count {
                        Button("显示更多（剩余 \(WikiLintCLI.remainingCount(total: filtered.count, shown: visible.count)) 条）") {
                            lintLimit = WikiLintCLI.nextLimit(lintLimit)
                        }
                        .buttonStyle(.pressable)
                    }
                }
            }
            Divider().opacity(0.5)
            nearDuplicatesSection
        }
    }

    private func selectLintFilter(_ level: LintLevel) {
        lintFilter = lintFilter == level ? nil : level
        lintLimit = WikiLintCLI.pageSize
    }

    private func clearLintFilters() {
        lintFilter = nil
        lintQuery = ""
        lintLimit = WikiLintCLI.pageSize
    }

    private func lintFilterBar(filteredCount: Int) -> some View {
        HStack(spacing: DS.Space.sm) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(.secondary)
                    .accessibilityHidden(true)
                TextField("按 code 或关键词筛选问题…", text: $lintQuery)
                    .textFieldStyle(.plain)
                    .font(DS.Typo.body)
                    .accessibilityLabel("按 code 或关键词筛选问题")
                if !lintQuery.isEmpty {
                    Button {
                        lintQuery = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("清除关键词")
                    .accessibilityLabel("清除关键词")
                }
            }
            .padding(.horizontal, DS.Space.sm)
            .padding(.vertical, 5)
            .background(
                Color.primary.opacity(0.04),
                in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
            )
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08))
            }
            Button {
                model.copyWikiLintMarkdown(level: lintFilter, query: lintQuery)
            } label: {
                Label("复制为 Markdown", systemImage: "doc.on.clipboard")
            }
            .buttonStyle(.pressable)
            .disabled(filteredCount == 0)
            .help("复制当前筛选下（含全部页）的问题清单为 Markdown")
            .accessibilityLabel("复制当前筛选下的问题清单为 Markdown")
        }
    }

    // MARK: - 近义重复候选（显式开启，第二次只读请求）

    @ViewBuilder
    private var nearDuplicatesSection: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                Label("近义重复候选", systemImage: "doc.on.doc")
                    .font(DS.Typo.sectionTitle)
                Spacer(minLength: DS.Space.sm)
                Button("AI 合并…") {
                    model.startWikiDedupePlan()
                }
                .buttonStyle(.pressable)
                .disabled(model.binaryURL == nil || model.wikiFlowBusy)
                .help(model.binaryURL == nil
                    ? "先在设置中指定 sift 路径"
                    : "生成只读合并计划，确认后才写入、改链、删除并备份")
                .accessibilityLabel("AI 合并重复页面")
                Toggle("查找近义重复", isOn: Binding(
                    get: { model.wikiLintNearDuplicatesState.isActive },
                    set: { enabled in
                        if enabled {
                            model.checkWikiNearDuplicates()
                        } else {
                            model.clearWikiLintNearDuplicates()
                        }
                    }
                ))
                .toggleStyle(.switch)
                .controlSize(.small)
                .disabled(model.wikiLintNearDuplicatesState.isLoading)
                .help("实验性：显式开启后会带 --near-duplicates 再运行一次只读检查，可能较慢")
                .accessibilityLabel("查找近义重复候选")
            }
            Text("标题不同但内容相近的页面候选；默认关闭，开启后会再运行一次只读检查。")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            switch model.wikiLintNearDuplicatesState {
            case .idle:
                EmptyView()
            case .loading:
                HStack(spacing: DS.Space.sm) {
                    ProgressView()
                        .controlSize(.small)
                    Text("正在查找近义重复…")
                        .font(DS.Typo.body)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                    Button("取消") { model.cancelWikiLintNearDuplicates() }
                        .buttonStyle(.pressable)
                }
            case let .loaded(items):
                nearDuplicatesList(items)
            case let .failed(message):
                VStack(alignment: .leading, spacing: DS.Space.sm) {
                    Label(message, systemImage: "exclamationmark.triangle")
                        .font(DS.Typo.body)
                        .foregroundStyle(DS.StatusColor.warn)
                        .textSelection(.enabled)
                    Button("重试") { model.checkWikiNearDuplicates() }
                        .buttonStyle(.pressable)
                }
            }
        }
        .padding(DS.Space.md)
        .background(
            Color.primary.opacity(0.025),
            in: RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.06))
        }
    }

    @ViewBuilder
    private func nearDuplicatesList(_ items: [LintNearDuplicate]) -> some View {
        let visible = WikiLintCLI.visibleNearDuplicates(items, limit: nearDuplicateLimit)
        if items.isEmpty {
            Text(WikiLintCLI.nearDuplicatesSummary(items))
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
        } else {
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Text(WikiLintCLI.nearDuplicatesSummary(items))
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                ForEach(visible) { item in
                    nearDuplicateRow(item)
                    if item.id != visible.last?.id {
                        Divider().opacity(0.5)
                    }
                }
                HStack(spacing: DS.Space.sm) {
                    Text("已显示 \(visible.count) / 共 \(items.count) 对")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: DS.Space.sm)
                    if visible.count < items.count {
                        Button("显示更多（剩余 \(WikiLintCLI.remainingCount(total: items.count, shown: visible.count)) 对）") {
                            nearDuplicateLimit = WikiLintCLI.nextLimit(nearDuplicateLimit)
                        }
                        .buttonStyle(.pressable)
                    }
                }
            }
        }
    }

    private func nearDuplicateRow(_ item: LintNearDuplicate) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(alignment: .top, spacing: DS.Space.sm) {
                nearDuplicatePageButton(page: item.left, title: item.leftTitle)
                Image(systemName: "arrow.left.arrow.right")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 18, height: 20)
                    .accessibilityHidden(true)
                nearDuplicatePageButton(page: item.right, title: item.rightTitle)
                Text("相似度 \(item.scoreText)")
                    .font(DS.Typo.caption)
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 3)
                    .background(Color.primary.opacity(0.05), in: Capsule())
            }
            Button("合并这对…") {
                model.startWikiDedupePlan(left: item.left, right: item.right)
            }
            .buttonStyle(.pressable)
            .disabled(model.binaryURL == nil || model.wikiFlowBusy)
            .help("为这一对近义页面生成只读合并计划")
            .accessibilityLabel("合并 \(item.leftTitle.isEmpty ? item.left : item.leftTitle) 与 \(item.rightTitle.isEmpty ? item.right : item.rightTitle)")
            Text("依据：\(item.signals.summary)")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, DS.Space.xs)
    }

    private func nearDuplicatePageButton(page: String, title: String) -> some View {
        let label = title.isEmpty ? page : title
        return Button {
            model.openWikiLintPage(page)
        } label: {
            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                Text(label)
                    .font(DS.Typo.rowTitle)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                Text(page)
                    .font(DS.Typo.mono)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("点击打开页面；右键可在 Finder 中显示或复制路径")
        .contextMenu {
            Button("打开") { model.openWikiLintPage(page) }
            Button("在 Finder 中显示") { model.revealWikiLintPage(page) }
            Button("复制页面路径") { model.copyWikiLintPath(page) }
        }
        .accessibilityLabel("\(label)，\(page)")
        .accessibilityHint("点击打开页面")
    }

    private func lintGroup(_ group: LintIssueGroup) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            Label(group.level.label, systemImage: lintSymbol(group.level))
                .font(DS.Typo.sectionTitle)
                .foregroundStyle(lintColor(group.level))
            ForEach(group.issues) { issue in
                lintRow(issue)
                if issue.id != group.issues.last?.id {
                    Divider().opacity(0.5)
                }
            }
        }
        .padding(DS.Space.md)
        .background(
            Color.primary.opacity(0.025),
            in: RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.06))
        }
    }

    private func lintRow(_ issue: LintIssue) -> some View {
        HStack(alignment: .top, spacing: DS.Space.sm) {
            Image(systemName: lintSymbol(issue.level))
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(lintColor(issue.level))
                .frame(width: 16, height: 16)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                Text(issue.page)
                    .font(DS.Typo.mono)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                Text(issue.message)
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("\(issue.level.label)，\(issue.page)，\(issue.message)，代码 \(issue.code)")
            Spacer(minLength: DS.Space.sm)
            HStack(spacing: DS.Space.xs) {
                Button {
                    model.revealWikiLintIssue(issue)
                } label: {
                    Image(systemName: "folder")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(.secondary)
                        .frame(width: 22, height: 20)
                        .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                }
                .buttonStyle(.plain)
                .help("在 Finder 中显示")
                .accessibilityLabel("在 Finder 中显示 \(issue.page)")
                Button {
                    model.copyWikiLintPage(issue)
                } label: {
                    Image(systemName: "doc.on.doc")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(.secondary)
                        .frame(width: 22, height: 20)
                        .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                }
                .buttonStyle(.plain)
                .help("复制页面路径")
                .accessibilityLabel("复制页面路径 \(issue.page)")
            }
        }
        .padding(.vertical, DS.Space.xs)
        .contentShape(Rectangle())
        .onTapGesture { model.openWikiLintIssue(issue) }
        .focusable()
        .onKeyPress(.return) {
            model.openWikiLintIssue(issue)
            return .handled
        }
        .contextMenu {
            Button("打开") { model.openWikiLintIssue(issue) }
            Button("在 Finder 中显示") { model.revealWikiLintIssue(issue) }
            Button("复制页面路径") { model.copyWikiLintPage(issue) }
        }
        .help("\(issue.code) · 按回车打开")
    }

    private func runWikiLogFallback() {
        showLogs = true
        model.wikiLint()
    }

    private func lintSymbol(_ level: LintLevel) -> String {
        switch level {
        case .error: "xmark.octagon"
        case .warn: "exclamationmark.triangle"
        case .info: "info.circle"
        }
    }

    private func lintColor(_ level: LintLevel) -> Color {
        switch level {
        case .error: DS.StatusColor.fail
        case .warn: DS.StatusColor.warn
        case .info: DS.StatusColor.ok
        }
    }
}

private struct DoctorFilterTile: View {
    let symbol: String
    let label: String
    let color: Color
    let count: Int
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: DS.Space.md) {
                Image(systemName: symbol)
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(color)
                    .accessibilityHidden(true)
                Text(label).font(DS.Typo.rowTitle)
                Spacer(minLength: DS.Space.sm)
                Text(count, format: .number)
                    .font(DS.Typo.display(20))
                    .monospacedDigit()
            }
            .padding(DS.Space.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                color.opacity(selected ? 0.18 : (hovering && count > 0 ? 0.12 : 0.075)),
                in: RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
            )
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous)
                    .strokeBorder(
                        color.opacity(selected ? 0.55 : (hovering && count > 0 ? 0.25 : 0.10)),
                        lineWidth: selected ? 1.25 : 1
                    )
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(count == 0)
        .opacity(count == 0 ? 0.55 : 1)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .help(selected ? "清除筛选" : "仅显示\(label)项")
    }
}
