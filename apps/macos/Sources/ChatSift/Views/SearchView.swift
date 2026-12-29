import AppKit
import SwiftUI

struct SearchView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var focusedField: SearchFocusField?
    @State private var selectedIndex: Int?
    @State private var selectionActive = false
    @State private var keyMonitor: Any?
    @State private var mouseMonitor: Any?
    @State private var lastResponse: SearchResponse?
    @State private var showSaveSearchPrompt = false
    @State private var savedSearchName = ""
    @State private var showFromDatePicker = false
    @State private var showToDatePicker = false

    private enum SearchFocusField: Hashable {
        case query
        case customFrom
        case customTo
    }

    private var hits: [SearchHit] {
        model.searchState.response?.hits ?? []
    }

    private var activeProject: String? {
        guard let value = model.searchProject?.trimmingCharacters(in: .whitespacesAndNewlines),
              !value.isEmpty else { return nil }
        return value
    }

    private var activeFilters: SearchFilters {
        SearchFilters(
            dateRange: model.searchDateRange,
            customFrom: model.searchCustomFrom,
            customTo: model.searchCustomTo,
            sources: model.searchSources,
            kinds: model.searchKinds,
            excludeSources: model.searchExcludeSources,
            excludeKinds: model.searchExcludeKinds
        )
    }

    private var hasAnyActiveFilter: Bool {
        SearchFilterOptions.hasActiveFilters(activeFilters, project: activeProject)
    }

    private var filterSummary: String {
        SearchFilterOptions.summaryText(for: activeFilters)
    }

    private var projectOptions: [String] {
        SearchProjectFilter.options(
            from: lastResponse?.hits ?? [],
            dictionary: model.searchProjectDictionary
        )
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            controlPanel
            content
        }
        .padding(.horizontal, DS.Space.xl)
        .padding(.top, DS.Space.lg)
        .padding(.bottom, DS.Space.xl)
        .frame(maxWidth: DS.Layout.contentMaxWidth, maxHeight: .infinity, alignment: .topLeading)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .onAppear {
            focusedField = .query
            installEventMonitors()
            model.refreshProjectDictionary()
        }
        .onDisappear { removeEventMonitors() }
        .onChange(of: model.searchQuery) { _, query in
            resetSelection()
            if query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                lastResponse = nil
            }
        }
        .onChange(of: model.searchScope) { _, _ in resetSelection() }
        .onChange(of: model.searchProject) { _, _ in resetSelection() }
        .onChange(of: model.searchDateRange) { _, _ in resetSelection() }
        .onChange(of: model.searchCustomFrom) { _, _ in resetSelection() }
        .onChange(of: model.searchCustomTo) { _, _ in resetSelection() }
        .onChange(of: model.searchSources) { _, _ in resetSelection() }
        .onChange(of: model.searchKinds) { _, _ in resetSelection() }
        .onChange(of: model.searchExcludeSources) { _, _ in resetSelection() }
        .onChange(of: model.searchExcludeKinds) { _, _ in resetSelection() }
        .alert("保存当前搜索", isPresented: $showSaveSearchPrompt) {
            TextField("名称（例如：本周 Claude 笔记）", text: $savedSearchName)
            Button("保存") {
                model.saveCurrentSearch(named: savedSearchName)
                savedSearchName = ""
            }
            .disabled(savedSearchName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            Button("取消", role: .cancel) { savedSearchName = "" }
        } message: {
            Text("保存当前项目与日期、来源、类型筛选（含排除条件），之后可从「保存的搜索」一键应用。")
        }
        .onChange(of: model.searchState) { _, state in
            switch state {
            case let .loaded(response):
                lastResponse = response
                selectedIndex = SearchSelection.initialIndex(count: response.hits.count)
            case .loading:
                selectedIndex = nil
            default:
                lastResponse = nil
                selectedIndex = nil
            }
            selectionActive = false
        }
    }

    // MARK: - 顶部控制区

    private var controlPanel: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm + 2) {
            searchBar
            filterBar
            if model.searchDateRange == .custom {
                customDateRow
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
            if hasAnyActiveFilter {
                activeFilterChipsBar
                    .transition(.opacity)
            }
        }
        .animation(DS.Motion.state(reduceMotion), value: model.searchDateRange == .custom)
        .animation(DS.Motion.state(reduceMotion), value: hasAnyActiveFilter)
    }

    private var searchBar: some View {
        let queryFocused = focusedField == .query
        return HStack(spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(queryFocused ? Color.accentColor : .secondary)
                TextField("搜索 Wiki 知识页与每日笔记…", text: $model.searchQuery)
                    .textFieldStyle(.plain)
                    .font(.system(size: 13))
                    .focused($focusedField, equals: .query)
                    .onSubmit { model.submitSearch() }
                if model.searchState == .loading {
                    ProgressView()
                        .controlSize(.small)
                        .scaleEffect(0.75)
                }
                if !model.searchQuery.isEmpty {
                    Button {
                        model.clearSearch()
                        focusedField = .query
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 13))
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("清空搜索（Esc）")
                    .accessibilityLabel("清空搜索")
                } else if !queryFocused {
                    SearchKeycap("⌘F")
                        .help("按 ⌘F 聚焦搜索框")
                }
            }
            .padding(.horizontal, DS.Space.md)
            .frame(height: 32)
            .background(
                Color(nsColor: .controlBackgroundColor).opacity(queryFocused ? 1 : 0.85),
                in: RoundedRectangle(cornerRadius: DS.Radius.control + 1, style: .continuous)
            )
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control + 1, style: .continuous)
                    .strokeBorder(
                        queryFocused ? Color.accentColor.opacity(0.65) : Color.primary.opacity(0.1),
                        lineWidth: queryFocused ? 1.5 : 1
                    )
            }
            .shadow(color: queryFocused ? Color.accentColor.opacity(0.12) : .black.opacity(0.025), radius: queryFocused ? 4 : 1.5, y: 1)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.14), value: queryFocused)

            Picker("范围", selection: $model.searchScope) {
                ForEach(SearchScope.allCases) { scope in
                    Text(scope.title).tag(scope)
                }
            }
            .pickerStyle(.segmented)
            .controlSize(.large)
            .labelsHidden()
            .frame(width: 224)
            .help("切换搜索范围：全部、仅 Wiki 或仅每日笔记")
        }
    }

    private var filterBar: some View {
        HStack(spacing: DS.Space.xs + 2) {
            projectMenu
            dateMenu
            sourceMenu
            kindMenu
            Spacer(minLength: DS.Space.xs)
            savedSearchMenu
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - 筛选菜单（统一胶囊样式）

    private var projectMenu: some View {
        let isActive = activeProject != nil
        let labelText: String = {
            guard let project = activeProject else { return String(localized: "项目", bundle: AppLanguage.currentBundle) }
            let display = project.count > 16 ? String(project.prefix(15)) + "…" : project
            return String(localized: "项目：\(display)", bundle: AppLanguage.currentBundle)
        }()
        return FilterPillMenu(
            title: labelText,
            symbol: "folder",
            isActive: isActive
        ) {
            Button {
                model.searchProject = nil
            } label: {
                if activeProject == nil {
                    Label("全部项目", systemImage: "checkmark")
                } else {
                    Text("全部项目")
                }
            }
            let options = projectOptions
            if !options.isEmpty {
                Divider()
            }
            ForEach(options, id: \.self) { project in
                Button {
                    model.searchProject = project
                } label: {
                    if SearchProjectFilter.matches(activeProject, project: project) {
                        Label(project, systemImage: "checkmark")
                    } else {
                        Text(project)
                    }
                }
            }
        }
        .help(activeProject.map { String(localized: "当前项目筛选：\($0)", bundle: AppLanguage.currentBundle) } ?? String(localized: "按项目筛选搜索结果", bundle: AppLanguage.currentBundle))
        .accessibilityLabel(activeProject.map { String(localized: "项目筛选：\($0)", bundle: AppLanguage.currentBundle) } ?? String(localized: "项目筛选：全部项目", bundle: AppLanguage.currentBundle))
    }

    private var dateLabel: String {
        switch model.searchDateRange {
        case .all: String(localized: "时间", bundle: AppLanguage.currentBundle)
        case .last7Days: String(localized: "最近 7 天", bundle: AppLanguage.currentBundle)
        case .last30Days: String(localized: "最近 30 天", bundle: AppLanguage.currentBundle)
        case .custom: String(localized: "自定义日期", bundle: AppLanguage.currentBundle)
        }
    }

    private var dateHelp: String {
        if let error = activeFilters.validationError() {
            return String(localized: "自定义日期：\(error)", bundle: AppLanguage.currentBundle)
        }
        guard let bounds = activeFilters.dateBounds(today: Date(), calendar: .current) else {
            return String(localized: "全部时间（不按日期过滤）", bundle: AppLanguage.currentBundle)
        }
        if model.searchDateRange == .custom {
            let fromText = bounds.from ?? String(localized: "不限", bundle: AppLanguage.currentBundle)
            let toText = bounds.to ?? String(localized: "不限", bundle: AppLanguage.currentBundle)
            return String(localized: "自定义日期：\(fromText) ~ \(toText)（含首尾；每日笔记按记录日期，Wiki 按更新日期）", bundle: AppLanguage.currentBundle)
        }
        guard let exact = activeFilters.dateRange.bounds(today: Date(), calendar: .current) else {
            return model.searchDateRange.title
        }
        return String(localized: "\(model.searchDateRange.title)：\(exact.from) ~ \(exact.to)（含首尾；每日笔记按记录日期，Wiki 按更新日期）", bundle: AppLanguage.currentBundle)
    }

    private var dateMenu: some View {
        let isActive = model.searchDateRange != .all
        let hasError = activeFilters.validationError() != nil
        return FilterPillMenu(
            title: dateLabel,
            symbol: "calendar",
            isActive: isActive,
            hasWarning: hasError
        ) {
            ForEach(SearchDateRange.allCases) { range in
                Button {
                    model.searchDateRange = range
                } label: {
                    if model.searchDateRange == range {
                        Label(range.title, systemImage: "checkmark")
                    } else {
                        Text(range.title)
                    }
                }
            }
        }
        .help(dateHelp)
        .accessibilityLabel("时间筛选：\(dateLabel)")
    }

    private var sourceMenu: some View {
        let currentHits = lastResponse?.hits ?? []
        let options = SearchFilterOptions.sources(from: currentHits)
        let counts = SearchFilterOptions.sourceCounts(from: currentHits)
        let current = activeFilters.normalizedSources
        let excluded = activeFilters.normalizedExcludeSources
        let wikiDisabled = model.searchScope == .wiki
        let title: String = {
            if current.isEmpty { return String(localized: "来源", bundle: AppLanguage.currentBundle) }
            if current.count == 1, let only = current.first { return String(localized: "来源：\(only)", bundle: AppLanguage.currentBundle) }
            return String(localized: "来源（\(current.count)）", bundle: AppLanguage.currentBundle)
        }()
        var helpText = wikiDisabled
            ? String(localized: "Wiki 页面没有来源信息；切换到「全部」或「每日笔记」后可按来源筛选", bundle: AppLanguage.currentBundle)
            : String(localized: "按每日会话来源筛选（可多选 OR；仅匹配每日会话）", bundle: AppLanguage.currentBundle)
        if !excluded.isEmpty {
            helpText += String(localized: "；已排除：\(excluded.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
        }
        return FilterPillMenu(
            title: title,
            symbol: "person.crop.circle",
            isActive: !current.isEmpty,
            excludeCount: excluded.count,
            isDisabled: wikiDisabled
        ) {
            Button {
                model.searchSources = []
            } label: {
                if current.isEmpty {
                    Label("全部来源", systemImage: "checkmark")
                } else {
                    Text("全部来源")
                }
            }
            Divider()
            ForEach(options, id: \.self) { source in
                let label = facetLabel(source, count: counts[source.lowercased()] ?? 0)
                Button {
                    model.searchSources = toggled(source, in: model.searchSources)
                } label: {
                    if contains(source, in: current) {
                        Label(label, systemImage: "checkmark")
                    } else {
                        Text(label)
                    }
                }
            }
            Divider()
            Menu("排除来源") {
                Button {
                    model.searchExcludeSources = []
                } label: {
                    if excluded.isEmpty {
                        Label("不排除来源", systemImage: "checkmark")
                    } else {
                        Text("不排除来源")
                    }
                }
                ForEach(options, id: \.self) { source in
                    Button {
                        model.searchExcludeSources = toggled(source, in: model.searchExcludeSources)
                    } label: {
                        if contains(source, in: excluded) {
                            Label(source, systemImage: "checkmark")
                        } else {
                            Text(source)
                        }
                    }
                }
            }
        }
        .help(helpText)
        .accessibilityLabel(
            String(localized: "来源筛选（仅每日会话，可多选）：\(current.isEmpty ? String(localized: "全部来源", bundle: AppLanguage.currentBundle) : current.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
                + (excluded.isEmpty ? "" : String(localized: "；排除：\(excluded.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        )
    }

    private var kindMenu: some View {
        let options = SearchFilterOptions.kinds(for: model.searchScope)
        let currentHits = lastResponse?.hits ?? []
        let counts = SearchFilterOptions.kindCounts(from: currentHits)
        let current = activeFilters.normalizedKinds
        let excluded = activeFilters.normalizedExcludeKinds
        let title: String = {
            if current.isEmpty { return String(localized: "类型", bundle: AppLanguage.currentBundle) }
            if current.count == 1, let only = current.first {
                return String(localized: "类型：\(SearchKind.label(for: only))", bundle: AppLanguage.currentBundle)
            }
            return String(localized: "类型（\(current.count)）", bundle: AppLanguage.currentBundle)
        }()
        var helpText = String(localized: "按命中类型筛选（可多选 OR；选项随当前范围变化）", bundle: AppLanguage.currentBundle)
        if !excluded.isEmpty {
            helpText += String(localized: "；已排除：\(excluded.map { SearchKind.label(for: $0) }.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
        }
        return FilterPillMenu(
            title: title,
            symbol: "tag",
            isActive: !current.isEmpty,
            excludeCount: excluded.count
        ) {
            Button {
                model.searchKinds = []
            } label: {
                if current.isEmpty {
                    Label("全部类型", systemImage: "checkmark")
                } else {
                    Text("全部类型")
                }
            }
            Divider()
            ForEach(options, id: \.self) { kind in
                let label = facetLabel(SearchKind.label(for: kind), count: counts[kind.lowercased()] ?? 0)
                Button {
                    model.searchKinds = toggled(kind, in: model.searchKinds)
                } label: {
                    if contains(kind, in: current) {
                        Label(label, systemImage: "checkmark")
                    } else {
                        Text(label)
                    }
                }
            }
            Divider()
            Menu("排除类型") {
                Button {
                    model.searchExcludeKinds = []
                } label: {
                    if excluded.isEmpty {
                        Label("不排除类型", systemImage: "checkmark")
                    } else {
                        Text("不排除类型")
                    }
                }
                ForEach(options, id: \.self) { kind in
                    Button {
                        model.searchExcludeKinds = toggled(kind, in: model.searchExcludeKinds)
                    } label: {
                        let label = SearchKind.label(for: kind)
                        if contains(kind, in: excluded) {
                            Label(label, systemImage: "checkmark")
                        } else {
                            Text(label)
                        }
                    }
                }
            }
        }
        .help(helpText)
        .accessibilityLabel(
            String(localized: "类型筛选（可多选）：\(current.isEmpty ? String(localized: "全部类型", bundle: AppLanguage.currentBundle) : current.map { SearchKind.label(for: $0) }.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
                + (excluded.isEmpty ? "" : String(localized: "；排除：\(excluded.map { SearchKind.label(for: $0) }.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        )
    }

    private var savedSearchMenu: some View {
        let count = model.savedSearches.count
        let title = count > 0 ? String(localized: "保存的搜索 · \(count)", bundle: AppLanguage.currentBundle) : String(localized: "保存的搜索", bundle: AppLanguage.currentBundle)
        return FilterPillMenu(
            title: title,
            symbol: "bookmark",
            isActive: false
        ) {
            Button {
                savedSearchName = ""
                showSaveSearchPrompt = true
            } label: {
                Label("保存当前筛选组合…", systemImage: "bookmark.fill")
            }
            if !model.savedSearches.isEmpty {
                Divider()
                ForEach(model.savedSearches) { saved in
                    Button(saved.name) { model.applySavedSearch(saved.id) }
                }
                Divider()
                Menu("删除已保存搜索") {
                    ForEach(model.savedSearches) { saved in
                        Button(role: .destructive) {
                            model.deleteSavedSearch(saved.id)
                        } label: {
                            Label(saved.name, systemImage: "trash")
                        }
                    }
                }
            }
        }
        .help("保存 / 应用当前项目与日期、来源、类型的筛选组合")
        .accessibilityLabel("保存的搜索：\(count) 条")
    }

    // MARK: - 自定义日期选择栏

    private var customFromBinding: Binding<String> {
        Binding(
            get: { model.searchCustomFrom ?? "" },
            set: { value in
                let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
                model.searchCustomFrom = trimmed.isEmpty ? nil : value
            }
        )
    }

    private var customToBinding: Binding<String> {
        Binding(
            get: { model.searchCustomTo ?? "" },
            set: { value in
                let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
                model.searchCustomTo = trimmed.isEmpty ? nil : value
            }
        )
    }

    private var customFromDatePickerBinding: Binding<Date> {
        Binding(
            get: { SearchDateInput.date(from: model.searchCustomFrom) ?? Date() },
            set: { date in
                model.searchCustomFrom = SearchDateInput.format(date)
                showFromDatePicker = false
            }
        )
    }

    private var customToDatePickerBinding: Binding<Date> {
        Binding(
            get: { SearchDateInput.date(from: model.searchCustomTo) ?? Date() },
            set: { date in
                model.searchCustomTo = SearchDateInput.format(date)
                showToDatePicker = false
            }
        )
    }

    private var customDateRow: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs + 2) {
            HStack(spacing: DS.Space.sm) {
                dateInputField(
                    label: String(localized: "起", bundle: AppLanguage.currentBundle),
                    placeholder: "YYYY-MM-DD",
                    text: customFromBinding,
                    focus: .customFrom,
                    pickerPresented: $showFromDatePicker,
                    pickerDate: customFromDatePickerBinding,
                    accessibilityLabel: String(localized: "自定义起始日期，格式 YYYY-MM-DD", bundle: AppLanguage.currentBundle)
                )
                Text("至")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                dateInputField(
                    label: String(localized: "止", bundle: AppLanguage.currentBundle),
                    placeholder: "YYYY-MM-DD",
                    text: customToBinding,
                    focus: .customTo,
                    pickerPresented: $showToDatePicker,
                    pickerDate: customToDatePickerBinding,
                    accessibilityLabel: String(localized: "自定义结束日期，格式 YYYY-MM-DD", bundle: AppLanguage.currentBundle)
                )

                Divider()
                    .frame(height: 16)

                HStack(spacing: DS.Space.xs) {
                    ForEach(SearchDateInput.QuickPreset.allCases) { preset in
                        Button(preset.title) {
                            let bounds = SearchDateInput.presetBounds(preset)
                            model.searchCustomFrom = bounds.from
                            model.searchCustomTo = bounds.to
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                        .help("填入「\(preset.title)」的起止日期")
                    }
                }
                Spacer(minLength: 0)
            }

            if let error = activeFilters.validationError() {
                Label(error, systemImage: "exclamationmark.circle.fill")
                    .font(DS.Typo.caption)
                    .foregroundStyle(DS.StatusColor.fail)
                    .lineLimit(1)
                    .help(error)
            } else {
                Text("含首尾日期；每日笔记按记录日期，Wiki 按更新日期，可只填一端。")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                .strokeBorder(
                    activeFilters.validationError() != nil
                        ? DS.StatusColor.fail.opacity(0.35)
                        : Color.primary.opacity(0.06)
                )
        }
    }

    private func dateInputField(
        label: String,
        placeholder: String,
        text: Binding<String>,
        focus: SearchFocusField,
        pickerPresented: Binding<Bool>,
        pickerDate: Binding<Date>,
        accessibilityLabel: String
    ) -> some View {
        HStack(spacing: 4) {
            Text(label)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            HStack(spacing: 4) {
                TextField(placeholder, text: text)
                    .textFieldStyle(.plain)
                    .font(DS.Typo.mono)
                    .focused($focusedField, equals: focus)
                    .frame(width: 86)
                    .accessibilityLabel(accessibilityLabel)
                if !text.wrappedValue.isEmpty {
                    Button {
                        text.wrappedValue = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 11))
                            .foregroundStyle(.tertiary)
                    }
                    .buttonStyle(.plain)
                    .help("清空日期")
                }
                Button {
                    pickerPresented.wrappedValue.toggle()
                } label: {
                    Image(systemName: "calendar")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .help("从日历选择日期")
                .popover(isPresented: pickerPresented, arrowEdge: .bottom) {
                    VStack(spacing: DS.Space.xs) {
                        DatePicker(
                            accessibilityLabel,
                            selection: pickerDate,
                            displayedComponents: .date
                        )
                        .datePickerStyle(.graphical)
                        .labelsHidden()
                    }
                    .padding(DS.Space.sm)
                }
            }
            .padding(.horizontal, 7)
            .padding(.vertical, 4)
            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .strokeBorder(
                        focusedField == focus ? Color.accentColor.opacity(0.55) : Color.primary.opacity(0.1),
                        lineWidth: 1
                    )
            }
        }
    }

    // MARK: - 已激活筛选条件芯片条（可逐项移除）

    private var activeFilterChipsBar: some View {
        HStack(spacing: DS.Space.xs) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: DS.Space.xs) {
                    if let project = activeProject {
                        ActiveFilterChip(
                            text: String(localized: "项目：\(project)", bundle: AppLanguage.currentBundle),
                            symbol: "folder",
                            tone: .accent
                        ) {
                            model.searchProject = nil
                        }
                    }

                    if model.searchDateRange != .all {
                        ActiveFilterChip(
                            text: activeDateChipText,
                            symbol: "calendar",
                            tone: activeFilters.validationError() != nil ? .danger : .accent
                        ) {
                            model.searchDateRange = .all
                            model.searchCustomFrom = nil
                            model.searchCustomTo = nil
                        }
                    }

                    ForEach(activeFilters.normalizedSources, id: \.self) { source in
                        ActiveFilterChip(
                            text: String(localized: "来源：\(source)", bundle: AppLanguage.currentBundle),
                            symbol: "person.crop.circle",
                            tone: .accent
                        ) {
                            model.searchSources = toggled(source, in: model.searchSources)
                        }
                    }

                    ForEach(activeFilters.normalizedExcludeSources, id: \.self) { source in
                        ActiveFilterChip(
                            text: String(localized: "排除来源：\(source)", bundle: AppLanguage.currentBundle),
                            symbol: "minus.circle",
                            tone: .danger
                        ) {
                            model.searchExcludeSources = toggled(source, in: model.searchExcludeSources)
                        }
                    }

                    ForEach(activeFilters.normalizedKinds, id: \.self) { kind in
                        ActiveFilterChip(
                            text: String(localized: "类型：\(SearchKind.label(for: kind))", bundle: AppLanguage.currentBundle),
                            symbol: "tag",
                            tone: .accent
                        ) {
                            model.searchKinds = toggled(kind, in: model.searchKinds)
                        }
                    }

                    ForEach(activeFilters.normalizedExcludeKinds, id: \.self) { kind in
                        ActiveFilterChip(
                            text: String(localized: "排除类型：\(SearchKind.label(for: kind))", bundle: AppLanguage.currentBundle),
                            symbol: "minus.circle",
                            tone: .danger
                        ) {
                            model.searchExcludeKinds = toggled(kind, in: model.searchExcludeKinds)
                        }
                    }
                }
                .padding(.vertical, 1)
            }

            Button {
                model.clearAllSearchFilters()
            } label: {
                Text("全部清除")
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 3)
            }
            .buttonStyle(.plain)
            .help("清除所有项目、时间、来源与类型筛选")
            .accessibilityLabel("清除全部筛选")
        }
    }

    private var activeDateChipText: String {
        switch model.searchDateRange {
        case .all:
            return String(localized: "全部时间", bundle: AppLanguage.currentBundle)
        case .last7Days, .last30Days:
            return model.searchDateRange.title
        case .custom:
            let from = activeFilters.normalizedCustomFrom
            let to = activeFilters.normalizedCustomTo
            if let from, let to { return "\(from) ~ \(to)" }
            if let from { return "≥ \(from)" }
            if let to { return "≤ \(to)" }
            return String(localized: "自定义日期", bundle: AppLanguage.currentBundle)
        }
    }

    // MARK: - 主内容区

    @ViewBuilder
    private var content: some View {
        switch model.searchState {
        case .idle:
            idleStateView
        case .loading:
            if let cached = lastResponse, !cached.hits.isEmpty {
                resultList(cached, refreshing: true)
            } else {
                VStack(spacing: DS.Space.md) {
                    ProgressView()
                        .controlSize(.regular)
                    Text("正在检索本地知识库…")
                        .font(DS.Typo.sectionTitle)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .cardSurface()
            }
        case .unavailable:
            placeholder(
                symbol: "exclamationmark.triangle",
                title: String(localized: "未安装 / 未配置 sift", bundle: AppLanguage.currentBundle),
                detail: String(localized: "搜索需要本地 CLI。请先安装 sift，或在设置里指定可执行文件。", bundle: AppLanguage.currentBundle),
                actionTitle: String(localized: "前往设置", bundle: AppLanguage.currentBundle)
            ) { model.section = .settings }
        case let .failed(message):
            placeholder(
                symbol: "exclamationmark.triangle",
                title: String(localized: "搜索失败", bundle: AppLanguage.currentBundle),
                detail: message,
                actionTitle: String(localized: "重试", bundle: AppLanguage.currentBundle)
            ) { model.submitSearch() }
        case let .loaded(response):
            if response.hits.isEmpty {
                emptyResultView
            } else {
                resultList(response)
            }
        }
    }

    private var idleStateView: some View {
        VStack(spacing: DS.Space.lg) {
            Spacer(minLength: DS.Space.md)
            VStack(spacing: DS.Space.sm) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 28, weight: .light))
                    .foregroundStyle(Color.accentColor.opacity(0.8))
                    .frame(width: 52, height: 52)
                    .background(Color.accentColor.opacity(0.09), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                Text("搜索知识点与每日记录")
                    .font(DS.Typo.sectionTitle)
                Text("输入关键词后自动检索，支持中英文、多维筛选与排除条件。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                HStack(spacing: 4) {
                    Image(systemName: "lock.shield")
                        .font(.system(size: 10.5))
                    Text("本地只读检索 · 不联网、不写库")
                        .font(.system(size: 11.5))
                }
                .foregroundStyle(.tertiary)
                .padding(.top, 2)
            }

            if !model.savedSearches.isEmpty {
                VStack(spacing: DS.Space.sm) {
                    Text("已保存的搜索")
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(.secondary)
                    HStack(spacing: DS.Space.xs) {
                        ForEach(model.savedSearches.prefix(6)) { saved in
                            Button {
                                model.applySavedSearch(saved.id)
                                focusedField = .query
                            } label: {
                                HStack(spacing: 5) {
                                    Image(systemName: "bookmark.fill")
                                        .font(.system(size: 10))
                                        .foregroundStyle(Color.accentColor)
                                    Text(saved.name)
                                        .font(DS.Typo.caption)
                                        .lineLimit(1)
                                }
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(Color.primary.opacity(0.05), in: Capsule())
                                .overlay {
                                    Capsule().strokeBorder(Color.primary.opacity(0.08))
                                }
                            }
                            .buttonStyle(.plain)
                            .help("一键应用「\(saved.name)」的筛选组合")
                            .contextMenu {
                                Button("应用此筛选") {
                                    model.applySavedSearch(saved.id)
                                    focusedField = .query
                                }
                                Button("删除", role: .destructive) {
                                    model.deleteSavedSearch(saved.id)
                                }
                            }
                        }
                    }
                }
                .padding(.top, DS.Space.xs)
            }

            Spacer(minLength: DS.Space.md)

            HStack(spacing: DS.Space.md) {
                shortcutHint("⌘F", label: "聚焦搜索")
                shortcutHint("↑↓", label: "切换结果")
                shortcutHint("↩", label: "打开笔记")
                shortcutHint("Esc", label: "取消 / 清空")
            }
            .padding(.top, DS.Space.xs)
        }
        .padding(DS.Space.xl)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .cardSurface()
    }

    @ViewBuilder
    private var emptyResultView: some View {
        if hasAnyActiveFilter {
            let detailParts = [
                activeProject.map { String(localized: "项目「\($0)」", bundle: AppLanguage.currentBundle) },
                filterSummary.isEmpty ? nil : filterSummary,
            ].compactMap { $0 }.joined(separator: " · ")
            placeholder(
                symbol: "line.3.horizontal.decrease.circle",
                title: String(localized: "当前筛选条件下没有匹配内容", bundle: AppLanguage.currentBundle),
                detail: String(localized: "已启用筛选：\(detailParts)。可清除筛选或更换关键词重试。", bundle: AppLanguage.currentBundle),
                actionTitle: String(localized: "清除全部筛选", bundle: AppLanguage.currentBundle)
            ) { model.clearAllSearchFilters() }
        } else if model.searchScope != .all {
            placeholder(
                symbol: "tray",
                title: String(localized: "在「\(model.searchScope.title)」中没有找到相关内容", bundle: AppLanguage.currentBundle),
                detail: String(localized: "可切换到「全部」范围扩大检索，或换个关键词再试。", bundle: AppLanguage.currentBundle),
                actionTitle: String(localized: "切换到全部范围", bundle: AppLanguage.currentBundle)
            ) { model.searchScope = .all }
        } else {
            placeholder(
                symbol: "tray",
                title: String(localized: "没有找到相关内容", bundle: AppLanguage.currentBundle),
                detail: String(localized: "换个关键词，或缩短查询词再试。", bundle: AppLanguage.currentBundle)
            )
        }
    }

    private func shortcutHint(_ keys: String, label: LocalizedStringKey) -> some View {
        HStack(spacing: 5) {
            SearchKeycap(keys)
            Text(label)
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
        }
    }

    private func placeholder(
        symbol: String,
        title: String,
        detail: String,
        actionTitle: String? = nil,
        action: (() -> Void)? = nil
    ) -> some View {
        VStack(spacing: DS.Space.sm) {
            Image(systemName: symbol)
                .font(.system(size: 28, weight: .light))
                .foregroundStyle(.secondary)
                .frame(width: 48, height: 48)
                .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            Text(title).font(DS.Typo.sectionTitle)
            Text(detail)
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
                .textSelection(.enabled)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.pressableProminent)
                    .padding(.top, DS.Space.xs)
            }
        }
        .padding(DS.Space.xl)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .cardSurface()
    }

    // MARK: - 搜索结果列表与可点击分面

    private func resultList(_ response: SearchResponse, refreshing: Bool = false) -> some View {
        let kindFacets = SearchFilterOptions.orderedKindFacets(from: response.hits)
        let sourceFacets = SearchFilterOptions.orderedSourceFacets(from: response.hits)
        let needles = SearchHighlight.needles(for: model.searchQuery)

        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            // 结果摘要头：简洁单行，不再重复堆砌筛选文案
            HStack(spacing: DS.Space.sm) {
                Text("找到 \(response.hits.count) 条结果")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                if response.truncated {
                    Label("仅显示前 \(SearchCLI.resultLimit) 条", systemImage: "info.circle")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(DS.StatusColor.warn)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(DS.StatusColor.warn.opacity(0.12), in: Capsule())
                        .help("结果超过 \(SearchCLI.resultLimit) 条上限；可缩小关键词，或按时间 / 来源 / 类型 / 项目缩小范围")
                }
                Spacer(minLength: DS.Space.sm)
                HStack(spacing: DS.Space.sm) {
                    shortcutHint("↑↓", label: "选择")
                    shortcutHint("↩", label: "打开")
                    shortcutHint("Esc", label: "清空")
                }
            }

            // 可交互分面芯片：点击即可快速下钻或取消筛选
            if !kindFacets.isEmpty || (!sourceFacets.isEmpty && model.searchScope != .wiki) {
                facetChipsRow(kindFacets: kindFacets, sourceFacets: sourceFacets)
            }

            Divider()
                .opacity(0.6)

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: DS.Space.sm) {
                        ForEach(response.hits.indices, id: \.self) { index in
                            let hit = response.hits[index]
                            SearchResultRow(
                                hit: hit,
                                needles: needles,
                                activeProject: activeProject,
                                isSelected: selectionActive && selectedIndex == index,
                                onOpen: { model.openSearchHit(hit) },
                                onReveal: { model.revealSearchHit(hit) },
                                onSelectProject: { project in
                                    if SearchProjectFilter.matches(activeProject, project: project) {
                                        model.searchProject = nil
                                    } else {
                                        model.searchProject = project
                                    }
                                }
                            )
                            .id(hit.id)
                            .onTapGesture {
                                selectedIndex = index
                                selectionActive = true
                                model.openSearchHit(hit)
                            }
                            .contextMenu {
                                resultContextMenu(for: hit)
                            }
                        }
                    }
                    .padding(.vertical, DS.Space.xs)
                }
                .opacity(refreshing ? 0.6 : 1)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.14), value: refreshing)
                .onChange(of: selectedIndex) { _, index in
                    guard selectionActive, let index, response.hits.indices.contains(index) else { return }
                    if reduceMotion {
                        proxy.scrollTo(response.hits[index].id, anchor: .center)
                    } else {
                        withAnimation(.easeOut(duration: 0.12)) {
                            proxy.scrollTo(response.hits[index].id, anchor: .center)
                        }
                    }
                }
            }
        }
        .padding(DS.Space.lg)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .cardSurface(padding: 0)
    }

    private func facetChipsRow(
        kindFacets: [(key: String, count: Int)],
        sourceFacets: [(key: String, count: Int)]
    ) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: DS.Space.xs) {
                ForEach(kindFacets, id: \.key) { facet in
                    let selected = contains(facet.key, in: activeFilters.normalizedKinds)
                    FacetChipButton(
                        title: SearchKind.label(for: facet.key),
                        count: facet.count,
                        tint: SearchKindStyle.color(for: facet.key),
                        isSelected: selected
                    ) {
                        model.searchKinds = toggled(facet.key, in: model.searchKinds)
                    }
                    .help(selected ? "取消「\(SearchKind.label(for: facet.key))」类型筛选" : "仅看「\(SearchKind.label(for: facet.key))」类型")
                }

                if !kindFacets.isEmpty && !sourceFacets.isEmpty && model.searchScope != .wiki {
                    Divider()
                        .frame(height: 14)
                        .padding(.horizontal, 2)
                }

                if model.searchScope != .wiki {
                    ForEach(sourceFacets, id: \.key) { facet in
                        let selected = contains(facet.key, in: activeFilters.normalizedSources)
                        FacetChipButton(
                            title: facet.key,
                            count: facet.count,
                            tint: .secondary,
                            isSelected: selected
                        ) {
                            model.searchSources = toggled(facet.key, in: model.searchSources)
                        }
                        .help(selected ? "取消「\(facet.key)」来源筛选" : "仅看来自「\(facet.key)」的每日会话")
                    }
                }
            }
            .padding(.vertical, 1)
        }
    }

    @ViewBuilder
    private func resultContextMenu(for hit: SearchHit) -> some View {
        Button {
            model.openSearchHit(hit)
        } label: {
            Label("打开笔记", systemImage: "arrow.up.right.square")
        }
        Button {
            model.revealSearchHit(hit)
        } label: {
            Label("在 Finder 中显示", systemImage: "folder")
        }
        Button {
            copyToPasteboard(hit.path)
        } label: {
            Label("复制相对路径", systemImage: "doc.on.doc")
        }

        Divider()

        if !hit.projects.isEmpty {
            if hit.projects.count == 1, let project = hit.projects.first {
                Button("按项目「\(project)」筛选") {
                    model.searchProject = project
                }
            } else {
                Menu("按项目筛选") {
                    ForEach(hit.projects, id: \.self) { project in
                        Button(project) { model.searchProject = project }
                    }
                }
            }
        }

        if !hit.source.isEmpty && model.searchScope != .wiki {
            Button("仅看来源「\(hit.source)」") {
                model.searchSources = [hit.source]
            }
            Button("排除来源「\(hit.source)」") {
                if !contains(hit.source, in: model.searchExcludeSources) {
                    model.searchExcludeSources = toggled(hit.source, in: model.searchExcludeSources)
                }
            }
        }

        if !hit.kind.isEmpty {
            let label = SearchKind.label(for: hit.kind)
            Button("仅看类型「\(label)」") {
                model.searchKinds = [hit.kind]
            }
            Button("排除类型「\(label)」") {
                if !contains(hit.kind, in: model.searchExcludeKinds) {
                    model.searchExcludeKinds = toggled(hit.kind, in: model.searchExcludeKinds)
                }
            }
        }
    }

    // MARK: - 辅助方法与键盘监听

    private func contains(_ value: String, in values: [String]) -> Bool {
        values.contains { $0.lowercased() == value.lowercased() }
    }

    private func toggled(_ value: String, in values: [String]) -> [String] {
        var list = values
        if let index = list.firstIndex(where: { $0.lowercased() == value.lowercased() }) {
            list.remove(at: index)
        } else {
            list.append(value)
        }
        return list
    }

    private func facetLabel(_ title: String, count: Int) -> String {
        count > 0 ? "\(title)（\(count)）" : title
    }

    private func copyToPasteboard(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    private func resetSelection() {
        selectionActive = false
    }

    private func installEventMonitors() {
        installKeyMonitor()
        installMouseMonitor()
    }

    private func removeEventMonitors() {
        removeKeyMonitor()
        removeMouseMonitor()
    }

    private func installMouseMonitor() {
        guard mouseMonitor == nil else { return }
        mouseMonitor = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { event in
            guard model.section == .search else { return event }
            guard focusedField != nil else { return event }
            guard let window = event.window,
                  let editor = window.firstResponder as? NSTextView else {
                return event
            }
            let targetView: NSView = (editor.delegate as? NSView) ?? editor
            let pointInTarget = targetView.convert(event.locationInWindow, from: nil)
            if !targetView.bounds.insetBy(dx: -10, dy: -8).contains(pointInTarget) {
                focusedField = nil
                window.makeFirstResponder(nil)
            }
            return event
        }
    }

    private func removeMouseMonitor() {
        if let mouseMonitor {
            NSEvent.removeMonitor(mouseMonitor)
        }
        mouseMonitor = nil
    }

    private func installKeyMonitor() {
        guard keyMonitor == nil else { return }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard model.section == .search else { return event }
            // 弹窗或日历选择器展开时不拦截键盘，避免误触打开笔记或清空查询
            guard !showSaveSearchPrompt, !showFromDatePicker, !showToDatePicker else { return event }

            let modifiers = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
            // ⌘F：随时聚焦回主搜索框
            if modifiers == .command,
               event.charactersIgnoringModifiers?.lowercased() == "f" {
                focusedField = .query
                return nil
            }

            let blocking = event.modifierFlags.intersection([.command, .control, .option])
            guard blocking.isEmpty else { return event }

            // 自定义日期输入框编辑态不接管方向键 / 回车 / Esc
            if focusedField == .customFrom || focusedField == .customTo {
                return event
            }

            switch event.keyCode {
            case 125: // ↓
                moveSelection(delta: 1)
                return nil
            case 126: // ↑
                moveSelection(delta: -1)
                return nil
            case 36, 76: // Return / 小键盘 Enter：仅选中态接管，否则交回搜索框提交查询
                guard selectionActive, let index = selectedIndex,
                      hits.indices.contains(index) else { return event }
                model.openSearchHit(hits[index])
                return nil
            case 53: // Esc：优先取消列表选中态，否则清空关键词并聚焦搜索框
                if selectionActive {
                    selectionActive = false
                    return nil
                }
                if !model.searchQuery.isEmpty {
                    model.clearSearch()
                    focusedField = .query
                    return nil
                }
                return event
            default:
                return event
            }
        }
    }

    private func removeKeyMonitor() {
        if let keyMonitor {
            NSEvent.removeMonitor(keyMonitor)
        }
        keyMonitor = nil
    }

    private func moveSelection(delta: Int) {
        let current = hits
        guard !current.isEmpty else { return }
        selectedIndex = SearchSelection.move(
            current: selectionActive ? selectedIndex : nil,
            delta: delta,
            count: current.count
        )
        selectionActive = true
    }
}

