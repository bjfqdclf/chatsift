import Foundation

/// 某个日期下各内置来源的已有笔记（只读扫描结果）。
struct SummaryDayCoverage: Equatable {
    let day: String
    let notes: [AgentSource: NoteInfo]
    /// 非内置来源（文件名不是内置来源）但非空的 `.md`，按自定义来源展示与打开。
    let customNotes: [String: NoteInfo]

    init(
        day: String,
        notes: [AgentSource: NoteInfo] = [:],
        customNotes: [String: NoteInfo] = [:]
    ) {
        self.day = day
        self.notes = notes
        self.customNotes = customNotes
    }

    func note(for source: AgentSource) -> NoteInfo? { notes[source] }

    func hasNote(_ source: AgentSource) -> Bool { notes[source] != nil }

    /// 自定义来源按名称排序，便于稳定展示与测试。
    var sortedCustomNotes: [SummaryCustomNote] {
        customNotes
            .map { SummaryCustomNote(name: $0.key, note: $0.value) }
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    /// 已有非空笔记的内置来源数量。
    var coveredCount: Int {
        AgentSource.allCases.reduce(0) { $0 + (hasNote($1) ? 1 : 0) }
    }

    /// 缺失的内置来源，顺序固定为 `AgentSource.allCases`。
    func missingSources() -> [AgentSource] {
        AgentSource.allCases.filter { !hasNote($0) }
    }

    /// 至少有一个内置来源笔记时返回该日期 key。
    func coveredDays() -> Set<String> {
        coveredCount > 0 ? [day] : []
    }
}

/// 一条自定义来源笔记（用于芯片展示与打开）。
struct SummaryCustomNote: Identifiable, Equatable {
    let name: String
    let note: NoteInfo
    var id: String { name }
}

/// 从 `sift summarize` 输出行提取的本地会话排除提示。
struct SummaryExclusionNotice: Equatable {
    /// 该来源被排除的会话数（命令行 / 阶段行 / 全部跳过文案提供时）。
    var count: Int?
    /// 是否提示整来源全部会话命中本地排除规则（CLI 退出码 3）。
    var excludedAll: Bool
    /// 输出行里可解析出的来源；命令行无来源时由调用方按当前命令来源归属。
    var source: AgentSource?

    init(count: Int? = nil, excludedAll: Bool = false, source: AgentSource? = nil) {
        self.count = count
        self.excludedAll = excludedAll
        self.source = source
    }

