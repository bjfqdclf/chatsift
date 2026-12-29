import Foundation

/// 今日来源的筛选方式：全部 / 默认来源 / 已总结 / 未总结。
enum TodaySourceFilter: String, CaseIterable, Identifiable {
    case all
    case defaults
    case done
    case pending

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: "全部"
        case .defaults: "默认来源"
        case .done: "已总结"
        case .pending: "未总结"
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
