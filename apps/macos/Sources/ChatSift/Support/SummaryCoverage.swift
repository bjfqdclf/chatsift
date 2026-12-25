import Foundation

/// 某个日期下各内置来源的已有笔记（只读扫描结果）。
struct SummaryDayCoverage: Equatable {
    let day: String
    let notes: [AgentSource: NoteInfo]

    init(day: String, notes: [AgentSource: NoteInfo] = [:]) {
        self.day = day
        self.notes = notes
    }

    func note(for source: AgentSource) -> NoteInfo? { notes[source] }

    func hasNote(_ source: AgentSource) -> Bool { notes[source] != nil }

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

/// 覆盖展示、缺失选择、月历标记的纯规则与文案，视图与测试共用。
enum SummaryCoverageRules {
    static let statusHasNote = "已有笔记"
    static let statusNoNote = "暂无笔记"
    static let statusChecking = "检查中…"
    static let statusUnavailable = "无法检查"
    static let runningNotice = "运行中，完成后自动刷新"
    static let openButtonTitle = "打开"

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

    static func missingSources(in load: SummaryCoverageLoad) -> [AgentSource] {
        load.coverage?.missingSources() ?? []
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
        missingCount > 0 ? "只选缺失来源（\(missingCount)）" : "只选缺失来源"
    }

    static func missingButtonTitle(load: SummaryCoverageLoad) -> String {
        missingButtonTitle(missingCount: missingSources(in: load).count)
    }

    /// 禁用原因；可用时返回 nil。
    static func missingButtonDisabledReason(load: SummaryCoverageLoad, selectedDayRunning: Bool) -> String? {
        switch load {
        case .loading:
            return "正在检查所选日期的已有笔记"
        case .unavailable:
            return "未连接知识库或无法读取该日期笔记，无法检查覆盖"
        case let .loaded(coverage):
            if selectedDayRunning { return "所选日期正在运行总结，完成后自动刷新" }
            if coverage.missingSources().isEmpty { return "所选日期没有缺失的内置来源" }
            return nil
        }
    }

    static func missingButtonHelp(load: SummaryCoverageLoad, selectedDayRunning: Bool) -> String {
        let missing = missingSources(in: load)
        let count = missing.count
        var text: String
        switch load {
        case .loading:
            text = "正在检查所选日期的已有笔记，检查完成前不能按缺失来源改选；不会自动运行"
        case .unavailable:
            text = "未连接知识库或无法读取该日期笔记，无法按缺失来源改选；不会自动运行"
        case .loaded:
            if count > 0 {
                let names = missing.map(\.title).joined(separator: "、")
                text = "按所选日期已有笔记，只勾选缺失的 \(count) 个来源并替换当前勾选；不会自动运行。将选择：\(names)"
            } else {
                text = "所选日期没有缺失的内置来源；不会自动运行"
            }
        }
        if selectedDayRunning, load.isLoaded, count > 0 {
            text += "。所选日期正在运行总结，完成后自动刷新"
        }
        return text
    }

    static func openAccessibilityLabel(source: AgentSource, day: String) -> String {
        "\(openButtonTitle) \(source.title) 的 \(day) 笔记"
    }

    static func calendarAccessibilityLabel(day: String, hasCoverage: Bool) -> String {
        hasCoverage ? "\(day)，已有笔记" : day
    }

    /// 日期区状态说明（加载中 / 不可用 / 已加载），保留原有覆盖 / 备份 / 手改提示。
    static func dayStatus(
        load: SummaryCoverageLoad,
        day: String,
        today: String,
        selection: Set<AgentSource>,
        selectedDayRunning: Bool
    ) -> String {
        let runningSuffix = selectedDayRunning ? " \(runningNotice)。" : ""
        switch load {
        case .loading:
            return "正在检查所选日期的已有笔记，检查完成前不会改动来源勾选。" + runningSuffix
        case .unavailable:
            return "未连接知识库或无法读取该日期笔记，无法检查已有覆盖；重新总结会覆盖同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。" + runningSuffix
        case let .loaded(coverage):
            let total = AgentSource.allCases.count
            let covered = coverage.coveredCount
            let missing = coverage.missingSources()
            let missingText = missing.isEmpty
                ? "无缺失来源。"
                : "缺失来源：\(missing.map(\.title).joined(separator: "、"))。"
            var text: String
            if day == today {
                text = "今天已生成 \(covered)/\(total) 个来源的笔记。" + missingText
                if covered == 0 {
                    text += "（生成期间手改同名笔记会暂停写入；覆盖前自动备份）。"
                } else if coverage.notes.keys.contains(where: { selection.contains($0) }) {
                    text += "重新总结会覆盖所选来源的同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。"
                }
            } else {
                text = "所选日期已有 \(covered)/\(total) 个内置来源笔记。" + missingText
                text += "重新总结会覆盖所选来源的同名笔记（覆盖前自动备份；生成期间手改会暂停写入）。"
            }
            return text + runningSuffix
        }
    }
}