    /// 解析单行输出；不匹配返回 nil。忽略 ANSI 样式、兼容 `NO_COLOR` / 非终端输出。
    static func parse(line rawLine: String) -> SummaryExclusionNotice? {
        let line = stripANSI(rawLine)
            .replacingOccurrences(of: "\r", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !line.isEmpty else { return nil }

        let excludedAll = line.contains("全部命中本地排除规则")
        var count = explicitCount(in: line)
        if excludedAll,
           let value = firstCapture(
               line,
               pattern: "全部命中本地排除规则\\s*[（(]\\s*(\\d+)\\s*个",
               caseInsensitive: false
           ),
           let parsed = Int(value) {
            count = parsed
        }
        guard count != nil || excludedAll else { return nil }
        return SummaryExclusionNotice(
            count: count,
            excludedAll: excludedAll,
            source: source(in: line)
        )
    }

    /// 汇总一段命令输出（按行解析：取最后一个计数，任一行提示全部跳过即标记）。
    static func parse(lines: [String], defaultSource: AgentSource? = nil) -> SummaryExclusionNotice? {
        var result: SummaryExclusionNotice?
        for line in lines {
            guard let notice = parse(line: line) else { continue }
            var merged = result ?? SummaryExclusionNotice()
            if let value = notice.count { merged.count = value }
            if notice.excludedAll { merged.excludedAll = true }
            if let value = notice.source { merged.source = value }
            result = merged
        }
        guard var final = result else { return nil }
        if final.source == nil { final.source = defaultSource }
        return final
    }

    /// 总结页来源网格下方的只读提示文案；无命中返回 nil（不占位）。
    static func caption(counts: [AgentSource: Int], excludedAll: Set<AgentSource>) -> String? {
        var pieces: [String] = []
        for source in AgentSource.allCases {
            let count = counts[source] ?? 0
            let all = excludedAll.contains(source)
            if all {
                if count > 0 {
                    pieces.append(String(localized: "\(source.rawValue) \(count) 个会话（来源已按排除规则跳过）", bundle: AppLanguage.currentBundle))
                } else {
                    pieces.append(String(localized: "\(source.rawValue) 来源已按排除规则跳过", bundle: AppLanguage.currentBundle))
                }
            } else if count > 0 {
                pieces.append(String(localized: "\(source.rawValue) \(count) 个会话", bundle: AppLanguage.currentBundle))
            }
        }
        guard !pieces.isEmpty else { return nil }
        return String(localized: "本次运行已按排除规则跳过：\(pieces.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
    }

    /// 给 VoiceOver 的完整可访问性文案；无命中返回 nil。
    static func accessibilityLabel(
        counts: [AgentSource: Int],
        excludedAll: Set<AgentSource>
    ) -> String? {
        guard let caption = caption(counts: counts, excludedAll: excludedAll) else { return nil }
        return String(localized: "\(caption)。被排除的会话不会发送给模型或写入每日笔记", bundle: AppLanguage.currentBundle)
    }

    // MARK: - 私有解析

    private static func explicitCount(in line: String) -> Int? {
        guard let value = firstCapture(
            line,
            pattern: "排除(?:[：:]|\\s+)\\s*(\\d+)\\s*个会话",
            caseInsensitive: false
        ) else { return nil }
        return Int(value)
    }

    private static func source(in line: String) -> AgentSource? {
        let patterns = [
            "^\\s*([A-Za-z]+)\\s+·",
            "的\\s+([A-Za-z]+)\\s+会话全部命中",
            "^\\s*([A-Za-z]+)\\s*[：:]",
        ]
        for pattern in patterns {
            if let token = firstCapture(line, pattern: pattern, caseInsensitive: true)?.lowercased(),
               let source = AgentSource(rawValue: token) {
                return source
            }
        }
        let tokens = line.lowercased().split { !$0.isLetter }.map(String.init)
        for token in tokens {
            if let source = AgentSource(rawValue: token) { return source }
        }
        return nil
    }

    private static func stripANSI(_ text: String) -> String {
        guard text.unicodeScalars.contains("\u{001B}") else { return text }
        guard let regex = try? NSRegularExpression(pattern: "\u{001B}\\[[0-9;?]*[A-Za-z]") else {
            return text
        }
        let nsRange = NSRange(text.startIndex..<text.endIndex, in: text)
        return regex.stringByReplacingMatches(in: text, options: [], range: nsRange, withTemplate: "")
    }

    private static func firstCapture(
        _ text: String,
        pattern: String,
        caseInsensitive: Bool
    ) -> String? {
        replacing(in: text, pattern: pattern, caseInsensitive: caseInsensitive, group: 1)
    }

    private static func replacing(
        in text: String,
        pattern: String,
        caseInsensitive: Bool,
        group: Int
    ) -> String? {
        guard let regex = try? NSRegularExpression(
            pattern: pattern,
            options: caseInsensitive ? [.caseInsensitive] : []
        ) else { return nil }
        let nsRange = NSRange(text.startIndex..<text.endIndex, in: text)
        guard let match = regex.firstMatch(in: text, options: [], range: nsRange),
              let range = Range(match.range(at: group), in: text) else { return nil }
        return String(text[range])
    }
}

/// 单个日期的只读覆盖加载状态：加载中 / 不可用 / 已加载。
enum SummaryCoverageLoad: Equatable {
    case loading
    case unavailable
    case loaded(SummaryDayCoverage)

    var coverage: SummaryDayCoverage? {
        if case let .loaded(coverage) = self { return coverage }
        return nil
    }

    var isLoaded: Bool {
        if case .loaded = self { return true }
        return false
    }

    func note(for source: AgentSource) -> NoteInfo? {
        coverage?.note(for: source)
    }
}

/// 月历标记：区分「有缺失（部分）」与「全部内置来源齐全」。
enum SummaryCalendarMarker: Equatable {
    case none
    case partial
    case complete
}

/// 覆盖展示、缺失选择、月历标记的纯规则与文案，视图与测试共用。
enum SummaryCoverageRules {
    static let statusHasNote = String(localized: "已有笔记", bundle: AppLanguage.currentBundle)
    static let statusNoNote = String(localized: "暂无笔记", bundle: AppLanguage.currentBundle)
    static let statusChecking = String(localized: "检查中…", bundle: AppLanguage.currentBundle)
    static let statusUnavailable = String(localized: "无法检查", bundle: AppLanguage.currentBundle)
    static let runningNotice = String(localized: "运行中，完成后自动刷新", bundle: AppLanguage.currentBundle)
    static let openButtonTitle = String(localized: "打开", bundle: AppLanguage.currentBundle)
    static let refreshButtonTitle = String(localized: "刷新覆盖", bundle: AppLanguage.currentBundle)
    static let refreshButtonHelp = String(localized: "重新只读检查所选日期的已有笔记（停留页面时每 60 秒自动刷新）；不会自动运行", bundle: AppLanguage.currentBundle)
    static let autoRefreshIntervalSeconds = 60
    static let autoRefreshCaption = String(localized: "每 60 秒自动刷新", bundle: AppLanguage.currentBundle)
    static let missingRunButtonTitle = String(localized: "只选缺失并运行…", bundle: AppLanguage.currentBundle)
    static let defaultOnlyToggleTitle = String(localized: "仅默认来源", bundle: AppLanguage.currentBundle)

    // MARK: - 日期校验与月份

    /// 严格校验 `YYYY-MM-DD` 且为合法公历日期；拒绝空串、路径分隔符、越界日期。
    static func isValidDay(_ day: String) -> Bool {
        let chars = Array(day)
        guard chars.count == 10, chars[4] == "-", chars[7] == "-" else { return false }
        let digitIndices = [0, 1, 2, 3, 5, 6, 8, 9]
        guard digitIndices.allSatisfy({ chars[$0].isNumber && chars[$0].isASCII }) else { return false }
        guard let year = Int(String(chars[0...3])),
              let month = Int(String(chars[5...6])),
              let dayOfMonth = Int(String(chars[8...9])),
              year >= 1,
              (1...12).contains(month),
              (1...31).contains(dayOfMonth) else { return false }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = dayOfMonth
        guard let date = calendar.date(from: components) else { return false }
        return calendar.component(.year, from: date) == year
            && calendar.component(.month, from: date) == month
            && calendar.component(.day, from: date) == dayOfMonth
    }

    /// 某月全部日期 key（Asia/Shanghai，`YYYY-MM-DD`）。
    static func daysInMonth(year: Int, month: Int) -> [String] {
        guard year >= 1, (1...12).contains(month) else { return [] }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = 1
        guard let first = calendar.date(from: components),
              let range = calendar.range(of: .day, in: .month, for: first) else { return [] }
        return range.compactMap { day -> String? in
            var comps = DateComponents()
            comps.year = year
            comps.month = month
            comps.day = day
            guard let date = calendar.date(from: comps) else { return nil }
            return SiftDate.day(for: date)
        }
    }

    // MARK: - 覆盖与缺失

    static func missingSources(in coverage: SummaryDayCoverage) -> [AgentSource] {
        coverage.missingSources()
    }

    /// 按候选来源范围（全部内置来源或默认来源）计算缺失，顺序与候选一致。
    static func missingSources(in coverage: SummaryDayCoverage, candidates: [AgentSource]) -> [AgentSource] {
        candidates.filter { !coverage.hasNote($0) }
    }

    static func missingSources(in load: SummaryCoverageLoad) -> [AgentSource] {
        load.coverage?.missingSources() ?? []
    }

    static func missingSources(in load: SummaryCoverageLoad, candidates: [AgentSource]) -> [AgentSource] {
        guard let coverage = load.coverage else { return [] }
        return missingSources(in: coverage, candidates: candidates)
    }

    /// 月历只标「可用且至少有一个内置来源笔记」的日期。
    static func calendarCoveredDays(from loads: [String: SummaryCoverageLoad]) -> Set<String> {
        var days = Set<String>()
        for (day, load) in loads {
            guard let coverage = load.coverage, coverage.coveredCount > 0 else { continue }
            days.insert(day)
        }
        return days
    }

    static func coveredDays(from loads: [String: SummaryCoverageLoad]) -> Set<String> {
        calendarCoveredDays(from: loads)
    }

    /// 月历标记：0 个内置来源笔记不标，少于内置来源数标 partial，全部齐全标 complete。
    static func calendarMarker(for load: SummaryCoverageLoad) -> SummaryCalendarMarker {
        guard let coverage = load.coverage else { return .none }
        if coverage.coveredCount <= 0 { return .none }
        return coverage.missingSources().isEmpty ? .complete : .partial
    }

    // MARK: - 文案

    static func statusText(for load: SummaryCoverageLoad, source: AgentSource) -> String {
        switch load {
        case .loading:
            return statusChecking
        case .unavailable:
            return statusUnavailable
        case let .loaded(coverage):
            return coverage.hasNote(source) ? statusHasNote : statusNoNote
        }
    }

    static func missingButtonTitle(missingCount: Int) -> String {
        missingCount > 0 ? String(localized: "只选缺失来源（\(missingCount)）", bundle: AppLanguage.currentBundle) : String(localized: "只选缺失来源", bundle: AppLanguage.currentBundle)
    }

    static func missingButtonTitle(load: SummaryCoverageLoad) -> String {
        missingButtonTitle(missingCount: missingSources(in: load).count)
    }

    static func missingButtonTitle(load: SummaryCoverageLoad, candidates: [AgentSource]) -> String {
        missingButtonTitle(missingCount: missingSources(in: load, candidates: candidates).count)
    }

    /// 禁用原因；可用时返回 nil。
    static func missingButtonDisabledReason(
        load: SummaryCoverageLoad,
        selectedDayRunning: Bool,
        candidates: [AgentSource] = AgentSource.allCases,
        onlyDefaults: Bool = false
    ) -> String? {
        switch load {
        case .loading:
            return String(localized: "正在检查所选日期的已有笔记", bundle: AppLanguage.currentBundle)
        case .unavailable:
            return String(localized: "未连接知识库或无法读取该日期笔记，无法检查覆盖", bundle: AppLanguage.currentBundle)
        case let .loaded(coverage):
            if selectedDayRunning { return String(localized: "所选日期正在运行总结，完成后自动刷新", bundle: AppLanguage.currentBundle) }
            if missingSources(in: coverage, candidates: candidates).isEmpty {
                return onlyDefaults
                    ? String(localized: "所选日期的默认来源没有缺失", bundle: AppLanguage.currentBundle)
                    : String(localized: "所选日期没有缺失的内置来源", bundle: AppLanguage.currentBundle)
            }
            return nil
        }
    }

    static func missingButtonHelp(
        load: SummaryCoverageLoad,
        selectedDayRunning: Bool,
        candidates: [AgentSource] = AgentSource.allCases,
        onlyDefaults: Bool = false
    ) -> String {
        let missing = missingSources(in: load, candidates: candidates)
        let count = missing.count
        var text: String
        switch load {
        case .loading:
            text = String(localized: "正在检查所选日期的已有笔记，检查完成前不能按缺失来源改选；不会自动运行", bundle: AppLanguage.currentBundle)
        case .unavailable:
            text = String(localized: "未连接知识库或无法读取该日期笔记，无法按缺失来源改选；不会自动运行", bundle: AppLanguage.currentBundle)
        case .loaded:
            if count > 0 {
                let names = missing.map(\.title).joined(separator: "、")
                text = onlyDefaults
                    ? String(localized: "仅默认来源中，按所选日期已有笔记，只勾选缺失的 \(count) 个来源并替换当前勾选；不会自动运行。将选择：\(names)", bundle: AppLanguage.currentBundle)
                    : String(localized: "按所选日期已有笔记，只勾选缺失的 \(count) 个来源并替换当前勾选；不会自动运行。将选择：\(names)", bundle: AppLanguage.currentBundle)
            } else {
                text = onlyDefaults
                    ? String(localized: "所选日期的默认来源没有缺失；不会自动运行", bundle: AppLanguage.currentBundle)
                    : String(localized: "所选日期没有缺失的内置来源；不会自动运行", bundle: AppLanguage.currentBundle)
            }
        }
        if selectedDayRunning, load.isLoaded, count > 0 {
            text += String(localized: "。所选日期正在运行总结，完成后自动刷新", bundle: AppLanguage.currentBundle)
        }
        return text
    }

    /// 一键「只选缺失并运行」的禁用原因；确认后只运行「总结来源」，不运行后续步骤。
    static func missingRunButtonDisabledReason(
        load: SummaryCoverageLoad,
        selectedDayRunning: Bool,
        anyRunning: Bool,
        hasBinary: Bool,
        candidates: [AgentSource] = AgentSource.allCases,
        onlyDefaults: Bool = false
    ) -> String? {
        if let base = missingButtonDisabledReason(
            load: load,
            selectedDayRunning: selectedDayRunning,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        ) {
            return base
        }
        if anyRunning { return String(localized: "还有一条命令在跑，完成后再试", bundle: AppLanguage.currentBundle) }
        if !hasBinary { return String(localized: "未安装 sift，无法运行", bundle: AppLanguage.currentBundle) }
        return nil
    }

    static func missingRunButtonHelp(
        load: SummaryCoverageLoad,
        selectedDayRunning: Bool,
        anyRunning: Bool,
        hasBinary: Bool,
        candidates: [AgentSource] = AgentSource.allCases,
        onlyDefaults: Bool = false
    ) -> String {
        let reason = missingRunButtonDisabledReason(
            load: load,
            selectedDayRunning: selectedDayRunning,
            anyRunning: anyRunning,
            hasBinary: hasBinary,
            candidates: candidates,
            onlyDefaults: onlyDefaults
        )
        if let reason { return String(localized: "\(reason)；不会自动运行", bundle: AppLanguage.currentBundle) }
        let missing = missingSources(in: load, candidates: candidates)
        let names = missing.map(\.title).joined(separator: "、")
        return String(localized: "替换当前勾选并只运行「总结来源」，运行前会二次确认；将运行：\(names)。不会运行合并汇总、编译 Wiki 或原文摄入", bundle: AppLanguage.currentBundle)
    }

    static func missingRunConfirmationMessage(missing: [AgentSource]) -> String {
        let names = missing.map(\.title).joined(separator: "、")
        return String(localized: "将把当前勾选替换为缺失的 \(missing.count) 个来源（\(names)），并仅运行「1. 总结来源」。\n不会运行合并汇总、编译 Wiki 或原文摄入。", bundle: AppLanguage.currentBundle)
    }

    static func missingScopeCaption(defaultSources: [AgentSource], onlyDefaults: Bool) -> String {
        if onlyDefaults {
            let names = defaultSources.map(\.title).joined(separator: "、")
            return String(localized: "仅默认来源：\(names)；其余内置来源不参与缺失判断。", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "候选：全部内置来源（可开启「仅默认来源」缩小范围）。", bundle: AppLanguage.currentBundle)
    }

    static func openAccessibilityLabel(source: AgentSource, day: String) -> String {
        String(localized: "\(openButtonTitle) \(source.title) 的 \(day) 笔记", bundle: AppLanguage.currentBundle)
    }

    static func customSourceAccessibilityLabel(name: String, day: String) -> String {
        String(localized: "自定义来源 \(name)，\(statusHasNote)，\(day)", bundle: AppLanguage.currentBundle)
    }

    static func customOpenAccessibilityLabel(name: String, day: String) -> String {
        String(localized: "\(openButtonTitle) \(name) 的 \(day) 笔记", bundle: AppLanguage.currentBundle)
    }

    static func calendarAccessibilityLabel(day: String, hasCoverage: Bool) -> String {
        hasCoverage ? String(localized: "\(day)，已有笔记", bundle: AppLanguage.currentBundle) : day
    }

    /// 月历日期的完整无障碍文案：包含覆盖数量与已有来源列表。
    static func calendarAccessibilityLabel(day: String, load: SummaryCoverageLoad) -> String {
        guard let coverage = load.coverage, coverage.coveredCount > 0 else {
            return calendarAccessibilityLabel(day: day, hasCoverage: false)
        }
        let covered = AgentSource.allCases.filter { coverage.hasNote($0) }.map(\.title)
        return String(localized: "\(day)，已有笔记 \(coverage.coveredCount)/\(AgentSource.allCases.count)：\(covered.joined(separator: "、"))", bundle: AppLanguage.currentBundle)
    }

    /// 月历日期悬浮提示：显示已有 / 缺失来源列表；无覆盖的日期不显示。
    static func calendarHelp(day: String, load: SummaryCoverageLoad) -> String? {
        guard let coverage = load.coverage, coverage.coveredCount > 0 else { return nil }
        let covered = AgentSource.allCases.filter { coverage.hasNote($0) }.map(\.title)
        let missing = coverage.missingSources().map(\.title)
        var lines = [
            String(localized: "\(day) · 已有笔记 \(coverage.coveredCount)/\(AgentSource.allCases.count)：\(covered.joined(separator: "、"))", bundle: AppLanguage.currentBundle),
        ]
        if missing.isEmpty {
            lines.append(String(localized: "五个内置来源齐全", bundle: AppLanguage.currentBundle))
        } else {
            lines.append(String(localized: "缺失来源：\(missing.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        let custom = coverage.sortedCustomNotes.map(\.name)
        if !custom.isEmpty {
            lines.append(String(localized: "自定义来源：\(custom.joined(separator: "、"))", bundle: AppLanguage.currentBundle))
        }
        return lines.joined(separator: "\n")
    }

    /// 芯片上显示的笔记修改时间与字数（字数读取失败时回退为字节数）。
    static func noteMetaText(for note: NoteInfo, characterCount: Int?) -> String {
        let modified = SiftDate.displayFormatter.string(from: note.modified)
        let size = characterCount.map { String(localized: "\($0) 字", bundle: AppLanguage.currentBundle) } ?? String(localized: "\(note.bytes) 字节", bundle: AppLanguage.currentBundle)
        return String(localized: "修改于 \(modified) · \(size)", bundle: AppLanguage.currentBundle)
    }

    /// 只读计算笔记非空白字符数，供芯片展示「字数」；读取失败返回 nil。
    static func noteCharacterCount(at url: URL) -> Int? {
        guard let data = try? Data(contentsOf: url),
              let text = String(data: data, encoding: .utf8) else { return nil }
        return text.unicodeScalars.reduce(0) { count, scalar in
            count + (CharacterSet.whitespacesAndNewlines.contains(scalar) ? 0 : 1)
        }
    }

    /// 日期区状态说明（加载中 / 不可用 / 已加载），保留原有覆盖 / 备份 / 手改提示。
    static func dayStatus(
        load: SummaryCoverageLoad,
        day: String,
        today: String,
        selection: Set<AgentSource>,
        selectedDayRunning: Bool
    ) -> String {
        let runningSuffix = selectedDayRunning ? String(localized: " \(runningNotice)。", bundle: AppLanguage.currentBundle) : ""
        switch load {
        case .loading:
            return String(localized: "正在检查所选日期的已有笔记，检查完成前不会改动来源勾选。", bundle: AppLanguage.currentBundle) + runningSuffix
        case .unavailable:
            return String(localized: "未连接知识库或无法读取该日期笔记，无法检查已有覆盖；重新总结会覆盖同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。", bundle: AppLanguage.currentBundle) + runningSuffix
        case let .loaded(coverage):
            let total = AgentSource.allCases.count
            let covered = coverage.coveredCount
            let missing = coverage.missingSources()
            let missingText = missing.isEmpty
                ? String(localized: "无缺失来源。", bundle: AppLanguage.currentBundle)
                : String(localized: "缺失来源：\(missing.map(\.title).joined(separator: "、"))。", bundle: AppLanguage.currentBundle)
            let customSuffix = coverage.customNotes.isEmpty
                ? ""
                : String(localized: "另有 \(coverage.customNotes.count) 个自定义来源笔记。", bundle: AppLanguage.currentBundle)
            var text: String
            if day == today {
                text = String(localized: "今天已生成 \(covered)/\(total) 个来源的笔记。", bundle: AppLanguage.currentBundle) + missingText + customSuffix
                if covered == 0 {
                    text += String(localized: "（生成期间手改同名笔记会暂停写入；覆盖前自动备份）。", bundle: AppLanguage.currentBundle)
                } else if coverage.notes.keys.contains(where: { selection.contains($0) }) {
                    text += String(localized: "重新总结会覆盖所选来源的同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。", bundle: AppLanguage.currentBundle)
                }
            } else {
                text = String(localized: "所选日期已有 \(covered)/\(total) 个内置来源笔记。", bundle: AppLanguage.currentBundle) + missingText + customSuffix
                text += String(localized: "重新总结会覆盖所选来源的同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。", bundle: AppLanguage.currentBundle)
            }
            return text + runningSuffix
        }
    }
}
