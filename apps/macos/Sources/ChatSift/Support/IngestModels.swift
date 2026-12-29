import Foundation

/// 原文摄入的逐篇状态：`new` / `changed` / `unchanged` / `failed`；未知状态按原文展示。
enum IngestStatus: Equatable, Decodable {
    case new
    case changed
    case unchanged
    case failed
    case unknown(String)

    init(rawValue: String) {
        switch rawValue {
        case "new": self = .new
        case "changed": self = .changed
        case "unchanged": self = .unchanged
        case "failed": self = .failed
        default: self = .unknown(rawValue)
        }
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = (try? container.decode(String.self)) ?? ""
        self.init(rawValue: raw)
    }

    var rawValue: String {
        switch self {
        case .new: "new"
        case .changed: "changed"
        case .unchanged: "unchanged"
        case .failed: "failed"
        case let .unknown(raw): raw
        }
    }

    var label: String {
        switch self {
        case .new: String(localized: "新增", bundle: AppLanguage.currentBundle)
        case .changed: String(localized: "有更新", bundle: AppLanguage.currentBundle)
        case .unchanged: String(localized: "未变化", bundle: AppLanguage.currentBundle)
        case .failed: String(localized: "失败", bundle: AppLanguage.currentBundle)
        case let .unknown(raw): raw.isEmpty ? String(localized: "未知", bundle: AppLanguage.currentBundle) : raw
        }
    }

    var isPending: Bool {
        self == .new || self == .changed
    }
}

/// `sift ingest --json` 的单篇结果；缺字段按空值降级，`title` 缺失回退 `source`。
struct IngestItem: Decodable, Equatable {
    var source: String
    /// 后端返回的解析后原文绝对路径；旧 CLI 缺字段 / 异常值为 nil。
    var path: String?
    var title: String
    var status: IngestStatus
    var pages: [String]
    var log: String
    var error: String

    enum CodingKeys: String, CodingKey {
        case source, path, title, status, pages, log, error
    }

    /// 新 CLI 用专用 `status == "failed"`；旧 CLI 仅带非空 `error`，两者都按失败处理。
    var isFailed: Bool { status == .failed || !error.isEmpty }

    var failureMessage: String { error.isEmpty ? String(localized: "处理失败", bundle: AppLanguage.currentBundle) : error }

    init(
        source: String,
        path: String? = nil,
        title: String? = nil,
        status: IngestStatus = .new,
        pages: [String] = [],
        log: String = "",
        error: String = ""
    ) {
        self.source = source
        let trimmedPath = path?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        self.path = trimmedPath.isEmpty ? nil : trimmedPath
        let trimmedTitle = title?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        self.title = trimmedTitle.isEmpty ? source : trimmedTitle
        self.status = status
        self.pages = pages
        self.log = log
        self.error = error
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let source = (try? container.decode(String.self, forKey: .source)) ?? ""
        self.source = source
        let decodedPath = (try? container.decode(String.self, forKey: .path)) ?? ""
        let trimmedPath = decodedPath.trimmingCharacters(in: .whitespacesAndNewlines)
        path = trimmedPath.isEmpty ? nil : trimmedPath
        let decodedTitle = (try? container.decode(String.self, forKey: .title)) ?? ""
        let trimmedTitle = decodedTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        title = trimmedTitle.isEmpty ? source : trimmedTitle
        status = (try? container.decode(IngestStatus.self, forKey: .status)) ?? .unknown("")
        pages = (try? container.decode([String].self, forKey: .pages)) ?? []
        log = (try? container.decode(String.self, forKey: .log)) ?? ""
        error = (try? container.decode(String.self, forKey: .error)) ?? ""
    }
}

/// `sift ingest --json` 顶层结构；`dry_run` 缺省 false，`pages` / `items` 缺省空数组。
struct IngestResponse: Decodable, Equatable {
    var root: String
    var dryRun: Bool
    var pages: [String]
    var items: [IngestItem]

    enum CodingKeys: String, CodingKey {
        case root, pages, items
        case dryRun = "dry_run"
    }

