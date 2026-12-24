import AppKit
import SwiftUI

struct SearchView: View {
    @EnvironmentObject private var model: AppModel
    @FocusState private var searchFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            header
            searchBar
            content
        }
        .padding(DS.Space.xl)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .onAppear { searchFocused = true }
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
                    .foregroundStyle(.secondary)
                TextField("搜索 Wiki 与每日笔记…", text: $model.searchQuery)
                    .textFieldStyle(.plain)
                    .font(DS.Typo.body)
                    .focused($searchFocused)
                    .onSubmit { model.submitSearch() }
                if !model.searchQuery.isEmpty {
                    Button {
                        model.clearSearch()
                        searchFocused = true
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("清空搜索")
                }
            }
            .padding(.horizontal, DS.Space.sm)
            .padding(.vertical, DS.Space.xs + 2)
            .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: DS.Radius.control))

            Picker("范围", selection: $model.searchScope) {
                ForEach(SearchScope.allCases) { scope in
                    Text(scope.title).tag(scope)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(width: 230)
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
            VStack(spacing: DS.Space.md) {
                ProgressView()
                Text("正在搜索…").font(DS.Typo.sectionTitle)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .cardSurface()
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
                placeholder(
                    symbol: "tray",
                    title: "没有找到相关内容",
                    detail: "换个关键词，或切换搜索范围再试。"
                )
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

    private func resultList(_ response: SearchResponse) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack {
                Text("找到 \(response.hits.count) 条结果")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                if response.truncated {
                    Text("最多显示 \(SearchCLI.resultLimit) 条，可缩小关键词")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.orange)
                }
                Spacer()
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: DS.Space.sm) {
                    ForEach(response.hits) { hit in
                        SearchResultRow(hit: hit, needles: SearchHighlight.needles(for: model.searchQuery))
                            .onTapGesture { model.openSearchHit(hit) }
                            .contextMenu {
                                Button("打开笔记") { model.openSearchHit(hit) }
                                Button("在 Finder 中显示") { model.revealSearchHit(hit) }
                            }
                    }
                }
                .padding(.vertical, DS.Space.xs)
            }
        }
        .padding(DS.Space.lg)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .cardSurface(padding: 0)
    }
}

private struct SearchResultRow: View {
    let hit: SearchHit
    let needles: [String]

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
                }
                if !hit.source.isEmpty {
                    Text(hit.source)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                }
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
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.control))
        .contentShape(Rectangle())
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