// MARK: - 类型语义色彩

private enum SearchKindStyle {
    static func color(for kind: String) -> Color {
        switch kind.lowercased() {
        case "concept": .indigo
        case "entity": .teal
        case "skill": .purple
        case "synthesis": .blue
        case "session": .orange
        case "todo": .green
        case "daily-source": .cyan
        default: .secondary
        }
    }
}

// MARK: - 胶囊筛选菜单（原生 Menu 直接承载点击 + 外层胶囊装饰）

private struct FilterPillMenu<MenuContent: View>: View {
    let title: String
    let symbol: String
    var isActive: Bool = false
    var excludeCount: Int = 0
    var hasWarning: Bool = false
    var isDisabled: Bool = false
    @ViewBuilder let menuContent: () -> MenuContent

    @State private var hovering = false

    private var foreground: Color {
        if hasWarning { return DS.StatusColor.fail }
        if isActive { return Color.accentColor }
        return Color.primary.opacity(0.88)
    }

    private var backgroundColor: Color {
        if hasWarning { return DS.StatusColor.fail.opacity(hovering ? 0.16 : 0.11) }
        if isActive { return Color.accentColor.opacity(hovering ? 0.17 : 0.12) }
        return Color(nsColor: .controlBackgroundColor).opacity(hovering ? 1 : 0.88)
    }

