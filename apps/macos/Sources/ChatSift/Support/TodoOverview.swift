import Foundation

/// 待办视图分组方式（与 Python `chatsift.kb.TODO_GROUPINGS` 保持一致）。
enum TodoGrouping: String, CaseIterable, Identifiable {
    case day
    case week
    case month
    case source
    case project

    var id: String { rawValue }

    var title: String {
        switch self {
        case .day: String(localized: "按日期", bundle: AppLanguage.currentBundle)
        case .week: String(localized: "按周", bundle: AppLanguage.currentBundle)
        case .month: String(localized: "按月", bundle: AppLanguage.currentBundle)
        case .source: String(localized: "按来源", bundle: AppLanguage.currentBundle)
        case .project: String(localized: "按项目", bundle: AppLanguage.currentBundle)
        }
    }

    static func parse(_ raw: Any?) -> TodoGrouping {
        guard let text = (raw as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased() else { return .day }
        return TodoGrouping(rawValue: text) ?? .day
    }
}

/// 自动对账预算与阈值（`.chatsift-todo.json` 的 `auto_reconcile`）。
struct TodoAutoReconcileSettings: Equatable {
    static let defaultMaxCallsPerDay = 3
    static let defaultMinIntervalMinutes = 180
    static let defaultAutoCompleteThreshold = 0.85
    static let defaultConfirmThreshold = 0.55

    var enabled: Bool = true
    var maxLlmCallsPerDay: Int = defaultMaxCallsPerDay
    var minIntervalMinutes: Int = defaultMinIntervalMinutes
    var autoCompleteThreshold: Double = defaultAutoCompleteThreshold
    var confirmThreshold: Double = defaultConfirmThreshold

    init() {}

    var dictionary: [String: Any] {
        [
            "enabled": enabled,
            "max_llm_calls_per_day": maxLlmCallsPerDay,
            "min_interval_minutes": minIntervalMinutes,
            "auto_complete_threshold": autoCompleteThreshold,
            "confirm_threshold": confirmThreshold,
        ]
    }

    static func from(dictionary: Any?) -> TodoAutoReconcileSettings {
        guard let payload = dictionary as? [String: Any] else { return TodoAutoReconcileSettings() }
        let fallback = TodoAutoReconcileSettings()
        var settings = TodoAutoReconcileSettings()
        if payload.keys.contains("enabled") {
            settings.enabled = jsonBool(payload["enabled"]) ?? fallback.enabled
        }
        if let calls = jsonInt(payload["max_llm_calls_per_day"]),
           (0...100).contains(calls) {
            settings.maxLlmCallsPerDay = calls
        }
        if let interval = jsonInt(payload["min_interval_minutes"]),
           (0...(7 * 24 * 60)).contains(interval) {
            settings.minIntervalMinutes = interval
        }
        if let auto = jsonDouble(payload["auto_complete_threshold"]),
           (0.0...1.0).contains(auto) {
            settings.autoCompleteThreshold = auto
        }
        if let confirm = jsonDouble(payload["confirm_threshold"]),
           (0.0...1.0).contains(confirm) {
            settings.confirmThreshold = confirm
        }
        if settings.confirmThreshold > settings.autoCompleteThreshold {
            settings.confirmThreshold = fallback.confirmThreshold
            settings.autoCompleteThreshold = fallback.autoCompleteThreshold
        }
        return settings
    }
}

/// 客户端读取 / 写回的待办配置（与 CLI `.chatsift-todo.json` 共用）。
struct TodoConfig: Equatable {
    static let fileName = ".chatsift-todo.json"
    static let defaultWindowDays = 14
    static let defaultTitle = "跨天未完成待办"
    static let defaultTTLByPriority: [String: Int] = ["高": 14, "中": 7, "低": 3, "": 7]
    static let defaultDueGraceDays = 1
    static let defaultAutoExtendOnMention = true
    static let defaultArchiveRetentionDays = 30
    static let defaultSyncMarkdownCheckbox = true