    init(
        root: String = "",
        dryRun: Bool = false,
        pages: [String] = [],
        items: [IngestItem] = []
    ) {
        self.root = root
        self.dryRun = dryRun
        self.pages = pages
        self.items = items
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        root = (try? container.decode(String.self, forKey: .root)) ?? ""
        dryRun = (try? container.decode(Bool.self, forKey: .dryRun)) ?? false
        pages = (try? container.decode([String].self, forKey: .pages)) ?? []
        items = (try? container.decode([IngestItem].self, forKey: .items)) ?? []
    }

    var newCount: Int { items.filter { !$0.isFailed && $0.status == .new }.count }
    var changedCount: Int { items.filter { !$0.isFailed && $0.status == .changed }.count }
    var unchangedCount: Int { items.filter { !$0.isFailed && $0.status == .unchanged }.count }
    var pendingCount: Int { items.filter { !$0.isFailed && $0.status.isPending }.count }
    var failureCount: Int { items.filter(\.isFailed).count }
}

/// 原文摄入卡片的状态。
enum IngestPreviewState: Equatable {
    case idle
    case loading
    case loaded
    case empty
    case failed(String)

    var isLoading: Bool { self == .loading }

    var errorMessage: String? {
        if case let .failed(message) = self { return message }
        return nil
    }
}

/// 原文摄入子命令的纯逻辑：参数构造、JSON 解析、错误 / 空态识别与摘要文案。
enum IngestCLI {
    static let previewArguments = ["ingest", "--dry-run", "--json"]
    static let runArguments = ["ingest", "--json"]
    static let maxExplicitPaths = 300
    static let maxErrorLength = 160
    static let resultLimit = 50

    static let unsupportedMessage = String(localized: "当前 sift CLI 不支持 ingest，请更新 CLI 后重试", bundle: AppLanguage.currentBundle)
    static let missingCLIMessage = String(localized: "未找到 sift · 前往设置", bundle: AppLanguage.currentBundle)
    static let timeoutMessage = String(localized: "预览超时，请重试", bundle: AppLanguage.currentBundle)
    static let emptyTitle = String(localized: "raw/ 下暂无可摄入的原文", bundle: AppLanguage.currentBundle)
    static let emptyDetail = String(localized: "支持 raw/articles、raw/clippings、raw/notes、raw/personal 下的 Markdown；放入原文后点「刷新预览」。", bundle: AppLanguage.currentBundle)
    static let emptyErrorNeedle = "没有可摄入的 Markdown"
    static let legacySelectionNotice = String(localized: "当前 sift CLI 未返回原文绝对路径，更新 CLI 后可按篇选择；仍可摄入全部", bundle: AppLanguage.currentBundle)
    static let maxExplicitPathsNotice = String(localized: "按篇摄入一次最多 \(maxExplicitPaths) 篇，已保持原选择；可清空后重选，或全选待摄入走全量摄入", bundle: AppLanguage.currentBundle)

    /// 显式路径参数：空路径保持现有全量命令；非空按传入顺序追加。
    static func runArguments(paths: [String]) -> [String] {
        guard !paths.isEmpty else { return ["ingest", "--json"] }
        return ["ingest", "--json"] + paths
    }

    /// 可勾选：非失败、待摄入状态（new / changed）且带非空绝对路径。
    static func isSelectable(_ item: IngestItem) -> Bool {
        !item.isFailed && item.status.isPending && item.path != nil
    }

    /// 当前响应是否支持按篇选择；任一可摄入待摄入项缺少 path 即整卡降级。
    static func supportsSelection(in response: IngestResponse) -> Bool {
        response.items
            .filter { !$0.isFailed && $0.status.isPending }
            .allSatisfy { $0.path != nil }
    }

    static func pendingPaths(in response: IngestResponse) -> [String] {
        response.items
            .filter { !$0.isFailed && $0.status.isPending }
            .compactMap(\.path)
    }

    /// 按预览顺序展开当前选择中的待摄入绝对路径。
    static func selectedPendingPaths(
        in response: IngestResponse,
        from selectedPaths: Set<String>
    ) -> [String] {
        response.items
            .filter { !$0.isFailed && $0.status.isPending }
            .compactMap { item in
                guard let path = item.path, selectedPaths.contains(path) else { return nil }
                return path
            }
    }

