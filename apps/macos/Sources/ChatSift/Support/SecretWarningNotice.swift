import Foundation

/// 一条本地凭据扫描命中（只含路径、行号与类型，不含任何原文值）。
struct SecretWarningItem: Equatable, Hashable, Identifiable {
    let file: String
    let line: Int
    let kind: String

    var id: String { "\(file):\(line):\(kind)" }
}

/// 从 CLI 输出行 / `--json` 字段提取的凭据提示；纯解析，不重复实现检测规则。
struct SecretWarningNotice: Equatable {
    var items: [SecretWarningItem]
    /// 汇总计数（优先取 CLI 汇总行的 N；只有 JSON 命中条目时回退为条目数）。
    var totalCount: Int
    /// 是否为 `--redact-secrets` 已打码模式。
    var isRedacted: Bool
    /// 命中超过 50 处时 CLI 会标记截断。
    var truncated: Bool
    /// 输出里出现 `--redact-secrets`（警告提示用户可用该参数打码）。
    var suggestsRedact: Bool

    init(
        items: [SecretWarningItem] = [],
        totalCount: Int = 0,
        isRedacted: Bool = false,
        truncated: Bool = false,
        suggestsRedact: Bool = false
    ) {
        self.items = items
        self.totalCount = totalCount
        self.isRedacted = isRedacted
        self.truncated = truncated
        self.suggestsRedact = suggestsRedact
    }

    var hasWarnings: Bool {
        totalCount > 0 || !items.isEmpty
    }

