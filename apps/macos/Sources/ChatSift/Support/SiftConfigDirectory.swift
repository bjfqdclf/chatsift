import Foundation

/// 用户级配置目录解析器，规则与 `src/chatsift/config.py` 的 `user_config_path()` 一致：
/// 非空 `XDG_CONFIG_HOME` 优先，否则回退 `<home>/.config`，再拼接 `chatsift`。
///
/// 只做词法路径拼接，不要求目录存在、不创建目录、不展开 `~`、不读取 shell 配置。
struct SiftConfigDirectory {
    enum Source: Equatable {
        case xdgConfigHome
        case defaultHomeConfig
    }

    let environment: [String: String]
    let homeDirectory: URL
    let source: Source

    /// 基目录（XDG_CONFIG_HOME 或 `<home>/.config`）的规范化字符串。
    let basePath: String
    /// 拼接 `chatsift` 后的目录字符串。
    let chatsiftPath: String

    /// 每次读取都按当前进程环境与主目录计算，不在初始化时固化。
    static var current: SiftConfigDirectory {
        SiftConfigDirectory(
            environment: ProcessInfo.processInfo.environment,
            homeDirectory: FileManager.default.homeDirectoryForCurrentUser
        )
    }

    init(environment: [String: String], homeDirectory: URL) {
        self.environment = environment
        self.homeDirectory = homeDirectory

        if let raw = environment["XDG_CONFIG_HOME"], !raw.isEmpty {
            let base = Self.normalize(raw)
            self.basePath = base
            self.chatsiftPath = Self.append(base, "chatsift")
            self.source = .xdgConfigHome
        } else {
            let home = Self.normalize(homeDirectory.path)
            self.basePath = Self.append(home, ".config")
            // 默认值集中在这里；源码里其他位置不再出现硬编码路径。
            self.chatsiftPath = Self.append(home, ".config/chatsift")
            self.source = .defaultHomeConfig
        }
    }

    var sourceLabel: String {
        switch source {
        case .xdgConfigHome: "XDG_CONFIG_HOME"
        case .defaultHomeConfig: String(localized: "默认 ~/.config", bundle: AppLanguage.currentBundle)
        }
    }

    /// 仅在 XDG_CONFIG_HOME 非空且不是绝对路径时为 true（与 Python 保持同样语义，只提示不拒绝）。
    var isXDGConfigHomeNonAbsolute: Bool {
        guard source == .xdgConfigHome, let raw = environment["XDG_CONFIG_HOME"] else { return false }
        return !raw.hasPrefix("/")
    }

    var xdgConfigHomeWarning: String? {
        guard isXDGConfigHomeNonAbsolute, let raw = environment["XDG_CONFIG_HOME"] else { return nil }
        return String(localized: "XDG_CONFIG_HOME 不是绝对路径（\(raw)），相对路径按进程当前目录解析，建议使用绝对路径", bundle: AppLanguage.currentBundle)
    }

    var baseDirectoryURL: URL { Self.makeURL(basePath) }
    var chatsiftDirectory: URL { Self.makeURL(chatsiftPath) }

    var envFileURL: URL { url(appending: ".env") }
    var notificationsFileURL: URL { url(appending: "notifications.json") }
    var scheduleLastRunURL: URL { url(appending: "schedule-last-run.json") }
    /// 本地会话排除规则（由用户手工创建 / 编辑，客户端只读打开）。
    var exclusionsFileURL: URL { url(appending: "exclusions.json") }
    /// 最近跳过统计（由 CLI 原子写入，客户端只读）。
    var exclusionsStateURL: URL { url(appending: "exclusions-state.json") }
    /// hook 最近触发与跳过原因（由 CLI 原子写入，客户端只读）。
    var hookStatusURL: URL { url(appending: "hook-status.json") }
    var logDirectoryURL: URL { url(appending: "logs") }

    /// 定时摘要路径：优先使用 CLI JSON 返回的 `state.lastRunPath`，为空才回退默认路径。
    func scheduleLastRunPath(preferring lastRunPath: String?) -> String {
        if let lastRunPath, !lastRunPath.isEmpty { return lastRunPath }
        return scheduleLastRunURL.path
    }

    /// 只读探测打开目标：`.env` 存在则打开文件；否则打开最近的已存在目录（chatsift → 基目录 → 上级），
    /// 不创建任何目录；找不到可用目标时返回 nil。
    func openTarget(
        fileExists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }
    ) -> URL? {
        Self.openTarget(
            preferredFile: envFileURL,
            chatsiftDirectory: chatsiftDirectory,
            fileExists: fileExists
        )
    }

    /// 打开会话排除规则：`exclusions.json` 存在则打开文件；否则打开最近的已存在目录
    /// （chatsift → 基目录 → 上级）；不创建任何文件或目录。
    func openExclusionsTarget(
        fileExists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }
    ) -> URL? {
        Self.openTarget(
            preferredFile: exclusionsFileURL,
            chatsiftDirectory: chatsiftDirectory,
            fileExists: fileExists
        )
    }

    private static func openTarget(
        preferredFile: URL,
        chatsiftDirectory: URL,
        fileExists: (String) -> Bool
    ) -> URL? {
        if fileExists(preferredFile.path) { return preferredFile }

        var current = chatsiftDirectory.path
        while true {
            let url = Self.makeURL(current)
            if fileExists(url.path) { return url }
            if current == "/" { return nil }
            let parent = (current as NSString).deletingLastPathComponent
            if parent == current || parent.isEmpty { return nil }
            current = parent
        }
    }

    // MARK: - 词法路径拼接（对齐 Python pathlib.Path）

    private func url(appending component: String) -> URL {
        Self.makeURL(Self.append(chatsiftPath, component))
    }

    static func normalize(_ raw: String) -> String {
        // 对齐 Python PurePosixPath：仅恰好两个前导斜杠保留为根，其余连续斜杠折叠。
        let root: String
        if raw.hasPrefix("//") && !raw.hasPrefix("///") {
            root = "//"
        } else if raw.hasPrefix("/") {
            root = "/"
        } else {
            root = ""
        }
        let parts = raw.split(separator: "/").map(String.init).filter { $0 != "." }
        return root + parts.joined(separator: "/")
    }

    static func append(_ base: String, _ component: String) -> String {
        let left = normalize(base)
        let right = normalize(component)
        if right.isEmpty { return left }
        if left.isEmpty { return right }
        if left == "/" || left == "//" { return left + right }
        return left + "/" + right
    }

    /// 相对路径按进程当前目录解析；不做 `~` 展开（绝对化后不再以 `~` 开头，避免 Foundation 展开）。
    static func makeURL(_ path: String) -> URL {
        if path.hasPrefix("/") { return URL(fileURLWithPath: path) }
        let cwd = normalize(FileManager.default.currentDirectoryPath)
        let absolute = append(cwd, path)
        return URL(fileURLWithPath: absolute)
    }
}
