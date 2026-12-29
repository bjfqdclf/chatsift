import AppKit
import Foundation

/// 界面语言偏好。
///
/// 文案以简体中文为源语言（中文原文即 key），英文翻译在 `Resources/en.lproj/Localizable.strings`，
/// 由 `build-app.sh` 拷进 `ChatSift.app/Contents/Resources`。SwiftUI 字面量（`Text("…")`）自动查表，
/// 模型层的 `String` 文案用 `String(localized:)` 包一层；找不到翻译时回退中文原文（测试环境即如此）。
///
/// 切换语言 = 写 app 域的 `AppleLanguages`（Foundation 在进程启动时读取），所以需要重启 App 才生效；
/// 「跟随系统」即删掉这个覆盖项。
enum AppLanguage: String, CaseIterable, Identifiable {
    case system
    case simplifiedChinese = "zh-Hans"
    case english = "en"

    static let defaultsKey = "AppleLanguages"

    var id: String { rawValue }

    /// 选项名：语言本身用自称（不随界面语言变化），只有「跟随系统」需要翻译。
    var displayName: String {
        switch self {
        case .system: String(localized: "跟随系统")
        case .simplifiedChinese: "简体中文"
        case .english: "English"
        }
    }

    /// 当前保存的偏好（只看指定域，不把全局 `NSGlobalDomain` 的 `AppleLanguages` 当成用户在 App 里的选择）。
    static func stored(in defaults: UserDefaults = .standard, domain: String? = Bundle.main.bundleIdentifier) -> AppLanguage {
        let value: Any?
        if let domain {
            value = defaults.persistentDomain(forName: domain)?[defaultsKey]
        } else {
            value = defaults.object(forKey: defaultsKey)
        }
        guard let first = (value as? [String])?.first else { return .system }
        return from(languageCode: first)
    }

    static func from(languageCode code: String) -> AppLanguage {
        let lower = code.lowercased()
        if lower.hasPrefix("en") { return .english }
        if lower.hasPrefix("zh") { return .simplifiedChinese }
        return .system
    }

    /// 只写偏好；重启后生效。
    static func store(_ language: AppLanguage, in defaults: UserDefaults = .standard) {
        switch language {
        case .system: defaults.removeObject(forKey: defaultsKey)
        default: defaults.set([language.rawValue], forKey: defaultsKey)
        }
    }

    /// 本次进程实际在用的界面语言（启动时已确定，改偏好不会影响它）。
    static var active: AppLanguage {
        from(languageCode: Bundle.main.preferredLocalizations.first ?? "zh-Hans") == .english ? .english : .simplifiedChinese
    }

    /// 重新拉起一个新实例后退出当前实例。
    @MainActor
    static func relaunch() {
        let url = Bundle.main.bundleURL
        guard url.pathExtension == "app" else {
            NSApp.terminate(nil)
            return
        }
        let config = NSWorkspace.OpenConfiguration()
        config.createsNewApplicationInstance = true
        NSWorkspace.shared.openApplication(at: url, configuration: config) { _, _ in
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }
    }
}
