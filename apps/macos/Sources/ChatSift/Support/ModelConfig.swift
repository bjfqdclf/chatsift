import Foundation

/// 大模型接口的三项配置，对应 `.env` 里的三个键。
/// 读写都由 CLI（`sift model set/clear`）负责，app 只负责收集与展示。
struct ModelConfig: Equatable {
    var baseURL: String = ""
    var apiKey: String = ""
    var model: String = ""

    var isComplete: Bool {
        !baseURL.isEmpty && !apiKey.isEmpty && !model.isEmpty
    }

    /// 界面上只露头尾，避免整串 Key 挂在屏幕上被截屏带走。
    var maskedKey: String {
        guard !apiKey.isEmpty else { return String(localized: "（未设置）", bundle: AppLanguage.currentBundle) }
        if apiKey.count <= 8 { return String(repeating: "•", count: apiKey.count) }
        return apiKey.prefix(4) + "…" + apiKey.suffix(4)
    }
}

/// 一次配置动作的结果，用来在设置页给一行明确反馈。
struct ModelStatusNote: Equatable {
    enum Level { case ok, warn, fail }
    var level: Level
    var text: String
}

enum ModelConfigStore {
    static let baseURLKey = "SIFT_API_BASE_URL"
    static let apiKeyKey = "SIFT_API_KEY"
    static let modelKey = "SIFT_API_MODEL"

    /// 以用户级 `.env` 为准（就是 `sift model set` 写入的那个文件）。
    static func load(directory: SiftConfigDirectory = .current) -> ModelConfig {
        let values = SiftEnvironment.fileValues(directory: directory)
        return ModelConfig(
            baseURL: values[baseURLKey] ?? "",
            apiKey: values[apiKeyKey] ?? "",
            model: values[modelKey] ?? ""
        )
    }

    static var configFilePath: URL { SiftEnvironment.configFilePath }

    static func configFilePath(in directory: SiftConfigDirectory) -> URL {
        SiftEnvironment.configFilePath(in: directory)
    }

    /// 从 CLI 输出（`已写入` / `连接成功` / `连接失败` / `未保存` / `已跳过连接测试` / `已清除`）推断状态。
    static func note(for line: String) -> ModelStatusNote? {
        if line.contains("连接成功") {
            return ModelStatusNote(level: .ok, text: line)
        }
        if line.contains("连接失败") || line.contains("未保存") || line.contains("写入配置失败") {
            return ModelStatusNote(level: .fail, text: line)
        }
        if line.contains("已跳过连接测试") {
            return ModelStatusNote(level: .warn, text: line)
        }
        if line.contains("已写入") {
            return ModelStatusNote(level: .ok, text: String(localized: "已保存到 \(configFilePath.path)", bundle: AppLanguage.currentBundle))
        }
        if line.contains("已清除大模型接口配置") {
            return ModelStatusNote(level: .warn, text: String(localized: "已清除接口配置", bundle: AppLanguage.currentBundle))
        }
        return nil
    }
}