    var windowDays: Int = defaultWindowDays
    var windows: [Int] = []
    var priority: String = ""
    var highOnly: Bool = false
    var groupBy: TodoGrouping = .day
    var dedupe: Bool = false
    var title: String = defaultTitle
    var pinned: [String] = []
    var review: Bool = false
    var remind: Bool = false
    var ttlByPriority: [String: Int] = TodoConfig.defaultTTLByPriority
    var dueGraceDays: Int = TodoConfig.defaultDueGraceDays
    var autoExtendOnMention: Bool = TodoConfig.defaultAutoExtendOnMention
    var archiveRetentionDays: Int = TodoConfig.defaultArchiveRetentionDays
    var autoReconcile: TodoAutoReconcileSettings = TodoAutoReconcileSettings()
    var syncMarkdownCheckbox: Bool = TodoConfig.defaultSyncMarkdownCheckbox

    init() {}

    static func configRoot(for todoRoot: URL) -> URL {
        let parent = todoRoot.deletingLastPathComponent()
        if parent.lastPathComponent == "raw" {
            return parent.deletingLastPathComponent()
        }
        return parent
    }

    static func configURL(for todoRoot: URL) -> URL {
        configRoot(for: todoRoot).appendingPathComponent(fileName)
    }

    static func load(todoRoot: URL) -> TodoConfig {
        let url = configURL(for: todoRoot)
        guard let data = try? Data(contentsOf: url),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return TodoConfig()
        }
        return from(dictionary: object)
    }

    static func from(dictionary: [String: Any]) -> TodoConfig {
        var config = TodoConfig()
        if let number = intValue(dictionary["window_days"]), (1...366).contains(number) {
            config.windowDays = number
        }
        if let rawWindows = dictionary["windows"] as? [Any] {
            config.windows = normalizeWindows(rawWindows)
        }
        if let priority = dictionary["priority"] as? String {
            config.priority = priority.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if let highOnly = boolValue(dictionary["high_only"]) {
            config.highOnly = highOnly
        }
        config.groupBy = TodoGrouping.parse(dictionary["group_by"])
        if let dedupe = boolValue(dictionary["dedupe"]) {
            config.dedupe = dedupe
        }
        if let title = dictionary["title"] as? String {
            let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { config.title = trimmed }
        }
        if let rawPinned = dictionary["pinned"] as? [Any] {
            var result: [String] = []
            for item in rawPinned {
                guard let text = (item as? String)?
                    .trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { continue }
                if !result.contains(text) { result.append(text) }
            }
            config.pinned = result
        }
        if let review = boolValue(dictionary["review"]) {
            config.review = review
        }
        if let remind = boolValue(dictionary["remind"]) {
            config.remind = remind
        }
        config.ttlByPriority = parseTTLByPriority(dictionary["ttl_by_priority"])
        if let grace = intValue(dictionary["due_grace_days"]), (0...365).contains(grace) {
            config.dueGraceDays = grace
        }
        if dictionary.keys.contains("auto_extend_on_mention") {
            config.autoExtendOnMention = boolValue(dictionary["auto_extend_on_mention"])
                ?? TodoConfig.defaultAutoExtendOnMention
        }
        if let retention = intValue(dictionary["archive_retention_days"]),
           (0...3650).contains(retention) {
            config.archiveRetentionDays = retention
        }
        config.autoReconcile = TodoAutoReconcileSettings.from(dictionary: dictionary["auto_reconcile"])
        if dictionary.keys.contains("sync_markdown_checkbox") {
            config.syncMarkdownCheckbox = boolValue(dictionary["sync_markdown_checkbox"])
                ?? TodoConfig.defaultSyncMarkdownCheckbox
        }
        return config
    }

    var dictionary: [String: Any] {
        [
            "window_days": windowDays,
            "windows": windows,
            "priority": priority,
            "high_only": highOnly,
            "group_by": groupBy.rawValue,
            "dedupe": dedupe,
            "title": title,
            "pinned": pinned,
            "review": review,
            "remind": remind,
            "ttl_by_priority": ttlByPriority,
            "due_grace_days": dueGraceDays,
            "auto_extend_on_mention": autoExtendOnMention,
            "archive_retention_days": archiveRetentionDays,
            "auto_reconcile": autoReconcile.dictionary,
            "sync_markdown_checkbox": syncMarkdownCheckbox,
        ]
    }

    func save(todoRoot: URL) throws {
        let url = Self.configURL(for: todoRoot)
        let data = try JSONSerialization.data(
            withJSONObject: dictionary,
            options: [.prettyPrinted, .sortedKeys]
        )
        let text = String(decoding: data, as: UTF8.self) + "\n"
        try FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
        try text.write(to: url, atomically: true, encoding: .utf8)
    }

    static func intValue(_ value: Any?) -> Int? {
        jsonInt(value)
    }

    static func boolValue(_ value: Any?) -> Bool? {
        jsonBool(value)
    }

    private static func parseTTLByPriority(_ value: Any?) -> [String: Int] {
        var result = defaultTTLByPriority
        guard let payload = value as? [String: Any] else { return result }
        for key in defaultTTLByPriority.keys {
            guard let raw = payload[key], !(raw is NSNull) else {
                if payload.keys.contains(key) { result[key] = 0 }
                continue
            }
            if let number = jsonInt(raw), (0...3650).contains(number) {
                result[key] = number
            }
        }
        return result
    }

    private static func normalizeWindows(_ raw: [Any]) -> [Int] {
        var result: [Int] = []
        for item in raw {
            guard let number = intValue(item), (1...366).contains(number) else { continue }
            if !result.contains(number) { result.append(number) }
        }
        return result
    }
}

/// 一条来自最近窗口的未完成待办（只读派生，不回写原文件）。
struct TodoOverviewItem: Equatable, Hashable, Identifiable {
    let day: String
    let text: String
    let priority: String
    let source: String
    let project: String
    let url: URL
    let pinned: Bool
    /// 跨天去重合并时记录的重复日期（不含保留的最新日期）。
    let duplicateDays: [String]
    let detail: String
    let status: String
    let ledgerID: String
    let version: Int
    let mentions: Int
    let daysUntilExpiry: Int?
    let dueAt: String
    let expiresAt: String
    let resolutionEvidence: String
    let resolutionBy: String
    let resolutionConfidence: Double?

