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

    var id: String { path }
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

/// 搜索子命令的纯逻辑：参数构造、JSON 解析与错误文案。
enum SearchCLI {
    static let resultLimit = 20
    static let maxErrorLength = 160

    static func arguments(scope: SearchScope, query: String) -> [String] {
        ["search", "--json", "--scope", scope.rawValue, "--limit", String(resultLimit), "--", query]
    }

    static func parseResponse(_ data: Data) -> SearchResponse? {
        try? JSONDecoder().decode(SearchResponse.self, from: data)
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