    private var borderColor: Color {
        if hasWarning { return DS.StatusColor.fail.opacity(0.42) }
        if isActive { return Color.accentColor.opacity(0.38) }
        return Color.primary.opacity(hovering ? 0.18 : 0.1)
    }

    var body: some View {
        HStack(spacing: 4) {
            Menu {
                menuContent()
            } label: {
                Label {
                    Text(title)
                        .font(.system(size: 12, weight: isActive ? .semibold : .medium))
                        .lineLimit(1)
                        .truncationMode(.tail)
                } icon: {
                    Image(systemName: symbol)
                        .font(.system(size: 11, weight: .medium))
                }
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .foregroundStyle(foreground)
            .tint(foreground)

            if excludeCount > 0 {
                Text("-\(excludeCount)")
                    .font(.system(size: 10, weight: .bold))
                    .monospacedDigit()
                    .foregroundStyle(.white)
                    .padding(.horizontal, 4.5)
                    .padding(.vertical, 1)
                    .background(DS.StatusColor.fail.opacity(0.85), in: Capsule())
                    .allowsHitTesting(false)
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(backgroundColor, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                .strokeBorder(borderColor, lineWidth: 1)
        }
        .shadow(color: .black.opacity(isActive || isDisabled ? 0 : 0.03), radius: 1, y: 0.5)
        .opacity(isDisabled ? 0.45 : 1)
        .onHover { hovering = !isDisabled && $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
        .disabled(isDisabled)
    }
}

// MARK: - 已激活筛选芯片

private struct ActiveFilterChip: View {
    enum Tone {
        case accent
        case danger

        var color: Color {
            switch self {
            case .accent: .accentColor
            case .danger: DS.StatusColor.fail
            }
        }
    }

    let text: String
    let symbol: String
    var tone: Tone = .accent
    let onRemove: () -> Void

    @State private var hovering = false

    var body: some View {
        HStack(spacing: 4) {
            Image(systemName: symbol)
                .font(.system(size: 10, weight: .medium))
            Text(text)
                .font(.system(size: 11.5, weight: .medium))
                .lineLimit(1)
            Button(action: onRemove) {
                Image(systemName: "xmark")
                    .font(.system(size: 9, weight: .bold))
                    .padding(2)
            }
            .buttonStyle(.plain)
            .help("移除「\(text)」")
            .accessibilityLabel("移除筛选 \(text)")
        }
        .foregroundStyle(tone.color)
        .padding(.leading, 8)
        .padding(.trailing, 5)
        .padding(.vertical, 3)
        .background(tone.color.opacity(hovering ? 0.16 : 0.11), in: Capsule())
        .overlay {
            Capsule().strokeBorder(tone.color.opacity(0.28), lineWidth: 1)
        }
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
    }
}

// MARK: - 可点击分面统计芯片

private struct FacetChipButton: View {
    let title: String
    let count: Int
    let tint: Color
    let isSelected: Bool
    let action: () -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Circle()
                    .fill(isSelected ? Color.accentColor : tint.opacity(0.8))
                    .frame(width: 5.5, height: 5.5)
                Text(title)
                    .font(.system(size: 11.5, weight: isSelected ? .semibold : .medium))
                Text("\(count)")
                    .font(.system(size: 11, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(isSelected ? Color.accentColor.opacity(0.85) : .secondary)
            }
            .foregroundStyle(isSelected ? Color.accentColor : .primary.opacity(0.85))
            .padding(.horizontal, 8)
            .padding(.vertical, 3.5)
            .background(
                isSelected
                    ? Color.accentColor.opacity(0.14)
                    : Color.primary.opacity(hovering ? 0.08 : 0.045),
                in: Capsule()
            )
            .overlay {
                Capsule().strokeBorder(
                    isSelected ? Color.accentColor.opacity(0.4) : Color.primary.opacity(hovering ? 0.12 : 0.06),
                    lineWidth: 1
                )
            }
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
    }
}

// MARK: - 键盘快捷键键帽

private struct SearchKeycap: View {
    let text: String

    init(_ text: String) {
        self.text = text
    }

    var body: some View {
        Text(text)
            .font(.system(size: 10.5, weight: .medium, design: .rounded))
            .monospacedDigit()
            .foregroundStyle(.secondary)
            .padding(.horizontal, 5)
            .padding(.vertical, 1.5)
            .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08), lineWidth: 0.75)
            }
    }
}

// MARK: - 搜索结果行

private struct SearchResultRow: View {
    let hit: SearchHit
    let needles: [String]
    var activeProject: String? = nil
    var isSelected: Bool = false
    var onOpen: (() -> Void)? = nil
    var onReveal: (() -> Void)? = nil
    var onSelectProject: ((String) -> Void)? = nil

