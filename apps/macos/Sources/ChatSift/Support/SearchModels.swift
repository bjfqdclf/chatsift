import Foundation

/// 搜索范围：与 CLI `--scope` 取值一一对应。
enum SearchScope: String, CaseIterable, Identifiable, Equatable {
    case all
    case wiki
    case daily

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: "全部"
        case .wiki: "Wiki"
        case .daily: "每日笔记"
        }
    }
}

/// 一条统一的搜索结果，字段与 `sift search --json` 的 hit 一一对应。
struct SearchHit: Decodable, Equatable, Identifiable {
    var scope: String
    var path: String
    var title: String
    var kind: String
    var source: String
    var day: String
    var updated: String
    var score: Int
    var snippet: String
    /// 命中页 / 每日笔记的项目名（保留服务端原始写法与顺序）；旧 JSON 缺失时为 `[]`。
    var projects: [String]

    var id: String { path }

    enum CodingKeys: String, CodingKey {
        case scope, path, title, kind, source, day, updated, score, snippet, projects
    }

    init(
        scope: String,
        path: String,
        title: String,
        kind: String,
        source: String,
        day: String,
        updated: String,
        score: Int,
        snippet: String,
        projects: [String] = []
    ) {
        self.scope = scope
        self.path = path
        self.title = title
        self.kind = kind
        self.source = source
        self.day = day
        self.updated = updated
        self.score = score
        self.snippet = snippet
        self.projects = projects
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        scope = try container.decode(String.self, forKey: .scope)
        path = try container.decode(String.self, forKey: .path)
        title = try container.decode(String.self, forKey: .title)
        kind = try container.decode(String.self, forKey: .kind)
        source = try container.decode(String.self, forKey: .source)
        day = try container.decode(String.self, forKey: .day)
        updated = try container.decode(String.self, forKey: .updated)
        score = try container.decode(Int.self, forKey: .score)
        snippet = try container.decode(String.self, forKey: .snippet)
        if let decoded = try? container.decodeIfPresent(SearchProjectList.self, forKey: .projects) {
            projects = decoded.values
        } else {
            projects = []
        }
    }
}

/// 容错解析 `projects`：非数组 / null / 缺失 → 空列表；数组内只保留非空字符串。
private struct SearchProjectList: Decodable {
    var values: [String]

    init(from decoder: Decoder) throws {
        var container = try decoder.unkeyedContainer()
        var result: [String] = []
        while !container.isAtEnd {
            let raw = try container.decode(SearchProjectValue.self)
            if case let .string(value) = raw {
                let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
                if !trimmed.isEmpty {
                    result.append(value)
                }
            }
        }
        values = result
    }
}

private enum SearchProjectValue: Decodable {
    case string(String)
    case other

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let value = try? container.decode(String.self) {
            self = .string(value)
        } else {
            self = .other
        }
    }
}

/// `sift search --json` 顶层结构；`truncated` 缺省为 false。
struct SearchResponse: Decodable, Equatable {
    var query: String
    var scope: String
    var hits: [SearchHit]
    var truncated: Bool

    enum CodingKeys: String, CodingKey {
        case query, scope, hits, truncated
    }

    init(query: String, scope: String, hits: [SearchHit], truncated: Bool = false) {
        self.query = query
        self.scope = scope
        self.hits = hits
        self.truncated = truncated
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        query = try container.decode(String.self, forKey: .query)
        scope = try container.decode(String.self, forKey: .scope)
        hits = try container.decode([SearchHit].self, forKey: .hits)
        truncated = try container.decodeIfPresent(Bool.self, forKey: .truncated) ?? false
    }
}

/// 搜索结果页的状态。
enum SearchState: Equatable {
    case idle
    case loading
    case loaded(SearchResponse)
    case failed(String)
    case unavailable

    var isLoading: Bool {
        if case .loading = self { return true }
        return false
    }

    var response: SearchResponse? {
        if case let .loaded(response) = self { return response }
        return nil
    }

    var errorMessage: String? {
        if case let .failed(message) = self { return message }
        return nil
    }

    var isUnavailable: Bool {
        if case .unavailable = self { return true }
        return false
    }
}

/// 类型徽标文案。
enum SearchKind {
    static func label(for kind: String) -> String {
        switch kind {
        case "concept": "概念"
        case "entity": "实体"
        case "skill": "技能"
        case "synthesis": "合成"
        case "session": "每日笔记"
        case "todo": "待办"
        case "daily-source": "日汇总"
        default: "其他"
        }
    }
}