    static func hiddenSelectedCount(
        in response: IngestResponse,
        selectedPaths: Set<String>
    ) -> Int {
        response.items
            .dropFirst(resultLimit)
            .filter { !$0.isFailed && $0.status.isPending }
            .filter { item in item.path.map(selectedPaths.contains) == true }
            .count
    }

    /// 全选待摄入不受 300 上限限制；严格子集最多 300 条。
    static func allowsSelection(count: Int, pendingCount: Int) -> Bool {
        if count >= pendingCount { return true }
        return count <= maxExplicitPaths
    }

    static func summaryText(for response: IngestResponse, selectedCount: Int) -> String {
        let unselected = max(0, response.pendingCount - selectedCount)
        let base = String(localized: "待摄入 \(response.pendingCount) 篇（新增 \(response.newCount) · 有更新 \(response.changedCount)）· 已选 \(selectedCount) 篇，未选待摄入 \(unselected) 篇 · 未变化 \(response.unchangedCount) 篇跳过", bundle: AppLanguage.currentBundle)
        return base + failureSuffix(for: response)
    }

    static func degradedSummaryText(for response: IngestResponse) -> String {
        let base = String(localized: "待摄入 \(response.pendingCount) 篇（新增 \(response.newCount) · 有更新 \(response.changedCount)）· 未变化 \(response.unchangedCount) 篇跳过", bundle: AppLanguage.currentBundle)
        return base + failureSuffix(for: response)
    }

    private static func failureSuffix(for response: IngestResponse) -> String {
        response.failureCount > 0 ? String(localized: " · 失败 \(response.failureCount) 篇", bundle: AppLanguage.currentBundle) : ""
    }