    @State private var hovering = false
    @State private var copiedPath = false
    @State private var copyResetTask: Task<Void, Never>?

    private var kindColor: Color {
        SearchKindStyle.color(for: hit.kind)
    }

    private var showActions: Bool {
        hovering || isSelected
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs + 2) {
            // 标题行：类型语义徽标 + 高亮标题 + 来源与日期
            HStack(spacing: DS.Space.sm) {
                Text(SearchKind.label(for: hit.kind))
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(kindColor.opacity(0.14), in: Capsule())
                    .foregroundStyle(kindColor)
                highlightedText(hit.title, fontSize: 13, baseWeight: .medium)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: DS.Space.sm)
                if !hit.source.isEmpty {
                    Text(hit.source)
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1.5)
                        .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                }
                let dateText = hit.day.isEmpty ? hit.updated : hit.day
                if !dateText.isEmpty {
                    Text(dateText)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }

            // 命中摘要
            if !hit.snippet.isEmpty {
                highlightedText(hit.snippet, fontSize: 12.5, baseWeight: .regular)
                    .lineLimit(3)
                    .lineSpacing(2)
                    .foregroundStyle(.primary.opacity(0.9))
            }

            // 项目标签（可点击一键筛选）
            if !hit.projects.isEmpty {
                projectTags
            }

