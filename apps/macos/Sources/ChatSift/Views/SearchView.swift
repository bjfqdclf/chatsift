import AppKit
import SwiftUI

struct SearchView: View {
    @EnvironmentObject private var model: AppModel
    @FocusState private var searchFocused: Bool
    @State private var selectedIndex: Int?
    @State private var selectionActive = false
    @State private var keyMonitor: Any?
    @State private var lastResponse: SearchResponse?

    private var hits: [SearchHit] {
        model.searchState.response?.hits ?? []
    }

    private var activeProject: String? {
        guard let value = model.searchProject?.trimmingCharacters(in: .whitespacesAndNewlines),
              !value.isEmpty else { return nil }
        return value
    }

    private var projectOptions: [String] {
        SearchProjectFilter.options(
            from: lastResponse?.hits ?? [],
            dictionary: model.searchProjectDictionary
        )
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            header
            searchBar
            content
        }
        .padding(DS.Space.xl)
        .frame(maxWidth: DS.Layout.contentMaxWidth, maxHeight: .infinity, alignment: .topLeading)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .onAppear {
            searchFocused = true
            installKeyMonitor()
            model.refreshProjectDictionary()
        }
        .onDisappear { removeKeyMonitor() }
        .onChange(of: model.searchQuery) { _, query in
            resetSelection()
            if query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                lastResponse = nil
            }
        }
        .onChange(of: model.searchScope) { _, _ in resetSelection() }
        .onChange(of: model.searchProject) { _, _ in resetSelection() }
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

    private var header: some View {
        HStack(spacing: DS.Space.sm) {
            CardHeader("搜索", symbol: "magnifyingglass")
            Spacer()
            Text("本地只读检索 Wiki 与每日笔记，不联网、不写库")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var searchBar: some View {
        HStack(spacing: DS.Space.sm) {
            HStack(spacing: DS.Space.xs) {
                Image(systemName: "magnifyingglass")
                    .foregroundStyle(searchFocused ? Color.accentColor : .secondary)
                TextField("搜索 Wiki 与每日笔记…", text: $model.searchQuery)
                    .textFieldStyle(.plain)
                    .font(DS.Typo.body)
                    .focused($searchFocused)
                    .onSubmit { model.submitSearch() }
                if model.searchState == .loading {
                    ProgressView()
                        .controlSize(.small)
                        .scaleEffect(0.75)
                }
                if !model.searchQuery.isEmpty {
                    Button {
                        model.clearSearch()
                        searchFocused = true
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("清空搜索（Esc）")
                }
            }
            .padding(.horizontal, DS.Space.sm + 2)
            .padding(.vertical, DS.Space.xs + 3)
            .background(Color.primary.opacity(0.055), in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .strokeBorder(searchFocused ? Color.accentColor.opacity(0.6) : Color.primary.opacity(0.08), lineWidth: searchFocused ? 1.5 : 1)
            }
            .animation(.easeOut(duration: 0.14), value: searchFocused)

            Picker("范围", selection: $model.searchScope) {
                ForEach(SearchScope.allCases) { scope in
                    Text(scope.title).tag(scope)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(width: 230)

            projectMenu
        }
    }

    private var projectMenu: some View {
        HStack(spacing: DS.Space.xs) {
            Menu {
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
            } label: {
                Label(activeProject.map { "项目：\($0)" } ?? "全部项目", systemImage: "folder")
                    .font(DS.Typo.caption)
                    .lineLimit(1)
            }
            .menuStyle(.borderlessButton)
            .fixedSize(horizontal: true, vertical: false)
            .help("按项目筛选搜索结果")
            .accessibilityLabel(activeProject.map { "项目筛选：\($0)" } ?? "项目筛选：全部项目")

            if activeProject != nil {
                Button {
                    model.searchProject = nil
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .help("清除项目筛选")
                .accessibilityLabel("清除项目筛选")
            }
        }
    }

    @ViewBuilder
    private var content: some View {
        switch model.searchState {
        case .idle:
            placeholder(
                symbol: "magnifyingglass",
                title: "搜索知识点与每日记录",
                detail: "输入关键词后自动搜索；中文与英文均可，按回车立即搜索。"
            )
        case .loading:
            if let cached = lastResponse, !cached.hits.isEmpty {
                resultList(cached, refreshing: true)
            } else {
                VStack(spacing: DS.Space.md) {
                    ProgressView()
                    Text("正在搜索…").font(DS.Typo.sectionTitle)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .cardSurface()
            }
        case .unavailable:
            placeholder(
                symbol: "exclamationmark.triangle",
                title: "未安装 / 未配置 sift",
                detail: "搜索需要本地 CLI。请先安装 sift，或在设置里指定可执行文件。",
                actionTitle: "前往设置"
            ) { model.section = .settings }
        case let .failed(message):
            placeholder(
                symbol: "exclamationmark.triangle",
                title: "搜索失败",
                detail: message,
                actionTitle: "重试"
            ) { model.submitSearch() }
        case let .loaded(response):
            if response.hits.isEmpty {
                if let active = activeProject {
                    placeholder(
                        symbol: "tray",
                        title: "没有找到相关内容",
                        detail: "当前按项目「\(active)」筛选；可清除筛选或换个关键词再试。",
                        actionTitle: "清除项目筛选"
                    ) { model.searchProject = nil }
                } else {
                    placeholder(
                        symbol: "tray",
                        title: "没有找到相关内容",
                        detail: "换个关键词，或切换搜索范围再试。"
                    )
                }
            } else {
                resultList(response)
            }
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
                .font(.system(size: 30))
                .foregroundStyle(.secondary)
            Text(title).font(DS.Typo.sectionTitle)
            Text(detail)
                .font(DS.Typo.body)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .textSelection(.enabled)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.pressableProminent)
            }
        }
        .padding(DS.Space.xl)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .cardSurface()
    }

    private func resultList(_ response: SearchResponse, refreshing: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack {
                Text("找到 \(response.hits.count) 条结果")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                if response.truncated {
                    Text("最多显示 \(SearchCLI.resultLimit) 条，可缩小关键词")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.orange)
                }
                if let active = activeProject {
                    Text("项目：\(active)")
                        .font(DS.Typo.caption)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.accentColor.opacity(0.12), in: Capsule())
                        .foregroundStyle(Color.accentColor)
                        .help("当前只显示该项目下的命中")
                        .accessibilityLabel("当前项目筛选：\(active)")
                    Button("清除筛选") { model.searchProject = nil }
                        .buttonStyle(.plain)
                        .font(DS.Typo.caption)
                        .foregroundStyle(Color.accentColor)
                        .help("清除项目筛选")
                        .accessibilityLabel("清除项目筛选")
                }
                Spacer()
                Text("↑↓ 选择 · 回车打开 · Esc 清空")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: DS.Space.sm) {
                        ForEach(response.hits.indices, id: \.self) { index in
                            let hit = response.hits[index]
                            SearchResultRow(
                                hit: hit,
                                needles: SearchHighlight.needles(for: model.searchQuery),
                                isSelected: selectionActive && selectedIndex == index,
                                onReveal: { model.revealSearchHit(hit) }
                            )
                            .id(hit.id)
                            .onTapGesture {
                                selectedIndex = index
                                selectionActive = true
                                model.openSearchHit(hit)
                            }
                            .contextMenu {
                                Button("打开笔记") { model.openSearchHit(hit) }
                                Button("在 Finder 中显示") { model.revealSearchHit(hit) }
                            }
                        }
                    }
                    .padding(.vertical, DS.Space.xs)
                }
                .opacity(refreshing ? 0.65 : 1)
                .animation(.easeOut(duration: 0.14), value: refreshing)
                .onChange(of: selectedIndex) { _, index in
                    guard selectionActive, let index, response.hits.indices.contains(index) else { return }
                    withAnimation(.easeOut(duration: 0.12)) {
                        proxy.scrollTo(response.hits[index].id, anchor: .center)
                    }
                }
            }
        }
        .padding(DS.Space.lg)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .cardSurface(padding: 0)
    }

    private func resetSelection() {
        selectionActive = false
    }

    private func installKeyMonitor() {
        guard keyMonitor == nil else { return }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard model.section == .search else { return event }
            let blocking = event.modifierFlags.intersection([.command, .control, .option])
            guard blocking.isEmpty else { return event }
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
                    searchFocused = true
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

private struct SearchResultRow: View {
    let hit: SearchHit
    let needles: [String]
    var isSelected: Bool = false
    var onReveal: (() -> Void)? = nil

    @State private var hovering = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.xs) {
                Text(SearchKind.label(for: hit.kind))
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.accentColor.opacity(0.14), in: Capsule())
                    .foregroundStyle(Color.accentColor)
                Text(hit.title)
                    .font(DS.Typo.rowTitle)
                    .lineLimit(1)
                Spacer()
                let dateText = hit.day.isEmpty ? hit.updated : hit.day
                if !dateText.isEmpty {
                    Text(dateText)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
                if !hit.source.isEmpty {
                    Text(hit.source)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                }
                if (hovering || isSelected), let onReveal {
                    Button(action: onReveal) {
                        Image(systemName: "folder")
                            .font(.system(size: 11.5))
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.borderless)
                    .help("在 Finder 中显示")
                    .accessibilityLabel("在 Finder 中显示")
                }
            }
            if !hit.projects.isEmpty {
                projectTags
            }
            if !hit.snippet.isEmpty {
                highlightedSnippet
                    .font(DS.Typo.body)
                    .lineLimit(3)
                    .foregroundStyle(.primary)
            }
            Text(hit.path)
                .font(DS.Typo.mono)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
        }
        .padding(DS.Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            isSelected
                ? Color.accentColor.opacity(0.14)
                : Color.primary.opacity(hovering ? 0.065 : 0.035),
            in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                .strokeBorder(
                    isSelected
                        ? Color.accentColor.opacity(0.55)
                        : (hovering ? Color.primary.opacity(0.12) : Color.clear),
                    lineWidth: 1
                )
        }
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: hovering)
    }

    private var projectTags: some View {
        let visible = Array(hit.projects.prefix(4))
        let hidden = Array(hit.projects.dropFirst(4))
        return HStack(spacing: DS.Space.xs) {
            Image(systemName: "folder")
                .font(.system(size: 10.5))
                .foregroundStyle(.secondary)
            ForEach(Array(visible.enumerated()), id: \.offset) { _, project in
                Text(project)
                    .font(.system(size: 10.5, weight: .medium))
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.secondary.opacity(0.12), in: Capsule())
                    .foregroundStyle(.secondary)
                    .help("项目：\(project)")
                    .accessibilityLabel("项目 \(project)")
            }
            if !hidden.isEmpty {
                let more = hidden.joined(separator: "、")
                Text("+\(hidden.count)")
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.secondary.opacity(0.12), in: Capsule())
                    .foregroundStyle(.secondary)
                    .help("更多项目：\(more)")
                    .accessibilityLabel("更多项目：\(more)")
            }
        }
        .accessibilityElement(children: .contain)
    }

    private var highlightedSnippet: Text {
        var attributed = AttributedString(hit.snippet)
        let source = hit.snippet as NSString
        let length = source.length
        for needle in needles {
            let lower = needle.lowercased()
            guard !lower.isEmpty else { continue }
            var searchRange = NSRange(location: 0, length: length)
            while searchRange.location < length {
                let found = source.range(of: lower, options: [.caseInsensitive], range: searchRange)
                if found.location == NSNotFound { break }
                if let stringRange = Range(found, in: hit.snippet),
                   let lowerBound = AttributedString.Index(stringRange.lowerBound, within: attributed),
                   let upperBound = AttributedString.Index(stringRange.upperBound, within: attributed) {
                    attributed[lowerBound..<upperBound].foregroundColor = .accentColor
                    attributed[lowerBound..<upperBound].font = .system(size: 12.5, weight: .semibold)
                }
                let next = found.location + max(found.length, 1)
                searchRange = NSRange(location: next, length: length - next)
            }
        }
        return Text(attributed)
    }
}