    static func hiddenNotice(
        hidden: Int,
        selectedHidden: Int,
        selectionSupported: Bool
    ) -> String? {
        guard hidden > 0 else { return nil }
        if selectionSupported {
            return String(localized: "另有 \(hidden) 篇未显示，其中 \(selectedHidden) 篇已选", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "另有 \(hidden) 篇未显示，运行时仍会全部处理", bundle: AppLanguage.currentBundle)
    }

    static func primaryTitle(
        pending: Int,
        unchanged: Int,
        selected: Int,
        supportsSelection: Bool,
        failureCount: Int = 0
    ) -> String {
        if pending == 0 && failureCount > 0 {
            return String(localized: "没有可摄入的原文（\(failureCount) 篇失败）", bundle: AppLanguage.currentBundle)
        }
        if supportsSelection {
            if pending == 0 {
                return String(localized: "没有待摄入的原文（\(unchanged) 篇未变化）", bundle: AppLanguage.currentBundle)
            }
            return selected > 0 ? String(localized: "摄入 \(selected) 篇原文", bundle: AppLanguage.currentBundle) : String(localized: "未选择要摄入的原文", bundle: AppLanguage.currentBundle)
        }
        if pending > 0 { return String(localized: "摄入 \(pending) 篇原文", bundle: AppLanguage.currentBundle) }
        return String(localized: "没有待摄入的原文（\(unchanged) 篇未变化）", bundle: AppLanguage.currentBundle)
    }

    /// 确认弹层中的选择摘要（旧 CLI 降级态返回 nil，维持现有说明）。
    static func confirmationSelectionText(
        for response: IngestResponse,
        selectedPaths: Set<String>,
        selectionSupported: Bool
    ) -> String? {
        guard selectionSupported else { return nil }
        let selected = selectedPendingPaths(in: response, from: selectedPaths)
        let unselected = max(0, response.pendingCount - selected.count)
        let hidden = hiddenItemCount(in: response)
        let hiddenSelected = hiddenSelectedCount(in: response, selectedPaths: selectedPaths)
        var parts = [
            String(localized: "已选 \(selected.count) 篇，未选待摄入 \(unselected) 篇，未变化 \(response.unchangedCount) 篇跳过。", bundle: AppLanguage.currentBundle),
        ]
        if hidden > 0 {
            parts.append(String(localized: "另有 \(hidden) 篇未显示，其中 \(hiddenSelected) 篇已选。", bundle: AppLanguage.currentBundle))
        }
        if selected.count >= response.pendingCount {
            parts.append(String(localized: "将按运行时 raw/ 处理全部待摄入原文（sift ingest --json）。", bundle: AppLanguage.currentBundle))
        } else {
            parts.append(String(localized: "将只摄入已选的 \(selected.count) 篇原文，未选原文保留在 raw/。", bundle: AppLanguage.currentBundle))
        }
        if response.failureCount > 0 {
            parts.append(String(localized: "另有 \(response.failureCount) 篇失败，运行时会逐项报错且不阻塞所选原文。", bundle: AppLanguage.currentBundle))
        }
        return parts.joined()
    }

    static func parseResponse(_ data: Data) -> IngestResponse? {
        try? JSONDecoder().decode(IngestResponse.self, from: data)
    }

    static func parseResponse(_ text: String) -> IngestResponse? {
        guard let data = text.data(using: .utf8) else { return nil }
        return parseResponse(data)
    }

    /// 旧 CLI 缺少 `ingest`：退出码 2 且 stderr 是 argparse 的非法子命令 / 用法错误。
    static func isUnsupportedCLI(exitCode: Int32, stderr: String, stdout: String = "") -> Bool {
        guard exitCode == 2 else { return false }
        let text = (stderr + "\n" + stdout).lowercased()
        return text.contains("invalid choice")
            || text.contains("usage:")
            || text.contains("unrecognized arguments")
            || text.contains("error: argument")
    }

    /// 空态：CLI 的 IngestError 明确说没有可摄入的 Markdown。
    static func isEmptyResult(stderr: String, stdout: String = "") -> Bool {
        (stderr + "\n" + stdout).contains(emptyErrorNeedle)
    }

    /// 首条有效非空行：跳过 CLI 失败留档提示与 Python traceback 框架。
    private static func firstMeaningfulLine(in text: String) -> String? {
        let lines = text
            .split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        func isNoise(_ line: String) -> Bool {
            line.hasPrefix("报错原文已写入 ")
                || line.hasPrefix("Traceback (most recent call last)")
                || line.hasPrefix("During handling of")
        }
        if lines.contains(where: { $0.hasPrefix("Traceback (most recent call last)") }) {
            return lines.last(where: { !isNoise($0) })
        }
        return lines.first(where: { !isNoise($0) })
    }

    /// 客户端依赖的 `IngestError` 文案（sift init / 无原文 / 写入失败等）原样单行展示；
    /// 其他错误加「摄入失败：」前缀。最终结果单行且不超过 160 字符。
    static func errorMessage(stderr: String, stdout: String = "", exitCode: Int32) -> String {
        let line = firstMeaningfulLine(in: stderr) ?? firstMeaningfulLine(in: stdout)
        guard let line, !line.isEmpty else {
            return String(localized: "摄入失败（\(ExitStatusPresentation.shortTitle(for: exitCode))）", bundle: AppLanguage.currentBundle)
        }
        let lower = line.lowercased()
        let looksLikeIngestError = line.hasPrefix("sift ")
            || line.contains(emptyErrorNeedle)
            || (line.unicodeScalars.contains(where: isCJK)
                && !lower.hasPrefix("error")
                && !lower.hasPrefix("usage")
                && !lower.contains("invalid choice"))
        if looksLikeIngestError {
            return clipSingleLine(line, limit: maxErrorLength)
        }
        let prefix = String(localized: "摄入失败：", bundle: AppLanguage.currentBundle)
        let room = max(1, maxErrorLength - prefix.count)
        return prefix + clipSingleLine(line, limit: room)
    }

    private static func isCJK(_ scalar: Unicode.Scalar) -> Bool {
        (0x3400...0x9FFF).contains(scalar.value)
    }

    /// 压成单行（取首个非空行、去除换行 / 连续空白）并裁剪到 `limit` 字符（含省略号）。
    static func clipSingleLine(_ text: String, limit: Int = maxErrorLength) -> String {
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

    /// 从混有 stderr 提示 / 日志路径提示 / 其他日志的输出中提取最外层合法 JSON 对象。
    static func extractJSONObject(from text: String) -> String? {
        var searchStart = text.startIndex
        while let brace = text[searchStart...].firstIndex(of: "{") {
            if let end = matchingBrace(from: brace, in: text) {
                let candidate = String(text[brace...end])
                if let data = candidate.data(using: .utf8),
                   (try? JSONSerialization.jsonObject(with: data)) != nil {
                    return candidate
                }
            }
            searchStart = text.index(after: brace)
        }
        return nil
    }

    private static func matchingBrace(from start: String.Index, in text: String) -> String.Index? {
        var depth = 0
        var inString = false
        var escaped = false
        var index = start
        while index < text.endIndex {
            let character = text[index]
            if inString {
                if escaped {
                    escaped = false
                } else if character == "\\" {
                    escaped = true
                } else if character == "\"" {
                    inString = false
                }
            } else {
                switch character {
                case "\"":
                    inString = true
                case "{":
                    depth += 1
                case "}":
                    depth -= 1
                    if depth == 0 { return index }
                default:
                    break
                }
            }
            index = text.index(after: index)
        }
        return nil
    }

    /// 页面路径相对 wiki 根目录的展示形式；不在根内时原样返回。
    static func displayPath(_ path: String, root: String) -> String {
        guard !root.isEmpty else { return path }
        let rootPath = URL(fileURLWithPath: root, isDirectory: true).standardizedFileURL.path
        let prefix = rootPath.hasSuffix("/") ? rootPath : rootPath + "/"
        let fullPath = URL(fileURLWithPath: path).standardizedFileURL.path
        if fullPath.hasPrefix(prefix) {
            return String(fullPath.dropFirst(prefix.count))
        }
        return path
    }

    /// 卡片列表最多展示的条目与实际未显示数量。
    static func visibleItems(in response: IngestResponse) -> [IngestItem] {
        Array(response.items.prefix(resultLimit))
    }

    static func hiddenItemCount(in response: IngestResponse) -> Int {
        max(0, response.items.count - resultLimit)
    }

    /// 结果页路径必须规范化并解析符号链接后位于 `wiki/` 根目录下。
    static let rejectedPathHint = String(localized: "该页面不在知识库 wiki/ 下或已不存在，已忽略", bundle: AppLanguage.currentBundle)

    static func isPath(_ path: String, insideWikiRoot root: String) -> Bool {
        guard !root.isEmpty, !path.isEmpty else { return false }
        let rootURL = URL(fileURLWithPath: root, isDirectory: true)
            .resolvingSymlinksInPath()
            .standardizedFileURL
        guard rootURL.path != "/", !rootURL.path.isEmpty else { return false }
        let rootPath = rootURL.path.hasSuffix("/") ? rootURL.path : rootURL.path + "/"
        let candidate = URL(fileURLWithPath: path)
            .resolvingSymlinksInPath()
            .standardizedFileURL
            .path
        return candidate.hasPrefix(rootPath)
    }

    /// 执行结果的可读日志摘要；不包含整段 JSON、原文正文或提示词。
    static func summaryLines(for response: IngestResponse) -> [String] {
        var lines: [String] = []
        for item in response.items {
            if item.isFailed {
                let reason = clipSingleLine(item.failureMessage, limit: maxErrorLength)
                lines.append(String(localized: "失败：\(item.source) — \(reason)", bundle: AppLanguage.currentBundle))
            } else if item.status == .unchanged {
                lines.append(String(localized: "跳过（未变化）：\(item.source)", bundle: AppLanguage.currentBundle))
            } else if !item.pages.isEmpty {
                let shown = item.pages
                    .map { displayPath($0, root: response.root) }
                    .joined(separator: "、")
                lines.append(String(localized: "摄入 \(item.source)：写入 \(item.pages.count) 页（\(shown)）", bundle: AppLanguage.currentBundle))
            } else {
                let log = clipSingleLine(item.log, limit: maxErrorLength)
                lines.append("\(item.source)：\(log.isEmpty ? String(localized: "没有需要沉淀的页面", bundle: AppLanguage.currentBundle) : log)")
            }
        }
        return lines
    }
}
