import Foundation

/// Wiki 检查的级别：顺序固定为 error → warn → info。
enum LintLevel: String, CaseIterable, Hashable, Identifiable {
    case error
    case warn
    case info

    var id: String { rawValue }

    var label: String {
        switch self {
        case .error: String(localized: "错误", bundle: AppLanguage.currentBundle)
        case .warn: String(localized: "警告", bundle: AppLanguage.currentBundle)
        case .info: String(localized: "提示", bundle: AppLanguage.currentBundle)
        }
    }
}

/// 单条结构问题。`id` 由级别、code、页面、说明与出现序号组合，避免同页同 code 冲突。
struct LintIssue: Identifiable, Equatable, Hashable {
    let level: LintLevel
    let code: String
    let page: String
    let message: String
    let occurrence: Int

    init(level: LintLevel, code: String, page: String, message: String, occurrence: Int = 0) {
        self.level = level
        self.code = code
        self.page = page
        self.message = message
        self.occurrence = occurrence
    }

    var id: String {
        "\(level.rawValue)|\(code)|\(page)|\(message)|\(occurrence)"
    }
}

/// 三档计数；展示时以 issues 实际统计为准。
struct LintCounts: Equatable {
    var error: Int
    var warn: Int
    var info: Int

    init(error: Int = 0, warn: Int = 0, info: Int = 0) {
        self.error = error
        self.warn = warn
        self.info = info
    }

    init(issues: [LintIssue]) {
        var error = 0
        var warn = 0
        var info = 0
        for issue in issues {
            switch issue.level {
            case .error: error += 1
            case .warn: warn += 1
            case .info: info += 1
            }
        }
        self.init(error: error, warn: warn, info: info)
    }

    func count(for level: LintLevel) -> Int {
        switch level {
        case .error: error
        case .warn: warn
        case .info: info
        }
    }

    var total: Int { error + warn + info }
}

/// 一对近义重复候选页的逐项相似依据，字段与 CLI 的 `signals` 一致。
struct LintSignals: Equatable, Hashable {
    let sharedTags: [String]
    let sharedSources: [String]
    let titleOverlap: [String]
    let bodyOverlap: Double
    let sharedLinks: [String]