    init(
        day: String,
        text: String,
        priority: String,
        source: String,
        url: URL,
        project: String = "",
        pinned: Bool = false,
        duplicateDays: [String] = [],
        detail: String = "",
        status: String = "open",
        ledgerID: String = "",
        version: Int = 1,
        mentions: Int = 1,
        daysUntilExpiry: Int? = nil,
        dueAt: String = "",
        expiresAt: String = "",
        resolutionEvidence: String = "",
        resolutionBy: String = "",
        resolutionConfidence: Double? = nil
    ) {
        self.day = day
        self.text = text
        self.priority = priority
        self.source = source
        self.project = project
        self.url = url
        self.pinned = pinned
        self.duplicateDays = duplicateDays
        self.detail = detail
        self.status = status
        self.ledgerID = ledgerID
        self.version = version
        self.mentions = mentions
        self.daysUntilExpiry = daysUntilExpiry
        self.dueAt = dueAt
        self.expiresAt = expiresAt
        self.resolutionEvidence = resolutionEvidence
        self.resolutionBy = resolutionBy
        self.resolutionConfidence = resolutionConfidence
    }

    var id: String {
        if !ledgerID.isEmpty { return ledgerID }
        return "\(day)|\(url.path)|\(text)|\(priority)|\(source)|\(project)|\(pinned)"
    }

    var displayText: String {
        if duplicateDays.isEmpty { return text }
        return String(localized: "\(text)（另见 \(duplicateDays.joined(separator: "、"))）", bundle: AppLanguage.currentBundle)
    }

    var isLedgerItem: Bool { !ledgerID.isEmpty }
    var isNeedsConfirm: Bool { status == "needs_confirm" }
    var isAutoHandled: Bool { ["auto_done", "superseded", "expired"].contains(status) }
    var isExpiringSoon: Bool {
        guard let daysUntilExpiry else { return false }
        return (0...2).contains(daysUntilExpiry)
    }
}

/// 分组后的待办小节，用于客户端周 / 月 / 来源 / 项目视图。
struct TodoSection: Identifiable, Equatable {
    let title: String
    let items: [TodoOverviewItem]

    var id: String { title }
}

/// 最近窗口未完成待办总览；由 `VaultScanner` 在总览快照里只读附带。
struct TodoOverview: Equatable {
    let todoRoot: URL
    let openCount: Int
    let windowDays: Int
    let items: [TodoOverviewItem]
    /// 已生成的 `wiki/TODO.md`；不存在时为 nil，由「查看全部」回退打开待办目录。
    let pageURL: URL?
    let config: TodoConfig
    /// 过滤前的原始未完成总数（用于界面提示已筛选）。
    let unfilteredCount: Int
    let ledgerUsed: Bool
    /// LLM 中置信度判定完成、等待用户轻确认的条目。
    let needsConfirmItems: [TodoOverviewItem]
    /// 系统已自动处理的条目（auto_done / superseded / expired），默认折叠。
    let handledItems: [TodoOverviewItem]
    let budget: TodoLedgerBudget?
    let today: String

