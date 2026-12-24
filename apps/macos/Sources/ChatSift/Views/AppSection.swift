import SwiftUI

enum AppSection: String, CaseIterable, Identifiable {
    case dashboard
    case summarize
    case schedule
    case activity
    case graph
    case search
    case doctor
    case cli
    case integrations
    case settings

    var id: String { rawValue }

    var title: String {
        switch self {
        case .dashboard: "总览"
        case .summarize: "总结"
        case .schedule: "定时任务"
        case .activity: "活动"
        case .graph: "图谱"
        case .search: "搜索"
        case .doctor: "体检"
        case .cli: "CLI"
        case .integrations: "集成"
        case .settings: "设置"
        }
    }

    var shortcutHint: String {
        switch self {
        case .dashboard: "⌘1"
        case .summarize: "⌘2"
        case .schedule: "⌘8"
        case .activity: "⌘3"
        case .graph: "⌘4"
        case .search: "⌘9"
        case .doctor: "⌘5"
        case .cli: "⌘6"
        case .integrations: "⌘7"
        case .settings: "⌘,"
        }
    }

    var symbol: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .summarize: "wand.and.stars"
        case .schedule: "clock.arrow.2.circlepath"
        case .activity: "bolt.horizontal"
        case .graph: "point.3.connected.trianglepath.dotted"
        case .search: "magnifyingglass"
        case .doctor: "stethoscope"
        case .cli: "terminal"
        case .integrations: "puzzlepiece.extension"
        case .settings: "gearshape"
        }
    }

    static let workspace: [AppSection] = [.dashboard, .summarize, .schedule, .activity, .graph, .search]
    static let maintenance: [AppSection] = [.doctor, .cli, .integrations, .settings]
}