/// 搜索日期窗口：全部 / 最近 7 天 / 最近 30 天（均含今天，按本地日历闭区间）。
enum SearchDateRange: String, CaseIterable, Identifiable, Equatable {
    case all
    case last7Days
    case last30Days

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: "全部时间"
        case .last7Days: "最近 7 天"
        case .last30Days: "最近 30 天"
        }
    }

    /// 闭区间 `from` / `to`（POSIX `yyyy-MM-dd`）；全部时间返回 `nil`。
    func bounds(
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> (from: String, to: String)? {
        let dayOffset: Int
        switch self {
        case .all:
            return nil
        case .last7Days:
            dayOffset = 6
        case .last30Days:
            dayOffset = 29
        }
        let startOfToday = calendar.startOfDay(for: today)
        guard let fromDate = calendar.date(byAdding: .day, value: -dayOffset, to: startOfToday) else {
            return nil
        }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.dateFormat = "yyyy-MM-dd"
        return (formatter.string(from: fromDate), formatter.string(from: startOfToday))
    }
}

/// 搜索页的日期 / 来源 / 类型筛选值（仅内存状态，不持久化）。
struct SearchFilters: Equatable {
    var dateRange: SearchDateRange = .all
    var source: String? = nil
    var kind: String? = nil

    var normalizedSource: String? {
        guard let source else { return nil }
        let trimmed = source.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    var normalizedKind: String? {
        guard let kind else { return nil }
        let trimmed = kind.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    var hasFacetFilters: Bool {
        dateRange != .all || normalizedSource != nil || normalizedKind != nil
    }
}

/// 搜索结果页的筛选选项与摘要纯逻辑。
enum SearchFilterOptions {
    static let commonSources = ["claude", "codex", "opencode", "gemini"]
    static let wikiKinds = ["concept", "entity", "skill", "synthesis"]
    static let dailyKinds = ["session", "todo", "daily-source"]
    static let allKinds = wikiKinds + dailyKinds

    /// 按范围返回允许的类型（all 7 / wiki 4 / daily 3）。
    static func kinds(for scope: SearchScope) -> [String] {
        switch scope {
        case .all: allKinds
        case .wiki: wikiKinds
        case .daily: dailyKinds
        }
    }

    /// 来源候选：常见来源 + 当前响应命中的非空 source，去空白并大小写不敏感去重保序。
    static func sources(from hits: [SearchHit]) -> [String] {
        var seen = Set<String>()
        var result: [String] = []
        func append(_ raw: String) {
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return }
            if seen.insert(trimmed.lowercased()).inserted {
                result.append(trimmed)
            }
        }
        commonSources.forEach(append)
        for hit in hits {
            append(hit.source)
        }
        return result
    }

    static func hasActiveFilters(_ filters: SearchFilters, project: String? = nil) -> Bool {
        if filters.hasFacetFilters { return true }
        guard let project else { return false }
        return !project.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// 可读筛选摘要片段；无筛选返回空数组。
    static func summaryParts(
        for filters: SearchFilters,
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> [String] {
        var parts: [String] = []
        if filters.dateRange != .all {
            if let bounds = filters.dateRange.bounds(today: today, calendar: calendar) {
                parts.append("时间：\(filters.dateRange.title)（\(bounds.from) ~ \(bounds.to)）")
            } else {
                parts.append("时间：\(filters.dateRange.title)")
            }
        }
        if let source = filters.normalizedSource {
            parts.append("来源：\(source)（仅每日会话）")
        }
        if let kind = filters.normalizedKind {
            parts.append("类型：\(SearchKind.label(for: kind))")
        }
        return parts
    }

    static func summaryText(
        for filters: SearchFilters,
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> String {
        summaryParts(for: filters, today: today, calendar: calendar).joined(separator: " · ")
    }
}

/// 搜索子命令的纯逻辑：参数构造、JSON 解析与错误文案。
enum SearchCLI {
    static let resultLimit = 20
    static let maxErrorLength = 160

    static func arguments(
        scope: SearchScope,
        query: String,
        project: String? = nil,
        filters: SearchFilters = SearchFilters(),
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> [String] {
        var arguments = [
            "search", "--json", "--scope", scope.rawValue, "--limit", String(resultLimit),
        ]
        if let project {
            let trimmed = project.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                arguments.append(contentsOf: ["--project", trimmed])
            }
        }
        if let bounds = filters.dateRange.bounds(today: today, calendar: calendar) {
            arguments.append(contentsOf: ["--from", bounds.from, "--to", bounds.to])
        }
        if let source = filters.normalizedSource {
            arguments.append(contentsOf: ["--source", source])
        }
        if let kind = filters.normalizedKind {
            arguments.append(contentsOf: ["--kind", kind])
        }
        arguments.append(contentsOf: ["--", query])
        return arguments
    }

    /// 退出码 2 且输出带 argparse 解析错误特征（用于识别旧 CLI 不认识的选项）。
    static func isArgumentParseError(
        exitCode: Int32,
        stderr: String,
        stdout: String
    ) -> Bool {
        guard exitCode == 2 else { return false }
        let text = (stderr + "\n" + stdout).lowercased()
        let features = [
            "unrecognized", "invalid", "usage", "unknown option", "no such option",
        ]
        return features.contains { text.contains($0) }
    }

    /// 旧 CLI 不识别 `--project`：退出码 2 且输出带 argparse 解析错误特征。
    static func isUnsupportedProjectFilter(
        exitCode: Int32,
        stderr: String,
        stdout: String
    ) -> Bool {
        isArgumentParseError(exitCode: exitCode, stderr: stderr, stdout: stdout)
    }

    static func parseResponse(_ data: Data) -> SearchResponse? {
        try? JSONDecoder().decode(SearchResponse.self, from: data)
    }

    /// 全量项目词典命令：`sift projects list --json`。
    static let projectListArguments = ["projects", "list", "--json"]

    /// 容错解析项目词典：支持 `{"projects":[{"name":"..."}]}`、`{"projects":["..."]}`
    /// 以及顶层字符串数组；去掉空串并按大小写不敏感去重保序。
    static func parseProjectDictionary(_ data: Data) -> [String] {
        guard let root = try? JSONSerialization.jsonObject(with: data) else { return [] }
        var rawItems: [Any] = []
        if let array = root as? [Any] {
            rawItems = array
        } else if let object = root as? [String: Any] {
            rawItems = (object["projects"] as? [Any]) ?? []
        }
        var result: [String] = []
        var seen = Set<String>()
        for item in rawItems {
            let raw: String?
            if let text = item as? String {
                raw = text
            } else if let object = item as? [String: Any], let name = object["name"] as? String {
                raw = name
            } else {
                raw = nil
            }
            guard let raw else { continue }
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { continue }
            if seen.insert(trimmed.lowercased()).inserted {
                result.append(trimmed)
            }
        }
        return result
    }

    static func errorMessage(stderr: String, stdout: String = "", exitCode: Int32) -> String {
        let raw = stderr.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? stdout
            : stderr
        let singleLine = raw
            .split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .first(where: { !$0.isEmpty }) ?? ""
        guard !singleLine.isEmpty else {
            return "搜索失败（退出码 \(exitCode)）"
        }
        let clipped = singleLine.count > maxErrorLength
            ? String(singleLine.prefix(maxErrorLength)) + "…"
            : singleLine
        return "搜索失败：\(clipped)"
    }
}

/// 结果页的项目筛选辅助逻辑：合并当前响应命中与全量项目词典，去重保序。
enum SearchProjectFilter {
    static func options(from hits: [SearchHit], dictionary: [String] = []) -> [String] {
        var seen = Set<String>()
        var result: [String] = []
        func append(_ raw: String) {
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return }
            if seen.insert(trimmed.lowercased()).inserted {
                result.append(trimmed)
            }
        }
        for name in dictionary {
            append(name)
        }
        for hit in hits {
            for project in hit.projects {
                append(project)
            }
        }
        return result
    }

    static func merged(_ left: [String], _ right: [String]) -> [String] {
        options(from: [], dictionary: left + right)
    }

    static func matches(_ active: String?, project: String) -> Bool {
        guard let active else { return false }
        let left = active.trimmingCharacters(in: .whitespacesAndNewlines)
        let right = project.trimmingCharacters(in: .whitespacesAndNewlines)
        return !left.isEmpty && left.lowercased() == right.lowercased()
    }
}

/// 片段高亮用的关键词与中文二元组切分。
enum SearchHighlight {
    private static let separators: Set<Character> = [" ", "\t", "\n", "\r", ",", "，", "、", ";", "；"]

    static func needles(for query: String) -> [String] {
        let normalized = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !normalized.isEmpty else { return [] }
        var parts: [String] = [normalized]
        let terms = normalized
            .split(whereSeparator: { separators.contains($0) })
            .map(String.init)
        parts.append(contentsOf: terms)
        for token in terms where token.unicodeScalars.contains(where: isCJK) {
            let chars = Array(token.filter { !$0.isWhitespace })
            if chars.count >= 2 {
                for index in 0..<(chars.count - 1) {
                    parts.append(String([chars[index], chars[index + 1]]))
                }
            }
        }
        var seen = Set<String>()
        return parts.filter { !$0.isEmpty && seen.insert($0).inserted }
    }

    private static func isCJK(_ scalar: Unicode.Scalar) -> Bool {
        (0x3400...0x9FFF).contains(scalar.value)
    }
}

/// 结果列表的键盘选中位置计算（↑/↓ 移动并夹在首尾）。
enum SearchSelection {
    static func initialIndex(count: Int) -> Int? {
        count > 0 ? 0 : nil
    }

    static func move(current: Int?, delta: Int, count: Int) -> Int? {
        guard count > 0 else { return nil }
        guard let current, (0..<count).contains(current) else {
            return delta >= 0 ? 0 : count - 1
        }
        return min(max(current + delta, 0), count - 1)
    }
}