    /// 与 CLI `Signals.describe()` 一致的一句话依据。
    var summary: String {
        var parts: [String] = []
        if !sharedTags.isEmpty {
            parts.append(String(localized: "共享标签 \(sharedTags.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        if !sharedSources.isEmpty {
            parts.append(String(localized: "共同来源 \(sharedSources.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        if !titleOverlap.isEmpty {
            parts.append(String(localized: "标题词重合 \(titleOverlap.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        if bodyOverlap > 0 {
            parts.append(String(localized: "正文重合度 \(LintNearDuplicate.format2(bodyOverlap))", bundle: AppLanguage.currentBundle))
        }
        if !sharedLinks.isEmpty {
            parts.append(String(localized: "共同双链 \(sharedLinks.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        return parts.isEmpty ? String(localized: "无明显依据", bundle: AppLanguage.currentBundle) : parts.joined(separator: "；")
    }
}

/// 一对异名近义重复候选页；仅显式带 `--near-duplicates` 请求时出现。
struct LintNearDuplicate: Identifiable, Equatable, Hashable {
    let left: String
    let right: String
    let leftTitle: String
    let rightTitle: String
    let score: Double
    let signals: LintSignals
    let occurrence: Int

    init(
        left: String,
        right: String,
        leftTitle: String,
        rightTitle: String,
        score: Double,
        signals: LintSignals,
        occurrence: Int = 0
    ) {
        self.left = left
        self.right = right
        self.leftTitle = leftTitle
        self.rightTitle = rightTitle
        self.score = score
        self.signals = signals
        self.occurrence = occurrence
    }

    var id: String {
        "\(left)|\(right)|\(occurrence)"
    }

    var leftDisplayTitle: String { leftTitle.isEmpty ? left : leftTitle }
    var rightDisplayTitle: String { rightTitle.isEmpty ? right : rightTitle }
    var scoreText: String { Self.format2(score) }

    static func format2(_ value: Double) -> String {
        String(format: "%.2f", locale: Locale(identifier: "en_US_POSIX"), value)
    }
}

/// `sift wiki lint --json --dry-run` 的结构化结果；忽略 `root` / `path` 等绝对路径字段。
struct LintResponse: Equatable {
    var pages: Int
    var counts: LintCounts
    var issues: [LintIssue]
    /// 仅带 `--near-duplicates` 时出现：nil 表示未请求，`[]` 表示已请求但无候选。
    var nearDuplicates: [LintNearDuplicate]? = nil
}

/// 视图展示时的一个级别分组（组内保持 CLI 返回顺序）。
struct LintIssueGroup: Identifiable, Equatable {
    var id: LintLevel { level }
    let level: LintLevel
    let issues: [LintIssue]
}

/// Wiki 检查区块的状态；结果仅存内存，不持久化。
enum WikiLintState: Equatable {
    case idle
    case loading
    case loaded(LintResponse)
    case fallback(String)
    case failed(String)

    var isLoading: Bool { self == .loading }

    var response: LintResponse? {
        if case let .loaded(response) = self { return response }
        return nil
    }

    var isLoaded: Bool {
        if case .loaded = self { return true }
        return false
    }

    var errorMessage: String? {
        if case let .failed(message) = self { return message }
        return nil
    }
}

/// 近义重复候选的独立状态：默认 idle（未请求，开关关闭），显式开启后才带 `--near-duplicates` 请求。
enum WikiLintNearDuplicatesState: Equatable {
    case idle
    case loading
    case loaded([LintNearDuplicate])
    case failed(String)

    var isLoading: Bool { self == .loading }

    var isActive: Bool { self != .idle }

    var items: [LintNearDuplicate]? {
        if case let .loaded(items) = self { return items }
        return nil
    }

    var errorMessage: String? {
        if case let .failed(message) = self { return message }
        return nil
    }
}

/// Wiki 检查的纯逻辑：参数、JSON 解析、路径安全、筛选 / 分组 / 分页、Markdown 导出与文案常量。
enum WikiLintCLI {
    static let arguments = ["wiki", "lint", "--json", "--dry-run"]
    static let nearDuplicatesArguments = ["wiki", "lint", "--json", "--dry-run", "--near-duplicates"]
    static let reportArguments = ["wiki", "lint"]
    static let pageSize = 100
    static let maxMessageLength = 160
    static let maxOutputBytes = 8 * 1024 * 1024

    static let fallbackMessage = String(localized: "当前 sift CLI 不支持结构化 Wiki 检查，可改用日志方式", bundle: AppLanguage.currentBundle)
    static let nearDuplicatesFallbackMessage = String(localized: "当前 sift CLI 不支持近义重复候选，请更新 CLI 后重试", bundle: AppLanguage.currentBundle)
    static let rejectedPathHint = String(localized: "该页面不在 Wiki 目录下或已不存在，已忽略", bundle: AppLanguage.currentBundle)
    static let missingReportHint = String(localized: "还没有 outputs/lint.md，可先用「Wiki 体检」生成完整报告", bundle: AppLanguage.currentBundle)
    static let oversizedMessage = String(localized: "检查结果过大，已中断", bundle: AppLanguage.currentBundle)
    static let timeoutMessage = String(localized: "检查超时", bundle: AppLanguage.currentBundle)
    static let missingCLIMessage = String(localized: "未找到 sift，请先在「设置」里指定路径", bundle: AppLanguage.currentBundle)
    static let missingKnowledgeRootMessage = String(localized: "未找到知识库，请先在「设置」里指定项目地址", bundle: AppLanguage.currentBundle)
    static let missingWikiRootMessage = String(localized: "未找到 Wiki 目录，知识库可能尚未编译或 wiki 目录不存在", bundle: AppLanguage.currentBundle)
    static let emptyPagesMessage = String(localized: "未找到 Wiki 页面，知识库可能尚未编译或 wiki 目录不存在", bundle: AppLanguage.currentBundle)
    static let noIssuesMessage = String(localized: "没有发现结构问题", bundle: AppLanguage.currentBundle)

    // MARK: - 解析

    /// 提取 stdout 中首个 `{` 到最后一个 `}` 之间的最外层 JSON 对象。
    static func extractJSONObject(from text: String) -> String? {
        guard let first = text.firstIndex(of: "{"),
              let last = text.lastIndex(of: "}"),
              first < last else { return nil }
        return String(text[first...last])
    }

    private struct RawCounts: Decodable {
        let error: Int
        let warn: Int
        let info: Int
    }

    private struct RawIssue: Decodable {
        let level: String
        let code: String
        let page: String
        let message: String
    }

    private struct RawSignals: Decodable {
        let sharedTags: [String]
        let sharedSources: [String]
        let titleOverlap: [String]
        let bodyOverlap: Double
        let sharedLinks: [String]

        enum CodingKeys: String, CodingKey {
            case sharedTags = "shared_tags"
            case sharedSources = "shared_sources"
            case titleOverlap = "title_overlap"
            case bodyOverlap = "body_overlap"
            case sharedLinks = "shared_links"
        }
    }

    private struct RawNearDuplicate: Decodable {
        let left: String
        let right: String
        let leftTitle: String
        let rightTitle: String
        let score: Double
        let signals: RawSignals

        enum CodingKeys: String, CodingKey {
            case left
            case right
            case leftTitle = "left_title"
            case rightTitle = "right_title"
            case score
            case signals
        }
    }

    private struct RawResponse: Decodable {
        let pages: Int
        let counts: RawCounts
        let issues: [RawIssue]
        let nearDuplicates: [RawNearDuplicate]?

        enum CodingKeys: String, CodingKey {
            case pages
            case counts
            case issues
            case nearDuplicates = "near_duplicates"
        }
    }

    /// 严格解析：未知字段忽略；任一必填字段缺失 / 类型错误 / 非法 level / 空文案 / 负数计数都使整份返回 nil。
    /// `counts` 与 issues 实际统计不一致时，以 issues 实际统计作为返回的 `counts`。
    /// `near_duplicates` 缺失时为 nil；出现时逐项校验，非法项整份返回 nil。
    static func parse(_ stdout: String) -> LintResponse? {
        let trimmed = stdout.trimmingCharacters(in: .whitespacesAndNewlines)
        // 顶层数组（如 `[{...}]`）不是约定对象，即使里面含对象也不接受；
        // 但容忍以 `[` 开头的普通过程日志（`[` 与首个 `{` 之间有非空白字符）。
        if trimmed.hasPrefix("["), let brace = trimmed.firstIndex(of: "{") {
            let afterBracket = trimmed.index(after: trimmed.startIndex)
            if trimmed[afterBracket..<brace].allSatisfy(\.isWhitespace) {
                return nil
            }
        }
        guard let object = extractJSONObject(from: stdout),
              let data = object.data(using: .utf8),
              let raw = try? JSONDecoder().decode(RawResponse.self, from: data) else {
            return nil
        }
        guard raw.pages >= 0,
              raw.counts.error >= 0,
              raw.counts.warn >= 0,
              raw.counts.info >= 0 else {
            return nil
        }
        var issues: [LintIssue] = []
        issues.reserveCapacity(raw.issues.count)
        for (index, item) in raw.issues.enumerated() {
            guard let level = LintLevel(rawValue: item.level),
                  isValidText(item.code),
                  isValidText(item.page),
                  isValidText(item.message) else {
                return nil
            }
            issues.append(LintIssue(
                level: level,
                code: item.code,
                page: item.page,
                message: item.message,
                occurrence: index
            ))
        }
        var nearDuplicates: [LintNearDuplicate]?
        if let rawNear = raw.nearDuplicates {
            var parsed: [LintNearDuplicate] = []
            parsed.reserveCapacity(rawNear.count)
            for (index, item) in rawNear.enumerated() {
                guard isValidText(item.left),
                      isValidText(item.right),
                      item.score.isFinite,
                      item.score >= 0,
                      item.signals.bodyOverlap.isFinite,
                      item.signals.bodyOverlap >= 0 else {
                    return nil
                }
                parsed.append(LintNearDuplicate(
                    left: item.left,
                    right: item.right,
                    leftTitle: item.leftTitle,
                    rightTitle: item.rightTitle,
                    score: item.score,
                    signals: LintSignals(
                        sharedTags: item.signals.sharedTags,
                        sharedSources: item.signals.sharedSources,
                        titleOverlap: item.signals.titleOverlap,
                        bodyOverlap: item.signals.bodyOverlap,
                        sharedLinks: item.signals.sharedLinks
                    ),
                    occurrence: index
                ))
            }
            nearDuplicates = parsed
        }
        return LintResponse(
            pages: raw.pages,
            counts: LintCounts(issues: issues),
            issues: issues,
            nearDuplicates: nearDuplicates
        )
    }

    private static func isValidText(_ value: String) -> Bool {
        !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    // MARK: - 路径安全

    /// 校验相对页面路径位于 Wiki 根目录内且仍为普通文件。
    /// 拒绝空串、绝对路径、含 `..` 的路径组件、越界符号链接、目录、设备与不存在的文件。
    static func resolvePage(_ relative: String, wikiRoot: URL) -> URL? {
        guard !relative.isEmpty, !relative.hasPrefix("/") else { return nil }
        let components = relative.split(separator: "/", omittingEmptySubsequences: false)
        guard !components.contains(where: { $0 == ".." }) else { return nil }

        let fm = FileManager.default
        var rootIsDirectory: ObjCBool = false
        guard fm.fileExists(atPath: wikiRoot.path, isDirectory: &rootIsDirectory),
              rootIsDirectory.boolValue else { return nil }

        let rootURL = wikiRoot
            .resolvingSymlinksInPath()
            .standardizedFileURL
        let candidate = wikiRoot
            .appendingPathComponent(relative)
            .resolvingSymlinksInPath()
            .standardizedFileURL
        let rootPrefix = rootURL.path.hasSuffix("/") ? rootURL.path : rootURL.path + "/"
        guard candidate.path.hasPrefix(rootPrefix),
              candidate.path != rootURL.path else { return nil }

        var isDirectory: ObjCBool = false
        guard fm.fileExists(atPath: candidate.path, isDirectory: &isDirectory),
              !isDirectory.boolValue else { return nil }
        let values = try? candidate.resourceValues(forKeys: [.isRegularFileKey])
        guard values?.isRegularFile == true else { return nil }
        return candidate
    }

    /// 仅复制非空相对页面路径；空路径或绝对路径返回 nil。
    static func copyablePagePath(_ page: String) -> String? {
        guard isValidText(page), !page.hasPrefix("/") else { return nil }
        return page
    }

    // MARK: - 计数、筛选、分组与分页

    static func counts(for issues: [LintIssue]) -> LintCounts {
        LintCounts(issues: issues)
    }

    static func displayCounts(for response: LintResponse) -> LintCounts {
        LintCounts(issues: response.issues)
    }

    static func summaryText(pages: Int, counts: LintCounts) -> String {
        String(localized: "检查 \(pages) 页 · \(counts.error) 错误 · \(counts.warn) 警告 · \(counts.info) 提示", bundle: AppLanguage.currentBundle)
    }

    /// 关键词 / code 匹配：按空白分词，全部 token 以不区分大小写子串命中 code、页面路径或说明。
    static func issueMatches(_ issue: LintIssue, query: String) -> Bool {
        let tokens = query
            .split(whereSeparator: \.isWhitespace)
            .map { String($0).lowercased() }
        guard !tokens.isEmpty else { return true }
        let haystack = "\(issue.code)\n\(issue.page)\n\(issue.message)".lowercased()
        return tokens.allSatisfy { haystack.contains($0) }
    }

    /// 按固定顺序 error → warn → info 展开（组内保持原始顺序）；
    /// 指定 level 时仅返回该级别，指定 query 时再按 code / 关键词过滤。
    static func orderedIssues(
        _ issues: [LintIssue],
        level: LintLevel? = nil,
        query: String = ""
    ) -> [LintIssue] {
        let levels = level.map { [$0] } ?? LintLevel.allCases
        return levels.flatMap { target in
            issues.filter { $0.level == target && issueMatches($0, query: query) }
        }
    }

    /// 当前筛选视图下的条目：先按级别顺序拼接并过滤关键词，再截取前 `limit` 条。
    static func visibleIssues(
        _ issues: [LintIssue],
        level: LintLevel? = nil,
        limit: Int = WikiLintCLI.pageSize,
        query: String = ""
    ) -> [LintIssue] {
        Array(orderedIssues(issues, level: level, query: query).prefix(max(0, limit)))
    }

    /// 将当前可见条目按级别分组（空组不展示），供视图带组标题地渲染。
    static func visibleGroups(
        _ issues: [LintIssue],
        level: LintLevel? = nil,
        limit: Int = WikiLintCLI.pageSize,
        query: String = ""
    ) -> [LintIssueGroup] {
        let visible = visibleIssues(issues, level: level, limit: limit, query: query)
        let levels = level.map { [$0] } ?? LintLevel.allCases
        return levels.compactMap { target in
            let matching = visible.filter { $0.level == target }
            return matching.isEmpty ? nil : LintIssueGroup(level: target, issues: matching)
        }
    }

    static func nextLimit(_ current: Int) -> Int {
        max(0, current) + pageSize
    }

    static func remainingCount(total: Int, shown: Int) -> Int {
        max(0, total - shown)
    }

    /// 已加载结果的空态文案；仍有问题时返回 nil。
    static func emptyMessage(for response: LintResponse) -> String? {
        guard response.issues.isEmpty else { return nil }
        return response.pages == 0 ? emptyPagesMessage : noIssuesMessage
    }

    // MARK: - Markdown 导出

    /// 当前筛选结果的问题清单 Markdown（不包含绝对路径，使用当前筛选下的全部条目，不受分页上限影响）。
    static func markdownIssueList(
        pages: Int,
        counts: LintCounts,
        issues: [LintIssue],
        level: LintLevel? = nil,
        query: String = ""
    ) -> String {
        var lines: [String] = [
            String(localized: "# Wiki 检查问题清单", bundle: AppLanguage.currentBundle),
            "",
            summaryText(pages: pages, counts: counts),
        ]
        var filterParts: [String] = []
        if let level { filterParts.append(String(localized: "级别：\(level.label)", bundle: AppLanguage.currentBundle)) }
        let trimmedQuery = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedQuery.isEmpty { filterParts.append(String(localized: "关键词：\(trimmedQuery)", bundle: AppLanguage.currentBundle)) }
        if !filterParts.isEmpty {
            lines.append(String(localized: "筛选：\(filterParts.joined(separator: "；"))", bundle: AppLanguage.currentBundle))
        }
        lines.append(String(localized: "共 \(issues.count) 条", bundle: AppLanguage.currentBundle))
        if issues.isEmpty {
            lines.append("")
            lines.append(String(localized: "没有匹配的问题", bundle: AppLanguage.currentBundle))
            return lines.joined(separator: "\n") + "\n"
        }
        for target in LintLevel.allCases {
            let group = issues.filter { $0.level == target }
            guard !group.isEmpty else { continue }
            lines.append("")
            lines.append(String(localized: "## \(target.label)（\(group.count)）", bundle: AppLanguage.currentBundle))
            lines.append("")
            for issue in group {
                lines.append("- `\(escapeMarkdown(issue.page))` — \(singleLine(issue.message))（`\(escapeMarkdown(issue.code))`）")
            }
        }
        return lines.joined(separator: "\n") + "\n"
    }

    private static func escapeMarkdown(_ text: String) -> String {
        text.replacingOccurrences(of: "`", with: "\\`")
    }

    private static func singleLine(_ text: String) -> String {
        text
            .split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
            .joined(separator: " ")
    }

    // MARK: - 近义重复候选

    static func visibleNearDuplicates(
        _ items: [LintNearDuplicate],
        limit: Int = WikiLintCLI.pageSize
    ) -> [LintNearDuplicate] {
        Array(items.prefix(max(0, limit)))
    }

    static func nearDuplicatesSummary(_ items: [LintNearDuplicate]) -> String {
        items.isEmpty ? String(localized: "未发现近义重复候选", bundle: AppLanguage.currentBundle) : String(localized: "发现 \(items.count) 对近义重复候选", bundle: AppLanguage.currentBundle)
    }

    // MARK: - 错误摘要

    /// 启动抛错时的失败摘要：预报固定前缀，整体单行裁剪 ≤160 并抹去绝对路径。
    static func launchFailureMessage(for error: Error) -> String {
        clipSingleLine(
            String(localized: "无法启动检查：\(redactAbsolutePaths(error.localizedDescription))", bundle: AppLanguage.currentBundle),
            limit: maxMessageLength
        )
    }

    /// 单行裁剪摘要（≤160 字符），过滤日志落盘提示 / traceback 框架，并抹去绝对路径与 JSON 片段。
    static func failureMessage(stderr: String, stdout: String = "", exitCode: Int32) -> String {
        let line = firstMeaningfulLine(in: stderr) ?? firstMeaningfulLine(in: stdout)
        let raw = line ?? String(localized: "检查失败（\(ExitStatusPresentation.shortTitle(for: exitCode))）", bundle: AppLanguage.currentBundle)
        return clipSingleLine(redactAbsolutePaths(raw), limit: maxMessageLength)
    }

    private static func firstMeaningfulLine(in text: String) -> String? {
        let lines = text
            .split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        func isNoise(_ line: String) -> Bool {
            line.hasPrefix("报错原文已写入 ")
                || line.hasPrefix("Traceback (most recent call last)")
                || line.hasPrefix("During handling of")
                || line.hasPrefix("During handling")
                || line.hasPrefix("File \"")
        }
        let usable = lines.filter { !isNoise($0) && !$0.contains("{") && !$0.contains("}") }
        if lines.contains(where: { $0.hasPrefix("Traceback (most recent call last)") }) {
            return usable.last
        }
        return usable.first
    }

    private static func redactAbsolutePaths(_ text: String) -> String {
        let pattern = "(?<![A-Za-z0-9_])/[^\\s\"'()\\[\\]{}<>，。；：,;:]+"
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return regex.stringByReplacingMatches(in: text, range: range, withTemplate: String(localized: "<路径>", bundle: AppLanguage.currentBundle))
    }

    /// 压成单行（取首个非空行、去除换行 / 连续空白）并裁剪到 `limit` 字符（含省略号）。
    static func clipSingleLine(_ text: String, limit: Int = maxMessageLength) -> String {
        let first = text
            .split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .first(where: { !$0.isEmpty }) ?? ""
        let single = first
            .split(whereSeparator: { $0 == "\r" || $0 == "\t" || $0 == " " })
            .joined(separator: " ")
        guard limit > 0 else { return "" }
        if single.count <= limit { return single }
        return String(single.prefix(limit - 1)) + "…"
    }
}