            // 底部路径与零抖动快捷操作区
            HStack(spacing: DS.Space.sm) {
                HStack(spacing: 4) {
                    Image(systemName: "doc.text")
                        .font(.system(size: 10))
                        .foregroundStyle(.tertiary)
                    Text(hit.path)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.tertiary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                Spacer(minLength: DS.Space.sm)
                HStack(spacing: 6) {
                    rowActionButton(
                        symbol: copiedPath ? "checkmark" : "doc.on.doc",
                        tint: copiedPath ? DS.StatusColor.ok : .secondary,
                        help: copiedPath ? String(localized: "已复制路径", bundle: AppLanguage.currentBundle) : String(localized: "复制相对路径", bundle: AppLanguage.currentBundle)
                    ) {
                        copyPath()
                    }
                    if let onReveal {
                        rowActionButton(
                            symbol: "folder",
                            tint: .secondary,
                            help: String(localized: "在 Finder 中显示", bundle: AppLanguage.currentBundle)
                        ) {
                            onReveal()
                        }
                    }
                    if let onOpen {
                        rowActionButton(
                            symbol: "arrow.up.right.square",
                            tint: .secondary,
                            help: String(localized: "打开笔记", bundle: AppLanguage.currentBundle)
                        ) {
                            onOpen()
                        }
                    }
                }
                .opacity(showActions ? 1 : 0)
                .allowsHitTesting(showActions)
            }
        }
        .padding(.horizontal, DS.Space.md)
        .padding(.vertical, DS.Space.sm + 3)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            isSelected
                ? Color.accentColor.opacity(0.12)
                : Color.primary.opacity(hovering ? 0.055 : 0.028),
            in: RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.well, style: .continuous)
                .strokeBorder(
                    isSelected
                        ? Color.accentColor.opacity(0.55)
                        : (hovering ? Color.primary.opacity(0.11) : Color.primary.opacity(0.045)),
                    lineWidth: isSelected ? 1.25 : 1
                )
        }
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
        .onDisappear { copyResetTask?.cancel() }
    }

    private func rowActionButton(
        symbol: String,
        tint: Color,
        help: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(tint)
                .frame(width: 22, height: 20)
                .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
        }
        .buttonStyle(.plain)
        .help(help)
        .accessibilityLabel(help)
    }

    private func copyPath() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(hit.path, forType: .string)
        copiedPath = true
        copyResetTask?.cancel()
        copyResetTask = Task {
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled else { return }
            copiedPath = false
        }
    }

    private var projectTags: some View {
        let visible = Array(hit.projects.prefix(4))
        let hidden = Array(hit.projects.dropFirst(4))
        return HStack(spacing: DS.Space.xs) {
            Image(systemName: "folder")
                .font(.system(size: 10))
                .foregroundStyle(.secondary)
            ForEach(Array(visible.enumerated()), id: \.offset) { _, project in
                let isFiltered = SearchProjectFilter.matches(activeProject, project: project)
                Button {
                    onSelectProject?(project)
                } label: {
                    Text(project)
                        .font(.system(size: 10.5, weight: isFiltered ? .semibold : .medium))
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .padding(.horizontal, 6.5)
                        .padding(.vertical, 2)
                        .background(
                            isFiltered ? Color.accentColor.opacity(0.15) : Color.secondary.opacity(0.11),
                            in: Capsule()
                        )
                        .foregroundStyle(isFiltered ? Color.accentColor : .secondary)
                }
                .buttonStyle(.plain)
                .help(isFiltered ? "点击取消项目「\(project)」筛选" : "点击按项目「\(project)」筛选")
                .accessibilityLabel("项目 \(project)")
            }
            if !hidden.isEmpty {
                let more = hidden.joined(separator: "、")
                Text("+\(hidden.count)")
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.secondary.opacity(0.11), in: Capsule())
                    .foregroundStyle(.secondary)
                    .help("更多项目：\(more)")
                    .accessibilityLabel("更多项目：\(more)")
            }
        }
        .accessibilityElement(children: .contain)
    }

    private func highlightedText(
        _ raw: String,
        fontSize: CGFloat,
        baseWeight: Font.Weight
    ) -> Text {
        var attributed = AttributedString(raw)
        attributed.font = .system(size: fontSize, weight: baseWeight)
        let source = raw as NSString
        let length = source.length
        for needle in needles {
            let lower = needle.lowercased()
            guard !lower.isEmpty else { continue }
            var searchRange = NSRange(location: 0, length: length)
            while searchRange.location < length {
                let found = source.range(of: lower, options: [.caseInsensitive], range: searchRange)
                if found.location == NSNotFound { break }
                if let stringRange = Range(found, in: raw),
                   let lowerBound = AttributedString.Index(stringRange.lowerBound, within: attributed),
                   let upperBound = AttributedString.Index(stringRange.upperBound, within: attributed) {
                    attributed[lowerBound..<upperBound].foregroundColor = .accentColor
                    attributed[lowerBound..<upperBound].backgroundColor = Color.accentColor.opacity(0.12)
                    attributed[lowerBound..<upperBound].font = .system(size: fontSize, weight: .semibold)
                }
                let next = found.location + max(found.length, 1)
                searchRange = NSRange(location: next, length: length - next)
            }
        }
        return Text(attributed)
    }
}
