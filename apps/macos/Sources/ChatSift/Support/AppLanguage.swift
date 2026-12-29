import Foundation

/// 界面语言偏好与运行期热切换支持。
///
/// 文案以简体中文为源语言（中文原文即 key），英文翻译在 `Resources/en.lproj/Localizable.strings`，
/// 由 `build-app.sh` 拷进 `ChatSift.app/Contents/Resources`。
///
/// 运行期免重启生效由两层配合完成：
/// 1. SwiftUI 视图字面量（`Text("…")`、`Button("…")` 等）：在根视图注入 `.environment(\.locale, model.appLocale)`，
///    SwiftUI 会按 `locale` 实时查对应 `.lproj`。
/// 2. 模型层 / Support 层的 `String(localized: "…", bundle: AppLanguage.currentBundle)`：
///    通过 `AppLanguage.apply(_:)` 实时切换指向 `en.lproj` / `zh-Hans.lproj` 的子 Bundle。
///
/// 同时也会把选择持久化到 app 域的 `AppleLanguages`，保证下次启动时系统原生面板与菜单保持一致。
enum AppLanguage: String, CaseIterable, Identifiable {
    case system
    case simplifiedChinese = "zh-Hans"
    case english = "en"

    static let defaultsKey = "AppleLanguages"

    var id: String { rawValue }

    /// 选项名：语言本身用自称（不随界面语言变化），只有「跟随系统」随当前语言实时翻译。
    var displayName: String {
        switch self {
        case .system: String(localized: "跟随系统", bundle: Self.currentBundle)
        case .simplifiedChinese: "简体中文"
        case .english: "English"
        }
    }

    /// 实际生效的具体语言（把 `.system` 解析为系统偏好语言，避免受当前 App 域 `AppleLanguages` 影响）。
    var resolved: AppLanguage {
        switch self {
        case .english: return .english
        case .simplifiedChinese: return .simplifiedChinese
        case .system: return Self.systemPreferredLanguage()
        }
    }

    /// 供 SwiftUI `.environment(\.locale, ...)` 使用的 Locale。
    var locale: Locale {
        Locale(identifier: resolved.rawValue)
    }

    // MARK: - 持久化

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

    /// 写入偏好（供下次启动时系统框架读取）。
    static func store(_ language: AppLanguage, in defaults: UserDefaults = .standard) {
        switch language {
        case .system: defaults.removeObject(forKey: defaultsKey)
        default: defaults.set([language.rawValue], forKey: defaultsKey)
        }
    }

    /// 读取 macOS 全局系统首选语言（忽略本 App 自己的 `AppleLanguages` 覆盖）。
    static func systemPreferredLanguage(in defaults: UserDefaults = .standard) -> AppLanguage {
        let globalList = defaults.persistentDomain(forName: UserDefaults.globalDomain)?[defaultsKey] as? [String]
        let candidates = globalList ?? Locale.preferredLanguages
        for code in candidates {
            let mapped = from(languageCode: code)
            if mapped != .system { return mapped }
        }
        return .simplifiedChinese
    }

    // MARK: - 运行期动态 Bundle

    private static let lock = NSLock()
    private static var _current: AppLanguage = stored()
    private static var _currentBundle: Bundle = resolveBundle(for: stored(), baseBundle: .main)

    /// 当前生效的语言选项。
    static var current: AppLanguage {
        lock.withLock { _current }
    }

    /// 供 `String(localized: ..., bundle: AppLanguage.currentBundle)` 实时查表使用的 Bundle。
    static var currentBundle: Bundle {
        lock.withLock { _currentBundle }
    }

    /// 立即切换运行期本地化 Bundle，无需重启 App。
    static func apply(_ language: AppLanguage, baseBundle: Bundle = .main) {
        let resolvedBundle = resolveBundle(for: language, baseBundle: baseBundle)
        lock.withLock {
            _current = language
            _currentBundle = resolvedBundle
        }
    }

    /// 为指定语言解析对应的 `.lproj` 子 Bundle；找不到时回退 `baseBundle`（单元测试环境即如此）。
    static func resolveBundle(for language: AppLanguage, baseBundle: Bundle = .main) -> Bundle {
        let lprojName = language.resolved.rawValue
        if let path = baseBundle.path(forResource: lprojName, ofType: "lproj"),
           let subBundle = Bundle(path: path) {
            return subBundle
        }
        return baseBundle
    }
}
