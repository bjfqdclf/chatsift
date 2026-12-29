import Foundation

/// 新手指引的步骤。顺序即页面顺序，最后一步是「开始使用」。
enum GuideStep: Int, CaseIterable, Identifiable {
    case welcome
    case cli
    case model
    case agents
    case vault
    case firstRun

    var id: Int { rawValue }

    var title: String {
        switch self {
        case .welcome: String(localized: "欢迎使用 ChatSift", bundle: AppLanguage.currentBundle)
        case .cli: String(localized: "装好 sift CLI", bundle: AppLanguage.currentBundle)
        case .model: String(localized: "接入大模型", bundle: AppLanguage.currentBundle)
        case .agents: String(localized: "接入 Agent", bundle: AppLanguage.currentBundle)
        case .vault: String(localized: "指定知识库", bundle: AppLanguage.currentBundle)
        case .firstRun: String(localized: "开始第一次总结", bundle: AppLanguage.currentBundle)
        }
    }

    var symbol: String {
        switch self {
        case .welcome: "sparkles"
        case .cli: "terminal"
        case .model: "cpu"
        case .agents: "puzzlepiece.extension"
        case .vault: "folder"
        case .firstRun: "play.circle"
        }
    }

    /// 这一步对应的页面；「跳过这步去处理」时跳过去。
    var section: AppSection? {
        switch self {
        case .welcome: nil
        case .cli: .cli
        case .model: .settings
        case .agents: .integrations
        case .vault: .settings
        case .firstRun: .summarize
        }
    }

    var next: GuideStep? { GuideStep(rawValue: rawValue + 1) }

    var previous: GuideStep? { rawValue > 0 ? GuideStep(rawValue: rawValue - 1) : nil }

    var isLast: Bool { next == nil }

    /// 「1 / 6」里的分母。
    static var count: Int { allCases.count }

    /// 顶部步骤条上的短名，太长会挤。
    var shortTitle: String {
        switch self {
        case .welcome: String(localized: "欢迎", bundle: AppLanguage.currentBundle)
        case .cli: "CLI"
        case .model: String(localized: "模型", bundle: AppLanguage.currentBundle)
        case .agents: "Agent"
        case .vault: String(localized: "知识库", bundle: AppLanguage.currentBundle)
        case .firstRun: String(localized: "开始", bundle: AppLanguage.currentBundle)
        }
    }
}
