import Foundation

/// 搜索范围：与 CLI `--scope` 取值一一对应。
enum SearchScope: String, CaseIterable, Identifiable, Equatable {
    case all
    case wiki
    case daily

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: String(localized: "全部", bundle: AppLanguage.currentBundle)
        case .wiki: "Wiki"
        case .daily: String(localized: "每日笔记", bundle: AppLanguage.currentBundle)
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
        case "concept": String(localized: "概念", bundle: AppLanguage.currentBundle)
        case "entity": String(localized: "实体", bundle: AppLanguage.currentBundle)
        case "skill": String(localized: "技能", bundle: AppLanguage.currentBundle)
        case "synthesis": String(localized: "合成", bundle: AppLanguage.currentBundle)
        case "session": String(localized: "每日笔记", bundle: AppLanguage.currentBundle)
        case "todo": String(localized: "待办", bundle: AppLanguage.currentBundle)
        case "daily-source": String(localized: "日汇总", bundle: AppLanguage.currentBundle)
        default: String(localized: "其他", bundle: AppLanguage.currentBundle)
        }
    }
}

/// 搜索日期窗口：全部 / 最近 7 天 / 最近 30 天 / 自定义起止日期（均含首尾，按本地日历闭区间）。
enum SearchDateRange: String, CaseIterable, Identifiable, Equatable, Codable {
    case all
    case last7Days
    case last30Days
    case custom

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: String(localized: "全部时间", bundle: AppLanguage.currentBundle)
        case .last7Days: String(localized: "最近 7 天", bundle: AppLanguage.currentBundle)
        case .last30Days: String(localized: "最近 30 天", bundle: AppLanguage.currentBundle)
        case .custom: String(localized: "自定义日期", bundle: AppLanguage.currentBundle)
        }
    }

    /// 闭区间 `from` / `to`（POSIX `yyyy-MM-dd`）；全部时间与自定义返回 `nil`。
    func bounds(
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> (from: String, to: String)? {
        let dayOffset: Int
        switch self {
        case .all, .custom:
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

/// 严格日期文本（`YYYY-MM-DD`）校验与规范化辅助。
enum SearchDateInput {
    static func normalized(_ raw: String?) -> String? {
        guard let raw else { return nil }
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private static func components(_ text: String) -> (year: Int, month: Int, day: Int)? {
        let chars = Array(text)
        guard chars.count == 10, chars[4] == "-", chars[7] == "-" else { return nil }
        for index in [0, 1, 2, 3, 5, 6, 8, 9] {
            let ch = chars[index]
            guard ch.isASCII, ch.isNumber else { return nil }
        }
        guard let year = Int(String(chars[0...3])),
              let month = Int(String(chars[5...6])),
              let day = Int(String(chars[8...9])) else { return nil }
        return (year, month, day)
    }

    /// 仅接受真实存在的 `YYYY-MM-DD` 日期（拒绝 `2026-2-1`、`2026-02-30` 等）。
    static func isValid(_ raw: String?, calendar: Calendar = .current) -> Bool {
        date(from: raw, calendar: calendar) != nil
    }

    /// 将合法的 `YYYY-MM-DD` 字符串解析为本地日历零点 `Date`。
    static func date(from raw: String?, calendar: Calendar = .current) -> Date? {
        guard let text = normalized(raw), let parsed = components(text) else { return nil }
        var comps = DateComponents()
        comps.calendar = calendar
        comps.timeZone = calendar.timeZone
        comps.year = parsed.year
        comps.month = parsed.month
        comps.day = parsed.day
        guard let date = calendar.date(from: comps) else { return nil }
        let back = calendar.dateComponents([.year, .month, .day], from: date)
        guard back.year == parsed.year && back.month == parsed.month && back.day == parsed.day else {
            return nil
        }
        return date
    }

    /// 将 `Date` 格式化为 POSIX `yyyy-MM-dd`。
    static func format(_ date: Date, calendar: Calendar = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }

    enum QuickPreset: String, CaseIterable, Identifiable {
        case today
        case thisWeek
        case thisMonth

        var id: String { rawValue }

        var title: String {
            switch self {
            case .today: String(localized: "今天", bundle: AppLanguage.currentBundle)
            case .thisWeek: String(localized: "本周", bundle: AppLanguage.currentBundle)
            case .thisMonth: String(localized: "本月", bundle: AppLanguage.currentBundle)
            }
        }
    }

    /// 计算自定义日期快捷预设的闭区间起止字符串（均不超过今日）。
    static func presetBounds(
        _ preset: QuickPreset,
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> (from: String, to: String) {
        let startOfToday = calendar.startOfDay(for: today)
        let to = format(startOfToday, calendar: calendar)
        switch preset {
        case .today:
            return (to, to)
        case .thisWeek:
            let weekday = calendar.component(.weekday, from: startOfToday)
            // 以周一为一周起点（weekday: 周日=1, 周一=2 ... 周六=7）
            let offsetFromMonday = (weekday + 5) % 7
            let start = calendar.date(byAdding: .day, value: -offsetFromMonday, to: startOfToday) ?? startOfToday
            return (format(start, calendar: calendar), to)
        case .thisMonth:
            let comps = calendar.dateComponents([.year, .month], from: startOfToday)
            let start = calendar.date(from: comps) ?? startOfToday
            return (format(start, calendar: calendar), to)
        }
    }
}

/// 搜索页的日期 / 来源 / 类型筛选值（支持多值 OR、排除与自定义日期；macOS 偏好持久化）。
struct SearchFilters: Equatable, Codable {
    var dateRange: SearchDateRange = .all
    var customFrom: String? = nil
    var customTo: String? = nil
    var sources: [String] = []
    var kinds: [String] = []
    var excludeSources: [String] = []
    var excludeKinds: [String] = []

    enum CodingKeys: String, CodingKey {
        case dateRange, customFrom, customTo, sources, kinds, excludeSources, excludeKinds
    }

    init(
        dateRange: SearchDateRange = .all,
        customFrom: String? = nil,
        customTo: String? = nil,
        sources: [String] = [],
        kinds: [String] = [],
        excludeSources: [String] = [],
        excludeKinds: [String] = [],
        source: String? = nil,
        kind: String? = nil
    ) {
        self.dateRange = dateRange
        self.customFrom = SearchDateInput.normalized(customFrom)
        self.customTo = SearchDateInput.normalized(customTo)
        self.sources = Self.normalizeSources(sources + (source.map { [$0] } ?? []))
        self.kinds = Self.normalizeKinds(kinds + (kind.map { [$0] } ?? []))
        self.excludeSources = Self.normalizeSources(excludeSources)
        self.excludeKinds = Self.normalizeKinds(excludeKinds)
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rangeRaw = try container.decodeIfPresent(String.self, forKey: .dateRange) ?? SearchDateRange.all.rawValue
        self.init(
            dateRange: SearchDateRange(rawValue: rangeRaw) ?? .all,
            customFrom: try container.decodeIfPresent(String.self, forKey: .customFrom),
            customTo: try container.decodeIfPresent(String.self, forKey: .customTo),
            sources: try container.decodeIfPresent([String].self, forKey: .sources) ?? [],
            kinds: try container.decodeIfPresent([String].self, forKey: .kinds) ?? [],
            excludeSources: try container.decodeIfPresent([String].self, forKey: .excludeSources) ?? [],
            excludeKinds: try container.decodeIfPresent([String].self, forKey: .excludeKinds) ?? []
        )
    }

    static func normalizeList(_ values: [String], lowercased: Bool = false) -> [String] {
        var seen = Set<String>()
        var result: [String] = []
        for raw in values {
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { continue }
            let value = lowercased ? trimmed.lowercased() : trimmed
            if seen.insert(value.lowercased()).inserted {
                result.append(value)
            }
        }
        return result
    }

    static func normalizeSources(_ values: [String]) -> [String] {
        normalizeList(values)
    }

    static func normalizeKinds(_ values: [String]) -> [String] {
        normalizeList(values, lowercased: true)
    }

    var normalizedSources: [String] { Self.normalizeSources(sources) }
    var normalizedKinds: [String] { Self.normalizeKinds(kinds) }
    var normalizedExcludeSources: [String] { Self.normalizeSources(excludeSources) }
    var normalizedExcludeKinds: [String] { Self.normalizeKinds(excludeKinds) }
    var normalizedCustomFrom: String? { SearchDateInput.normalized(customFrom) }
    var normalizedCustomTo: String? { SearchDateInput.normalized(customTo) }

    /// 兼容旧单值访问：取第一个有效值。
    var normalizedSource: String? { normalizedSources.first }
    var normalizedKind: String? { normalizedKinds.first }

    var hasFacetFilters: Bool {
        dateRange != .all
            || !normalizedSources.isEmpty
            || !normalizedKinds.isEmpty
            || !normalizedExcludeSources.isEmpty
            || !normalizedExcludeKinds.isEmpty
    }

    /// 自定义日期校验失败时给出可读原因；其他范围返回 `nil`。
    func validationError(calendar: Calendar = .current) -> String? {
        guard dateRange == .custom else { return nil }
        let from = normalizedCustomFrom
        let to = normalizedCustomTo
        if from == nil && to == nil {
            return String(localized: "自定义日期需填写起始或结束日期（YYYY-MM-DD）", bundle: AppLanguage.currentBundle)
        }
        if let from, !SearchDateInput.isValid(from, calendar: calendar) {
            return String(localized: "起始日期格式应为 YYYY-MM-DD 且为有效日期", bundle: AppLanguage.currentBundle)
        }
        if let to, !SearchDateInput.isValid(to, calendar: calendar) {
            return String(localized: "结束日期格式应为 YYYY-MM-DD 且为有效日期", bundle: AppLanguage.currentBundle)
        }
        if let from, let to, from > to {
            return String(localized: "起始日期不能晚于结束日期", bundle: AppLanguage.currentBundle)
        }
        return nil
    }

    /// 当前有效的起止日期（自定义可为单边）；全部时间 / 自定义无效返回 `nil`。
    func dateBounds(
        today: Date = Date(),
        calendar: Calendar = .current
    ) -> (from: String?, to: String?)? {
        switch dateRange {
        case .all:
            return nil
        case .last7Days, .last30Days:
            guard let bounds = dateRange.bounds(today: today, calendar: calendar) else { return nil }
            return (bounds.from, bounds.to)
        case .custom:
            if validationError(calendar: calendar) != nil { return nil }
            let from = normalizedCustomFrom
            let to = normalizedCustomTo
            if from == nil && to == nil { return nil }
            return (from, to)
        }
    }

    func normalized() -> SearchFilters {
        SearchFilters(
            dateRange: dateRange,
            customFrom: normalizedCustomFrom,
            customTo: normalizedCustomTo,
            sources: normalizedSources,
            kinds: normalizedKinds,
            excludeSources: normalizedExcludeSources,
            excludeKinds: normalizedExcludeKinds
        )
    }
}

/// 保存的搜索：项目 + 日期 / 来源 / 类型（含排除）组合，可命名后重复应用。
struct SavedSearch: Codable, Equatable, Identifiable {
    var id: UUID
    var name: String
    var project: String?
    var filters: SearchFilters
}

enum SavedSearchStore {
    static func decode(_ data: Data?) -> [SavedSearch] {
        guard let data,
              let items = try? JSONDecoder().decode([SavedSearch].self, from: data) else {
            return []
        }
        return items.filter {
            !$0.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
    }

    static func encode(_ items: [SavedSearch]) -> Data? {
        try? JSONEncoder().encode(items)
    }

    /// 同名（大小写不敏感）覆盖保留原 id；否则追加新条目。
    static func upsert(
        _ items: [SavedSearch],
        name: String,
        project: String?,
        filters: SearchFilters
    ) -> [SavedSearch] {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return items }
        let normalizedProject: String? = {
            guard let project else { return nil }
            let value = project.trimmingCharacters(in: .whitespacesAndNewlines)
            return value.isEmpty ? nil : value
        }()
        let normalizedFilters = filters.normalized()
        var result = items
        if let index = result.firstIndex(where: {
            $0.name.lowercased() == trimmed.lowercased()
        }) {
            result[index].name = trimmed
            result[index].project = normalizedProject
            result[index].filters = normalizedFilters
            return result
        }
        result.append(
            SavedSearch(
                id: UUID(),
                name: trimmed,
                project: normalizedProject,
                filters: normalizedFilters
            )
        )
        return result
    }

    static func remove(_ items: [SavedSearch], id: UUID) -> [SavedSearch] {
        items.filter { $0.id != id }
    }
}

/// 搜索结果页的筛选选项、facet 计数与摘要纯逻辑。
enum SearchFilterOptions {
    static let commonSources = ["claude", "codex", "opencode", "gemini", "antigravity"]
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

    /// 当前响应命中的类型计数（键为规范化小写 kind）。
    static func kindCounts(from hits: [SearchHit]) -> [String: Int] {
        var counts: [String: Int] = [:]
        for hit in hits {
            let key = hit.kind.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            guard !key.isEmpty else { continue }
            counts[key, default: 0] += 1
        }
        return counts
    }

    /// 当前响应命中的来源计数（键为规范化小写 source，仅非空来源）。
    static func sourceCounts(from hits: [SearchHit]) -> [String: Int] {
        var counts: [String: Int] = [:]
        for hit in hits {
            let key = hit.source.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            guard !key.isEmpty else { continue }
            counts[key, default: 0] += 1
        }
        return counts
    }

    /// 按固定阅读顺序返回当前命中的类型分面 `(kind, count)`。
    static func orderedKindFacets(from hits: [SearchHit]) -> [(key: String, count: Int)] {
        let counts = kindCounts(from: hits)
        guard !counts.isEmpty else { return [] }
        let orderedKeys = allKinds.filter { counts[$0] != nil }
            + counts.keys.filter { !allKinds.contains($0) }.sorted()
        return orderedKeys.compactMap { key in
            guard let count = counts[key], count > 0 else { return nil }
            return (key: key, count: count)
        }
    }

    /// 按命中数降序（同数按字母序）返回当前命中的来源分面 `(source, count)`。
    static func orderedSourceFacets(from hits: [SearchHit]) -> [(key: String, count: Int)] {
        let counts = sourceCounts(from: hits)
        guard !counts.isEmpty else { return [] }
        let orderedKeys = counts.keys.sorted {
            let left = counts[$0] ?? 0
            let right = counts[$1] ?? 0
            return left == right ? $0 < $1 : left > right
        }
        return orderedKeys.compactMap { key in
            guard let count = counts[key], count > 0 else { return nil }
            return (key: key, count: count)
        }
    }

    /// 结果头部展示的分面摘要（按类型 / 来源计数，固定顺序便于阅读）。
    static func facetSummary(from hits: [SearchHit]) -> String {
        let kindFacets = orderedKindFacets(from: hits)
        let sourceFacets = orderedSourceFacets(from: hits)
        var parts: [String] = []
        if !kindFacets.isEmpty {
            let summary = kindFacets
                .map { "\(SearchKind.label(for: $0.key)) \($0.count)" }
                .joined(separator: " / ")
            parts.append(String(localized: "类型 \(summary)", bundle: AppLanguage.currentBundle))
        }
        if !sourceFacets.isEmpty {
            let summary = sourceFacets
                .map { "\($0.key) \($0.count)" }
                .joined(separator: " / ")
            parts.append(String(localized: "来源 \(summary)", bundle: AppLanguage.currentBundle))
        }
        return parts.joined(separator: " · ")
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
            switch filters.dateRange {
            case .all:
                break
            case .last7Days, .last30Days:
                if let bounds = filters.dateRange.bounds(today: today, calendar: calendar) {
                    parts.append(String(localized: "时间：\(filters.dateRange.title)（\(bounds.from) ~ \(bounds.to)）", bundle: AppLanguage.currentBundle))
                } else {
                    parts.append(String(localized: "时间：\(filters.dateRange.title)", bundle: AppLanguage.currentBundle))
                }
            case .custom:
                let from = filters.normalizedCustomFrom
                let to = filters.normalizedCustomTo
                let rangeText: String
                if let from, let to {
                    rangeText = "\(from) ~ \(to)"
                } else if let from {
                    rangeText = "≥ \(from)"
                } else if let to {
                    rangeText = "≤ \(to)"
                } else {
                    rangeText = String(localized: "未填写日期", bundle: AppLanguage.currentBundle)
                }
                parts.append(String(localized: "时间：自定义（\(rangeText)）", bundle: AppLanguage.currentBundle))
            }
        }
        let sources = filters.normalizedSources
        if !sources.isEmpty {
            parts.append(String(localized: "来源：\(sources.joined(separator: "、"))（仅每日会话）", bundle: AppLanguage.currentBundle))
        }
        let excludedSources = filters.normalizedExcludeSources
        if !excludedSources.isEmpty {
            parts.append(String(localized: "排除来源：\(excludedSources.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        let kinds = filters.normalizedKinds
        if !kinds.isEmpty {
            parts.append(String(localized: "类型：\(kinds.map { SearchKind.label(for: $0) }.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        let excludedKinds = filters.normalizedExcludeKinds
        if !excludedKinds.isEmpty {
            parts.append(
                String(localized: "排除类型：\(excludedKinds.map { SearchKind.label(for: $0) }.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
            )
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
        let normalized = filters.normalized()
        if let bounds = normalized.dateBounds(today: today, calendar: calendar) {
            if let from = bounds.from {
                arguments.append(contentsOf: ["--from", from])
            }
            if let to = bounds.to {
                arguments.append(contentsOf: ["--to", to])
            }
        }
        for source in normalized.normalizedSources {
            arguments.append(contentsOf: ["--source", source])
        }
        for source in normalized.normalizedExcludeSources {
            arguments.append(contentsOf: ["--exclude-source", source])
        }
        for kind in normalized.normalizedKinds {
            arguments.append(contentsOf: ["--kind", kind])
        }
        for kind in normalized.normalizedExcludeKinds {
            arguments.append(contentsOf: ["--exclude-kind", kind])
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
            return String(localized: "搜索失败（\(ExitStatusPresentation.shortTitle(for: exitCode))）", bundle: AppLanguage.currentBundle)
        }
        let clipped = singleLine.count > maxErrorLength
            ? String(singleLine.prefix(maxErrorLength)) + "…"
            : singleLine
        return String(localized: "搜索失败：\(clipped)", bundle: AppLanguage.currentBundle)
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
