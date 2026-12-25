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

/// 搜索子命令的纯逻辑：参数构造、JSON 解析与错误文案。
enum SearchCLI {
    static let resultLimit = 20
    static let maxErrorLength = 160

    static func arguments(
        scope: SearchScope,
        query: String,
        project: String? = nil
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
        arguments.append(contentsOf: ["--", query])
        return arguments
    }

    /// 旧 CLI 不识别 `--project`：退出码 2 且输出带 argparse 解析错误特征。
    static func isUnsupportedProjectFilter(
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
