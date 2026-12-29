import Foundation

/// 今日来源的筛选方式：全部 / 默认来源 / 已总结 / 未总结。
enum TodaySourceFilter: String, CaseIterable, Identifiable {
    case all
    case defaults
    case done
    case pending

    var id: String { rawValue }

    /// 总览页今日来源的默认筛选：默认来源。
    static let `default`: TodaySourceFilter = .defaults

    var title: String {
        switch self {
        case .all: String(localized: "全部", bundle: AppLanguage.currentBundle)
        case .defaults: String(localized: "默认来源", bundle: AppLanguage.currentBundle)
        case .done: String(localized: "已总结", bundle: AppLanguage.currentBundle)
        case .pending: String(localized: "未总结", bundle: AppLanguage.currentBundle)
        }
    }

    var symbol: String {
        switch self {
        case .all: "square.stack.3d.up"
        case .defaults: "star"
        case .done: "checkmark.circle"
        case .pending: "circle.dashed"
        }
    }

    func matches(source: AgentSource, isDefault: Bool, isDone: Bool) -> Bool {
        switch self {
        case .all: true
        case .defaults: isDefault
        case .done: isDone
        case .pending: !isDone
        }
    }

    /// 按筛选条件保序过滤来源列表；纯函数，便于测试。
    static func filtered(
        _ sources: [AgentSource],
        defaults: Set<AgentSource>,
        isDone: (AgentSource) -> Bool,
        filter: TodaySourceFilter
    ) -> [AgentSource] {
        sources.filter { filter.matches(source: $0, isDefault: defaults.contains($0), isDone: isDone($0)) }
    }
}


/// 待办重要度评分：由优先级、置顶、累计出现与临期/截止信息推导，纯函数便于测试。
struct TodoScorePresentation: Equatable {
    let value: Int
    let tone: StatusTone

    static func score(for item: TodoOverviewItem) -> TodoScorePresentation {
        var value: Int
        switch item.priority {
        case "高": value = 60
        case "中": value = 40
        case "低": value = 20
        default: value = 10
        }
        if item.pinned { value += 10 }
        if item.mentions > 1 { value += min(10, (item.mentions - 1) * 3) }
        if item.isExpiringSoon { value += 15 }
        if !item.dueAt.isEmpty { value += 5 }
        let clamped = min(100, max(0, value))
        let tone: StatusTone
        switch clamped {
        case 70...: tone = .fail
        case 45..<70: tone = .warn
        case 20..<45: tone = .ok
        default: tone = .neutral
        }
        return TodoScorePresentation(value: clamped, tone: tone)
    }
}