    /// 解析单行 CLI 输出；不匹配返回 nil。剥离 ANSI 样式，兼容 `NO_COLOR` / 非终端输出。
    static func parse(line rawLine: String) -> SecretWarningNotice? {
        let line = stripANSI(rawLine)
            .replacingOccurrences(of: "\r", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !line.isEmpty else { return nil }

        var notice = SecretWarningNotice()
        var matched = false

        if let item = parseWarningLine(line) {
            notice.items = [item]
            notice.totalCount = 1
            matched = true
        }

        if let value = firstCapture(line, pattern: "发现\\s*(\\d+)\\s*处疑似凭据"),
           let count = Int(value) {
            notice.totalCount = max(notice.totalCount, count)
            matched = true
        }
        if let value = firstCapture(line, pattern: "已打码\\s*(\\d+)\\s*处疑似凭据"),
           let count = Int(value) {
            notice.totalCount = max(notice.totalCount, count)
            notice.isRedacted = true
            matched = true
        }
        if line.contains("仅显示前 50 处") || firstCapture(line, pattern: "仅显示前\\s*\\d+\\s*处") != nil {
            notice.truncated = true
            matched = true
        }
        if line.contains("--redact-secrets") {
            notice.suggestsRedact = true
            matched = true
        }

        return matched ? notice : nil
    }

    /// 汇总一段命令输出（按行解析，合并条目并取最大汇总计数）。
    static func parse(lines rawLines: [String]) -> SecretWarningNotice? {
        var result: SecretWarningNotice?
        for rawLine in rawLines {
            guard let notice = parse(line: rawLine) else { continue }
            result = result.map { mergeSingleOutput($0, notice) } ?? notice
        }
        guard var final = result else { return nil }
        final.totalCount = max(final.totalCount, final.items.count)
        return final.hasWarnings || final.suggestsRedact || final.truncated ? final : nil
    }

    /// 解析整段输出：同时兼容 CLI 文本行与 stdout JSON（`secret_warnings` / `secret_warnings_truncated`）。
    static func parse(text: String) -> SecretWarningNotice? {
        let lines = text.components(separatedBy: .newlines)
        var result = parse(lines: lines)
        if let jsonNotice = parseJSON(text) {
            if let existing = result {
                result = mergeSingleOutput(existing, jsonNotice)
            } else {
                result = jsonNotice
            }
        }
        guard var final = result else { return nil }
        final.totalCount = max(final.totalCount, final.items.count)
        return final
    }

    /// 解析 stdout JSON 里的可选凭据字段；缺字段 / 类型错误忽略，解析失败返回 nil。
    static func parseJSON(_ text: String) -> SecretWarningNotice? {
        guard let candidate = extractJSONObject(from: text),
              let data = candidate.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return nil
        }

        var items: [SecretWarningItem] = []
        if let rawWarnings = object["secret_warnings"] as? [Any] {
            for rawEntry in rawWarnings {
                guard let entry = rawEntry as? [String: Any],
                      let file = entry["file"] as? String,
                      !file.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                      let lineNumber = strictInt(entry["line"]),
                      let kind = entry["kind"] as? String,
                      !kind.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                    continue
                }
                let item = SecretWarningItem(
                    file: file,
                    line: lineNumber,
                    kind: kind.trimmingCharacters(in: .whitespacesAndNewlines)
                )
                if !items.contains(item) { items.append(item) }
            }
        }
        guard !items.isEmpty else { return nil }
        let truncated = (object["secret_warnings_truncated"] as? Bool) ?? false
        return SecretWarningNotice(
            items: items,
            totalCount: items.count,
            isRedacted: false,
            truncated: truncated,
            suggestsRedact: false
        )
    }

    /// 展示文案；无命中返回 nil。`redact` 模式显示已打码计数。
    func caption() -> String? {
        guard hasWarnings else { return nil }
        let base: String
        if isRedacted {
            base = String(localized: "已打码 \(totalCount) 处疑似凭据", bundle: AppLanguage.currentBundle)
        } else {
            base = String(localized: "⚠️ 发现 \(totalCount) 处疑似凭据（未修改内容，可用 --redact-secrets 打码）", bundle: AppLanguage.currentBundle)
        }
        guard truncated else { return base }
        return base + String(localized: "（仅显示前 50 处）", bundle: AppLanguage.currentBundle)
    }

    /// 给 VoiceOver 的完整可访问性文案；无命中返回 nil。
    func accessibilityLabel() -> String? {
        guard let caption = caption() else { return nil }
        if isRedacted {
            return String(localized: "\(caption)。本次写入内容已替换为 [REDACTED:类型] 占位符，旧笔记与备份不会回溯清理", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "\(caption)。凭据扫描只在本地基于高置信特征提示，不保证覆盖全部敏感内容", bundle: AppLanguage.currentBundle)
    }

    // MARK: - 私有解析

    private static func mergeSingleOutput(_ lhs: SecretWarningNotice, _ rhs: SecretWarningNotice) -> SecretWarningNotice {
        var merged = lhs
        for item in rhs.items where !merged.items.contains(item) {
            merged.items.append(item)
        }
        merged.totalCount = max(lhs.totalCount, rhs.totalCount, merged.items.count)
        merged.isRedacted = lhs.isRedacted || rhs.isRedacted
        merged.truncated = lhs.truncated || rhs.truncated
        merged.suggestsRedact = lhs.suggestsRedact || rhs.suggestsRedact
        return merged
    }

    private static func parseWarningLine(_ line: String) -> SecretWarningItem? {
        guard line.contains("凭据提示") else { return nil }
        guard let regex = try? NSRegularExpression(
            pattern: "凭据提示\\s*[：:]\\s*(.+):(\\d+)\\s*[·・•]\\s*([^\\s（(]+)",
            options: []
        ) else { return nil }
        let nsRange = NSRange(line.startIndex..<line.endIndex, in: line)
        guard let match = regex.firstMatch(in: line, options: [], range: nsRange),
              match.numberOfRanges == 4,
              let fileRange = Range(match.range(at: 1), in: line),
              let lineRange = Range(match.range(at: 2), in: line),
              let kindRange = Range(match.range(at: 3), in: line),
              let lineNumber = Int(line[lineRange]) else {
            return nil
        }
        let file = String(line[fileRange]).trimmingCharacters(in: .whitespacesAndNewlines)
        let kind = String(line[kindRange]).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !file.isEmpty, !kind.isEmpty else { return nil }
        return SecretWarningItem(file: file, line: lineNumber, kind: kind)
    }

    private static func strictInt(_ any: Any?) -> Int? {
        guard let number = any as? NSNumber else { return nil }
        // JSON 里的 true / false 也会桥接成 NSNumber，需要排除。
        guard CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        let value = number.intValue
        return value >= 0 ? value : nil
    }

    private static func stripANSI(_ text: String) -> String {
        guard text.unicodeScalars.contains("\u{001B}") else { return text }
        guard let regex = try? NSRegularExpression(pattern: "\u{001B}\\[[0-9;?]*[A-Za-z]") else {
            return text
        }
        let nsRange = NSRange(text.startIndex..<text.endIndex, in: text)
        return regex.stringByReplacingMatches(in: text, options: [], range: nsRange, withTemplate: "")
    }

    private static func firstCapture(_ text: String, pattern: String) -> String? {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: []),
              let match = regex.firstMatch(
                  in: text,
                  options: [],
                  range: NSRange(text.startIndex..<text.endIndex, in: text)
              ),
              match.numberOfRanges > 1,
              let range = Range(match.range(at: 1), in: text) else { return nil }
        return String(text[range])
    }

    private static func extractJSONObject(from text: String) -> String? {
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
}
