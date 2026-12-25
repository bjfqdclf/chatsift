import Foundation

/// 一条来自最近窗口的未完成待办（只读派生，不回写原文件）。
struct TodoOverviewItem: Equatable, Hashable, Identifiable {
    let day: String
    let text: String
    let priority: String
    let source: String
    let url: URL

    var id: String { "\(day)|\(url.path)|\(text)|\(priority)|\(source)" }
}

/// 最近 14 天未完成待办总览；由 `VaultScanner` 在总览快照里只读附带。
struct TodoOverview: Equatable {
    let todoRoot: URL
    let openCount: Int
    let windowDays: Int
    let items: [TodoOverviewItem]
    /// 已生成的 `wiki/TODO.md`；不存在时为 nil，由「查看全部」回退打开待办目录。
    let pageURL: URL?

    func recentItems(limit: Int) -> [TodoOverviewItem] {
        guard limit > 0 else { return [] }
        return Array(items.prefix(limit))
    }
}

/// 与 Python `chatsift.kb.scan_open_todos` 同口径的只读待办扫描。
enum TodoScanner {
    static let windowDays = 14

    /// 从待办目录扫描窗口内 `## 待办` 的未勾选条目。
    /// 缺目录 / 列举失败返回 nil；空目录或全部跳过返回 `openCount == 0`。
    static func scan(todoRoot: URL, wikiRoot: URL?, today: String = SiftDate.today) -> TodoOverview? {
        guard let anchor = parseDay(today) else { return nil }
        let fm = FileManager.default
        var isDirectory: ObjCBool = false
        guard fm.fileExists(atPath: todoRoot.path, isDirectory: &isDirectory), isDirectory.boolValue else {
            return nil
        }
        let files: [URL]
        do {
            files = try fm.contentsOfDirectory(
                at: todoRoot,
                includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey],
                options: [.skipsHiddenFiles]
            )
        } catch {
            return nil
        }

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        guard let start = calendar.date(byAdding: .day, value: -(windowDays - 1), to: anchor) else {
            return nil
        }

        var dated: [(day: Date, url: URL)] = []
        for file in files {
            let name = file.lastPathComponent
            if name.hasPrefix(".") || !name.hasSuffix(".md") { continue }
            let stem = String(name.dropLast(3))
            guard let day = parseDay(stem) else { continue }
            guard day >= start && day <= anchor else { continue }
            guard let values = try? file.resourceValues(forKeys: [.isSymbolicLinkKey, .isRegularFileKey]) else {
                continue
            }
            if values.isSymbolicLink == true || values.isRegularFile != true { continue }
            dated.append((day, file))
        }
        dated.sort { $0.day > $1.day }

        var items: [TodoOverviewItem] = []
        for entry in dated {
            guard let data = try? Data(contentsOf: entry.url),
                  let text = String(data: data, encoding: .utf8) else { continue }
            items.append(contentsOf: parse(text: text, day: String(entry.url.lastPathComponent.dropLast(3)), fileURL: entry.url))
        }

        var pageURL: URL?
        if let wikiRoot {
            let candidate = wikiRoot.appendingPathComponent("TODO.md")
            if fm.fileExists(atPath: candidate.path) { pageURL = candidate }
        }
        return TodoOverview(
            todoRoot: todoRoot,
            openCount: items.count,
            windowDays: windowDays,
            items: items,
            pageURL: pageURL
        )
    }

    /// 解析单日待办文本：只收集 `## 待办` 小节内行首 0 缩进的 `- [ ] ` 行，跳过代码围栏。
    static func parse(text: String, day: String, fileURL: URL) -> [TodoOverviewItem] {
        var items: [TodoOverviewItem] = []
        var inside = false
        var fence: String?
        for line in text.components(separatedBy: .newlines) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if let currentFence = fence {
                if trimmed.hasPrefix(currentFence) { fence = nil }
                continue
            }
            if trimmed.hasPrefix("```") {
                fence = "```"
                continue
            }
            if trimmed.hasPrefix("~~~") {
                fence = "~~~"
                continue
            }
            if let heading = todoHeading(line) {
                inside = heading == "待办"
                continue
            }
            guard inside, line.hasPrefix("- [ ]") else { continue }
            let after = line.dropFirst(5)
            guard let first = after.first, first.isWhitespace else { continue }
            let body = after.drop(while: { $0.isWhitespace })
            let parts = body.components(separatedBy: "｜")
            let itemText = parts[0].trimmingCharacters(in: .whitespacesAndNewlines)
            if itemText.isEmpty || itemText == "无" || itemText == "（暂无）" { continue }
            var priority: String?
            var source: String?
            for part in parts.dropFirst() {
                let segment = part.trimmingCharacters(in: .whitespacesAndNewlines)
                if priority == nil, segment.hasPrefix("优先级：") || segment.hasPrefix("优先级:") {
                    priority = String(segment.dropFirst(4)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
                if source == nil, segment.hasPrefix("来源：") || segment.hasPrefix("来源:") {
                    source = String(segment.dropFirst(3)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
            }
            items.append(
                TodoOverviewItem(
                    day: day,
                    text: itemText,
                    priority: priority ?? "",
                    source: source ?? "",
                    url: fileURL
                )
            )
        }
        return items
    }

    /// 二级标题文本：`##` 后必须有空白，且不能是三级标题。
    private static func todoHeading(_ line: String) -> String? {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        guard trimmed.hasPrefix("##"), !trimmed.hasPrefix("###") else { return nil }
        let rest = trimmed.dropFirst(2)
        guard let first = rest.first, first.isWhitespace else { return nil }
        return rest.trimmingCharacters(in: .whitespaces)
    }

    /// 严格解析 `YYYY-MM-DD` 为上海时区自然日，非法日期返回 nil。
    private static func parseDay(_ day: String) -> Date? {
        let parts = day.split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 3, parts[0].count == 4, parts[1].count == 2, parts[2].count == 2,
              let year = Int(parts[0]), let month = Int(parts[1]), let dayOfMonth = Int(parts[2]),
              (1...9999).contains(year) else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = dayOfMonth
        guard let date = calendar.date(from: components) else { return nil }
        let back = calendar.dateComponents([.year, .month, .day], from: date)
        guard back.year == year, back.month == month, back.day == dayOfMonth else { return nil }
        return date
    }
}