    init(
        todoRoot: URL,
        openCount: Int,
        windowDays: Int,
        items: [TodoOverviewItem],
        pageURL: URL?,
        config: TodoConfig = TodoConfig(),
        unfilteredCount: Int? = nil,
        ledgerUsed: Bool = false,
        needsConfirmItems: [TodoOverviewItem] = [],
        handledItems: [TodoOverviewItem] = [],
        budget: TodoLedgerBudget? = nil,
        today: String = ""
    ) {
        self.todoRoot = todoRoot
        self.openCount = openCount
        self.windowDays = windowDays
        self.items = items
        self.pageURL = pageURL
        self.config = config
        self.unfilteredCount = unfilteredCount ?? openCount
        self.ledgerUsed = ledgerUsed
        self.needsConfirmItems = needsConfirmItems
        self.handledItems = handledItems
        self.budget = budget
        self.today = today
    }

    var autoDoneCount: Int {
        handledItems.filter { $0.status == "auto_done" || $0.status == "superseded" }.count
    }

    var expiredCount: Int {
        handledItems.filter { $0.status == "expired" }.count
    }

    var todayReconcileCalls: Int {
        guard let budget, !today.isEmpty, budget.date == today else { return 0 }
        return budget.llmCallsUsed
    }

    var todayReconcileLimit: Int {
        config.autoReconcile.maxLlmCallsPerDay
    }

    func recentItems(limit: Int) -> [TodoOverviewItem] {
        guard limit > 0 else { return [] }
        return Array(items.prefix(limit))
    }

    /// 按置顶 / 日期 / 周 / 月 / 来源 / 项目分组。
    func groupedItems(by grouping: TodoGrouping? = nil) -> [TodoSection] {
        let mode = grouping ?? config.groupBy
        var sections: [TodoSection] = []
        let pinnedItems = items.filter(\.pinned)
        let rest = items.filter { !$0.pinned }
        if !pinnedItems.isEmpty {
            sections.append(TodoSection(title: String(localized: "置顶", bundle: AppLanguage.currentBundle), items: pinnedItems))
        }
        var order: [String] = []
        var groups: [String: [TodoOverviewItem]] = [:]
        for item in rest {
            let label: String
            switch mode {
            case .day:
                label = item.day
            case .week:
                label = TodoPeriod.weekLabel(day: item.day)
            case .month:
                label = TodoPeriod.monthLabel(day: item.day)
            case .source:
                label = item.source.isEmpty ? String(localized: "未标注来源", bundle: AppLanguage.currentBundle) : item.source
            case .project:
                label = item.project.isEmpty ? String(localized: "未标注项目", bundle: AppLanguage.currentBundle) : item.project
            }
            if groups[label] == nil {
                order.append(label)
                groups[label] = []
            }
            groups[label, default: []].append(item)
        }
        for label in order {
            sections.append(TodoSection(title: label, items: groups[label] ?? []))
        }
        return sections
    }
}

enum TodoPeriod {
    static func monthLabel(day: String) -> String {
        String(day.prefix(7))
    }

    static func weekLabel(day: String) -> String {
        guard let date = TodoScanner.parseDay(day) else { return day }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        calendar.firstWeekday = 2
        let components = calendar.dateComponents([.yearForWeekOfYear, .weekOfYear], from: date)
        guard let year = components.yearForWeekOfYear, let week = components.weekOfYear else {
            return day
        }
        return String(format: "%04d-W%02d", year, week)
    }
}

/// 与 Python `chatsift.kb.scan_open_todos` 同口径的只读待办扫描。
enum TodoScanner {
    static let windowDays = TodoConfig.defaultWindowDays

