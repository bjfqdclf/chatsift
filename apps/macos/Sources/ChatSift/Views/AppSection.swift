import SwiftUI

enum AppSection: String, CaseIterable, Identifiable {
    case dashboard
    case summarize
    case activity
    case graph
    case doctor
    case settings

    var id: String { rawValue }

    var title: String {
        switch self {
        case .dashboard: "总览"
        case .summarize: "总结"
        case .activity: "活动"
        case .graph: "图谱"
        case .doctor: "体检"
        case .settings: "设置"
        }
    }

    var symbol: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .summarize: "wand.and.stars"
        case .activity: "bolt.horizontal"
        case .graph: "point.3.connected.trianglepath.dotted"
        case .doctor: "stethoscope"
        case .settings: "gearshape"
        }
    }

    static let workspace: [AppSection] = [.dashboard, .summarize, .activity, .graph]
    static let maintenance: [AppSection] = [.doctor, .settings]
}
