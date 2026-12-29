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
        case .dashboard: String(localized: "总览", bundle: AppLanguage.currentBundle)
        case .summarize: String(localized: "总结", bundle: AppLanguage.currentBundle)
        case .schedule: String(localized: "定时任务", bundle: AppLanguage.currentBundle)
        case .activity: String(localized: "活动", bundle: AppLanguage.currentBundle)
        case .graph: String(localized: "图谱", bundle: AppLanguage.currentBundle)
        case .search: String(localized: "搜索", bundle: AppLanguage.currentBundle)
        case .doctor: String(localized: "体检", bundle: AppLanguage.currentBundle)
        case .cli: "CLI"
        case .integrations: String(localized: "集成", bundle: AppLanguage.currentBundle)
        case .settings: String(localized: "设置", bundle: AppLanguage.currentBundle)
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