    /// 从待办目录扫描窗口内 `## 待办` 的未勾选条目。
    /// 缺目录 / 列举失败返回 nil；空目录或全部跳过返回 `openCount == 0`。
    static func scan(
        todoRoot: URL,
        wikiRoot: URL?,
        today: String = SiftDate.today,
        config: TodoConfig? = nil
    ) -> TodoOverview? {
        let cfg = config ?? TodoConfig.load(todoRoot: todoRoot)
        guard let anchor = parseDay(today) else { return nil }
        let fm = FileManager.default
        let window = max(1, min(cfg.windowDays, 366))
        var pageURL: URL?
        if let wikiRoot {
            let candidate = wikiRoot.appendingPathComponent("TODO.md")
            if fm.fileExists(atPath: candidate.path) { pageURL = candidate }
        }
        if let ledger = TodoLedgerStore.load(todoRoot: todoRoot) {
            return scanLedger(
                ledger,
                todoRoot: todoRoot,
                config: cfg,
                today: today,
                anchor: anchor,
                window: window,
                pageURL: pageURL
            )
        }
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
        guard let start = calendar.date(byAdding: .day, value: -(window - 1), to: anchor) else {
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

        var scanned: [TodoOverviewItem] = []
        for entry in dated {
            guard let data = try? Data(contentsOf: entry.url),
                  let text = String(data: data, encoding: .utf8) else { continue }
            scanned.append(contentsOf: parse(
                text: text,
                day: String(entry.url.lastPathComponent.dropLast(3)),
                fileURL: entry.url
            ))
        }

        let filtered = apply(config: cfg, to: scanned)
        return TodoOverview(
            todoRoot: todoRoot,
            openCount: filtered.count,
            windowDays: window,
            items: filtered,
            pageURL: pageURL,
            config: cfg,
            unfilteredCount: scanned.count,
            today: today
        )
    }

    /// 账本存在时以 `.chatsift-todo-ledger.json` 为 SSOT，按 TTL 派生展示状态。
    private static func scanLedger(
        _ ledger: TodoLedger,
        todoRoot: URL,
        config cfg: TodoConfig,
        today: String,
        anchor: Date,
        window: Int,
        pageURL: URL?
    ) -> TodoOverview {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        let start = calendar.date(byAdding: .day, value: -(window - 1), to: anchor)
        var openItems: [TodoOverviewItem] = []
        var confirmItems: [TodoOverviewItem] = []
        var handledItems: [TodoOverviewItem] = []
        for entry in ledger.items {
            let effective = TodoLedgerStore.effectiveStatus(for: entry, config: cfg, today: today)
            let day = entry.lastSeenDay.isEmpty
                ? String(entry.createdAt.prefix(10))
                : entry.lastSeenDay
            let source = entry.sources.last
            let fileURL: URL
            if let rawFile = source?.file, !rawFile.isEmpty {
                fileURL = rawFile.hasPrefix("/") ? URL(fileURLWithPath: rawFile)
                    : todoRoot.appendingPathComponent(rawFile)
            } else {
                fileURL = todoRoot.appendingPathComponent("\(day).md")
            }
            let duplicateDays = entry.seenDays.filter { $0 != day }
            let mapped = TodoOverviewItem(
                day: day,
                text: entry.title,
                priority: entry.priority,
                source: source?.agent ?? "",
                url: fileURL,
                project: entry.project,
                pinned: entry.pinned,
                duplicateDays: duplicateDays,
                detail: entry.detail,
                status: effective.status,
                ledgerID: entry.id,
                version: entry.version,
                mentions: max(1, max(entry.seenDays.count, entry.sources.count)),
                daysUntilExpiry: TodoLedgerStore.daysUntilExpiry(for: entry, today: today),
                dueAt: entry.ttl.dueAt ?? "",
                expiresAt: entry.ttl.expiresAt ?? "",
                resolutionEvidence: effective.status == "expired" ? effective.reason : entry.resolution.evidence,
                resolutionBy: entry.resolution.by,
                resolutionConfidence: entry.resolution.confidence
            )
            if effective.status == "expired" {
                handledItems.append(mapped)
                continue
            }
            guard TodoLedgerStore.activeStatuses.contains(effective.status) else {
                handledItems.append(mapped)
                continue
            }
            if let start, let dayDate = parseDay(day), dayDate < start || dayDate > anchor {
                continue
            }
            if effective.status == "needs_confirm" {
                confirmItems.append(mapped)
            } else {
                openItems.append(mapped)
            }
        }
        openItems.sort { left, right in
            if left.pinned != right.pinned { return left.pinned }
            if left.day != right.day { return left.day > right.day }
            return left.text < right.text
        }
        confirmItems.sort { left, right in
            if left.day != right.day { return left.day > right.day }
            return left.text < right.text
        }
        handledItems.sort { left, right in
            if left.day != right.day { return left.day > right.day }
            return left.text < right.text
        }
        let rawActive = openItems.count + confirmItems.count
        let filteredOpen = applyLedger(config: cfg, to: openItems)
        return TodoOverview(
            todoRoot: todoRoot,
            openCount: filteredOpen.count + confirmItems.count,
            windowDays: window,
            items: filteredOpen,
            pageURL: pageURL,
            config: cfg,
            unfilteredCount: rawActive,
            ledgerUsed: true,
            needsConfirmItems: confirmItems,
            handledItems: handledItems,
            budget: ledger.budget,
            today: today
        )
    }

    private static func applyLedger(
        config: TodoConfig,
        to items: [TodoOverviewItem]
    ) -> [TodoOverviewItem] {
        var filtered = items
        let priority = config.priority.trimmingCharacters(in: .whitespacesAndNewlines)
        if !priority.isEmpty {
            filtered = filtered.filter { $0.priority == priority }
        }
        if config.highOnly {
            filtered = filtered.filter { $0.priority == "高" }
        }
        let pinned = config.pinned
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        if !pinned.isEmpty {
            var order: [String: Int] = [:]
            for (index, text) in pinned.enumerated() where order[text] == nil {
                order[text] = index
            }
            filtered = filtered.map { item in
                guard order[item.text] != nil, !item.pinned else { return item }
                return itemWith(item, pinned: true)
            }
            filtered.sort { left, right in
                let lp = left.pinned ? (order[left.text] ?? 0) : Int.max
                let rp = right.pinned ? (order[right.text] ?? 0) : Int.max
                if lp != rp { return lp < rp }
                if left.day != right.day { return left.day > right.day }
                return left.text < right.text
            }
        }
        return filtered
    }

    /// 对扫描结果应用优先级过滤、跨天去重与置顶排序（与 Python 一致）。
    static func apply(config: TodoConfig, to items: [TodoOverviewItem]) -> [TodoOverviewItem] {
        var filtered = items
        let priority = config.priority.trimmingCharacters(in: .whitespacesAndNewlines)
        if !priority.isEmpty {
            filtered = filtered.filter { $0.priority == priority }
        }
        if config.highOnly {
            filtered = filtered.filter { $0.priority == "高" }
        }
        if config.dedupe {
            var positions: [String: Int] = [:]
            var unique: [TodoOverviewItem] = []
            for item in filtered {
                let key = item.text.trimmingCharacters(in: .whitespacesAndNewlines)
                if let index = positions[key] {
                    let existing = unique[index]
                    var repeats = existing.duplicateDays
                    if item.day != existing.day && !repeats.contains(item.day) {
                        repeats.append(item.day)
                    }
                    unique[index] = itemWith(
                        existing,
                        priority: existing.priority.isEmpty ? item.priority : existing.priority,
                        source: existing.source.isEmpty ? item.source : existing.source,
                        project: existing.project.isEmpty ? item.project : existing.project,
                        duplicateDays: repeats
                    )
                    continue
                }
                positions[key] = unique.count
                unique.append(item)
            }
            filtered = unique
        }
        let pinned = config.pinned
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        if !pinned.isEmpty {
            var order: [String: Int] = [:]
            for (index, text) in pinned.enumerated() where order[text] == nil {
                order[text] = index
            }
            var marked = filtered.enumerated().map { index, item -> (Int, Int, TodoOverviewItem) in
                guard let pinIndex = order[item.text] else { return (1, 0, item) }
                let pinnedItem = itemWith(item, pinned: true)
                return (0, pinIndex, pinnedItem)
            }
            marked.sort { left, right in
                if left.0 != right.0 { return left.0 < right.0 }
                if left.1 != right.1 { return left.1 < right.1 }
                return left.2.day > right.2.day
            }
            filtered = marked.map(\.2)
        }
        return filtered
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
            var project: String?
            var detail: String?
            var dueAt: String?
            for part in parts.dropFirst() {
                let segment = part.trimmingCharacters(in: .whitespacesAndNewlines)
                if priority == nil, segment.hasPrefix("优先级：") || segment.hasPrefix("优先级:") {
                    priority = String(segment.dropFirst(4)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
                if source == nil, segment.hasPrefix("来源：") || segment.hasPrefix("来源:") {
                    source = String(segment.dropFirst(3)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
                if project == nil, segment.hasPrefix("项目：") || segment.hasPrefix("项目:") {
                    project = String(segment.dropFirst(3)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
                if detail == nil, segment.hasPrefix("说明：") || segment.hasPrefix("说明:") {
                    detail = String(segment.dropFirst(3)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
                if dueAt == nil, segment.hasPrefix("截止：") || segment.hasPrefix("截止:") {
                    dueAt = String(segment.dropFirst(3)).trimmingCharacters(in: .whitespacesAndNewlines)
                }
            }
            items.append(
                TodoOverviewItem(
                    day: day,
                    text: itemText,
                    priority: priority ?? "",
                    source: source ?? "",
                    url: fileURL,
                    project: project ?? "",
                    detail: detail ?? "",
                    dueAt: dueAt ?? ""
                )
            )
        }
        return items
    }

    /// 二级标题文本：`##` 后必须有空白，且不能是三级标题。
    static func todoHeading(_ line: String) -> String? {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        guard trimmed.hasPrefix("##"), !trimmed.hasPrefix("###") else { return nil }
        let rest = trimmed.dropFirst(2)
        guard let first = rest.first, first.isWhitespace else { return nil }
        return rest.trimmingCharacters(in: .whitespaces)
    }

    static func itemWith(
        _ item: TodoOverviewItem,
        priority: String? = nil,
        source: String? = nil,
        project: String? = nil,
        pinned: Bool? = nil,
        duplicateDays: [String]? = nil,
        status: String? = nil
    ) -> TodoOverviewItem {
        TodoOverviewItem(
            day: item.day,
            text: item.text,
            priority: priority ?? item.priority,
            source: source ?? item.source,
            url: item.url,
            project: project ?? item.project,
            pinned: pinned ?? item.pinned,
            duplicateDays: duplicateDays ?? item.duplicateDays,
            detail: item.detail,
            status: status ?? item.status,
            ledgerID: item.ledgerID,
            version: item.version,
            mentions: item.mentions,
            daysUntilExpiry: item.daysUntilExpiry,
            dueAt: item.dueAt,
            expiresAt: item.expiresAt,
            resolutionEvidence: item.resolutionEvidence,
            resolutionBy: item.resolutionBy,
            resolutionConfidence: item.resolutionConfidence
        )
    }

    /// 严格解析 `YYYY-MM-DD` 为上海时区自然日，非法日期返回 nil。
    static func parseDay(_ day: String) -> Date? {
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

/// 客户端直接勾选完成：写前备份原待办文件，原子替换目标行 `- [ ]` → `- [x]`。
enum TodoCompletionError: Error, LocalizedError, Equatable {
    case invalidDay(String)
    case fileMissing(String)
    case notUTF8(String)
    case notFound(day: String, text: String)
    case backupFailed(String)
    case writeFailed(String)

    var errorDescription: String? {
        switch self {
        case .invalidDay(let day):
            String(localized: "日期格式应为 YYYY-MM-DD：\(day)", bundle: AppLanguage.currentBundle)
        case .fileMissing(let path):
            String(localized: "待办文件不存在：\(path)", bundle: AppLanguage.currentBundle)
        case .notUTF8(let path):
            String(localized: "待办文件不是合法 UTF-8：\(path)", bundle: AppLanguage.currentBundle)
        case .notFound(let day, let text):
            String(localized: "未找到未完成待办：\(day)｜\(text)", bundle: AppLanguage.currentBundle)
        case .backupFailed(let reason):
            String(localized: "备份原待办失败：\(reason)", bundle: AppLanguage.currentBundle)
        case .writeFailed(let reason):
            String(localized: "写入待办失败：\(reason)", bundle: AppLanguage.currentBundle)
        }
    }
}

enum TodoCompleter {
    /// 把指定日期待办里的第一条匹配未完成行改为 `- [x]`。
    /// 备份写到 `<数据根>/.backups/todo/<时间戳>/raw/todo/<文件>`（legacy 为 `DailySiftTODO/<文件>`）。
    @discardableResult
    static func complete(
        todoRoot: URL,
        day: String,
        text: String,
        now: Date = Date()
    ) throws -> URL {
        try setCheckbox(todoRoot: todoRoot, day: day, text: text, checked: true, now: now)
    }

    /// 把指定日期待办里的第一条匹配已完成行恢复为 `- [ ]`（写前备份）。
    @discardableResult
    static func reopen(
        todoRoot: URL,
        day: String,
        text: String,
        now: Date = Date()
    ) throws -> URL {
        try setCheckbox(todoRoot: todoRoot, day: day, text: text, checked: false, now: now)
    }

    private static func setCheckbox(
        todoRoot: URL,
        day: String,
        text: String,
        checked: Bool,
        now: Date
    ) throws -> URL {
        let trimmedText = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard TodoScanner.parseDay(day) != nil, day.count == 10 else {
            throw TodoCompletionError.invalidDay(day)
        }
        let fileURL = todoRoot.appendingPathComponent("\(day).md")
        let fm = FileManager.default
        guard let values = try? fileURL.resourceValues(forKeys: [.isSymbolicLinkKey, .isRegularFileKey]),
              values.isSymbolicLink != true, values.isRegularFile == true else {
            throw TodoCompletionError.fileMissing(fileURL.path)
        }
        let originalData: Data
        do {
            originalData = try Data(contentsOf: fileURL)
        } catch {
            throw TodoCompletionError.fileMissing(fileURL.path)
        }
        guard let original = String(data: originalData, encoding: .utf8) else {
            throw TodoCompletionError.notUTF8(fileURL.path)
        }

        var lines = original.components(separatedBy: "\n")
        var inside = false
        var fence: String?
        var changedIndex: Int?
        for index in lines.indices {
            let rawLine = lines[index]
            let hasCR = rawLine.hasSuffix("\r")
            let line = hasCR ? String(rawLine.dropLast()) : rawLine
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
            if let heading = TodoScanner.todoHeading(line) {
                inside = heading == "待办"
                continue
            }
            let sourceMarker = checked ? "- [ ]" : "- [x]"
            let targetMarker = checked ? "- [x]" : "- [ ]"
            guard inside, line.hasPrefix(sourceMarker) else { continue }
            let after = line.dropFirst(5)
            guard let first = after.first, first.isWhitespace else { continue }
            let body = after.drop(while: { $0.isWhitespace })
            let itemText = body.components(separatedBy: "｜")[0]
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard itemText == trimmedText else { continue }
            lines[index] = targetMarker + line.dropFirst(5) + (hasCR ? "\r" : "")
            changedIndex = index
            break
        }
        guard let changedIndex else {
            throw TodoCompletionError.notFound(day: day, text: text)
        }

        // 写前备份
        let stampFormatter = DateFormatter()
        stampFormatter.locale = Locale(identifier: "en_US_POSIX")
        stampFormatter.dateFormat = "yyyyMMdd-HHmmss"
        let stamp = stampFormatter.string(from: now)
        let root = TodoConfig.configRoot(for: todoRoot)
        let backupBase = root
            .appendingPathComponent(".backups", isDirectory: true)
            .appendingPathComponent("todo", isDirectory: true)
        var folder = backupBase.appendingPathComponent(stamp, isDirectory: true)
        var suffix = 2
        while fm.fileExists(atPath: folder.path) {
            folder = backupBase.appendingPathComponent("\(stamp)-\(suffix)", isDirectory: true)
            suffix += 1
        }
        let relativeDir: URL
        if todoRoot.deletingLastPathComponent().lastPathComponent == "raw" {
            relativeDir = folder
                .appendingPathComponent("raw", isDirectory: true)
                .appendingPathComponent("todo", isDirectory: true)
        } else {
            relativeDir = folder.appendingPathComponent(todoRoot.lastPathComponent, isDirectory: true)
        }
        let backupURL = relativeDir.appendingPathComponent(fileURL.lastPathComponent)
        do {
            try fm.createDirectory(at: relativeDir, withIntermediateDirectories: true)
            try originalData.write(to: backupURL, options: .atomic)
        } catch {
            throw TodoCompletionError.backupFailed(error.localizedDescription)
        }
        let updated = lines.joined(separator: "\n")
        do {
            try updated.write(to: fileURL, atomically: true, encoding: .utf8)
        } catch {
            throw TodoCompletionError.writeFailed(error.localizedDescription)
        }
        _ = changedIndex
        return fileURL
    }

    @discardableResult
    static func complete(item: TodoOverviewItem, todoRoot: URL, now: Date = Date()) throws -> URL {
        try complete(todoRoot: todoRoot, day: item.day, text: item.text, now: now)
    }

    @discardableResult
    static func reopen(item: TodoOverviewItem, todoRoot: URL, now: Date = Date()) throws -> URL {
        try reopen(todoRoot: todoRoot, day: item.day, text: item.text, now: now)
    }
}
