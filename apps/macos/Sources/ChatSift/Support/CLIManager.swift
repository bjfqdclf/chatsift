import Foundation

/// CLI 管理动作：安装 / 更新 / 卸载。
enum CLIAction: String, CaseIterable, Identifiable {
    case install
    case update
    case uninstall

    var id: String { rawValue }

    var title: String {
        switch self {
        case .install: "安装"
        case .update: "更新"
        case .uninstall: "卸载"
        }
    }

    var symbol: String {
        switch self {
        case .install: "arrow.down.circle"
        case .update: "arrow.triangle.2.circlepath"
        case .uninstall: "trash"
        }
    }

    /// 卸载会删掉 `uv tool` 里的整个包，界面要二次确认。
    var isDestructive: Bool { self == .uninstall }
}

/// `sift` 的安装来源：默认从 GitHub 仓库装，也可以指向本地 clone。
enum CLIInstallSource: Equatable {
    case github
    case local(URL)

    /// 传给 `uv tool install` 的包描述。
    var argument: String {
        switch self {
        case .github: CLIManager.packageSpec
        case let .local(url): url.path
        }
    }

    var title: String {
        switch self {
        case .github: "GitHub 仓库"
        case .local: "本地目录"
        }
    }
}

/// 一次 CLI 管理动作的结果，给界面一行明确反馈。
struct CLINote: Equatable {
    enum Level { case ok, warn, fail }
    var level: Level
    var text: String
}

/// 查最新版本的结果：`Result` 的失败分支要求 Error，这里只需要一句人话原因。
enum LatestVersionResult: Equatable {
    case success(String)
    case failure(String)
}

/// CLI 是否最新：以 GitHub 最新 Release 为基准，跟 `sift --version` 比。
///
/// 不用「与客户端版本是否一致」来判断：客户端和 CLI 可以各自发版，
/// 只要 CLI 是最新的就没事，反过来客户端 2.0.0 + CLI 1.1.1 才是真落后。
enum CLIUpdateCheck: Equatable {
    case idle
    case checking
    case upToDate(String)
    case outdated(String)
    case failed(String)
}

/// `uv tool` 的薄封装：定位 uv、拼命令、解析版本。
///
/// 安装 / 更新 / 卸载都交给 uv 自己做，app 不直接搬文件：
/// `uv tool install` 会写 `~/.local/share/uv/tools/chatsift` 并在 `~/.local/bin` 建软链，
/// 手动删除容易留下半个包，所以只走官方命令。
enum CLIManager {
    /// `uv tool` 里登记的包名（与 `pyproject.toml` 的 `name` 一致）。
    static let packageName = "chatsift"
    /// 默认安装来源；与 README 里给用户的那条命令保持一致。
    static let packageSpec = "git+https://github.com/bjfqdclf/chatsift"
    static let uvInstallURL = URL(string: "https://docs.astral.sh/uv/getting-started/installation/")!
    static let homebrewCommand = "brew install uv"

    /// uv 的常见落点；GUI 进程的 PATH 很短，不能只靠 PATH 找。
    private static let uvCandidates = [
        "~/.local/bin/uv",
        "~/.cargo/bin/uv",
        "/opt/homebrew/bin/uv",
        "/usr/local/bin/uv",
        "/usr/bin/uv",
    ]

    static func locateUV(manual: String? = nil) -> URL? {
        if let manual, !manual.isEmpty {
            let url = SiftLocator.expand(manual)
            if SiftLocator.isExecutable(url) { return url }
        }
        for path in uvCandidates {
            let url = SiftLocator.expand(path)
            if SiftLocator.isExecutable(url) { return url }
        }
        let searchPaths = (ProcessInfo.processInfo.environment["PATH"] ?? "")
            .split(separator: ":")
            .map(String.init)
        for dir in searchPaths {
            let url = URL(fileURLWithPath: dir).appendingPathComponent("uv")
            if SiftLocator.isExecutable(url) { return url }
        }
        return nil
    }

    static func arguments(for action: CLIAction, source: CLIInstallSource) -> [String] {
        switch action {
        case .install: installArguments(source: source)
        case .update: updateArguments()
        case .uninstall: uninstallArguments()
        }
    }

    /// `--force` 让「已装过」也直接覆盖，避免首次安装和重装走两条分支。
    static func installArguments(source: CLIInstallSource = .github) -> [String] {
        ["tool", "install", "--force", source.argument]
    }

    /// `uv tool upgrade` 会按安装时记录的来源重新解析，git 来源就是重新拉仓库。
    static func updateArguments() -> [String] {
        ["tool", "upgrade", packageName]
    }

    static func uninstallArguments() -> [String] {
        ["tool", "uninstall", packageName]
    }

    /// 界面上展示的命令行；只用于显示与日志，不参与执行。
    static func commandPreview(_ arguments: [String], uv: String = "uv") -> String {
        ([uv] + arguments).joined(separator: " ")
    }

    /// `uv 0.11.21 (Homebrew 2026-06-11 aarch64-apple-darwin)` → `0.11.21`。
    static func parseUVVersion(_ text: String) -> String? {
        let first = text
            .split(separator: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .first { !$0.isEmpty }
        guard let first else { return nil }
        let parts = first.split(separator: " ").map(String.init)
        if parts.first == "uv", parts.count > 1 { return parts[1] }
        return parts.first
    }

    /// `uv tool list` 里找本包那一行：`chatsift v1.1.1` → `1.1.1`。
    static func parseToolVersion(_ text: String, package: String = packageName) -> String? {
        for raw in text.split(separator: "\n", omittingEmptySubsequences: false) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            guard line.hasPrefix(package + " "), !line.hasPrefix("- ") else { continue }
            let rest = line.dropFirst(package.count).trimmingCharacters(in: .whitespaces)
            guard rest.hasPrefix("v") else { continue }
            let version = rest.dropFirst().split(separator: " ").first.map(String.init) ?? ""
            return version.isEmpty ? nil : version
        }
        return nil
    }

    /// 跑一条 uv 子命令并取回输出。会阻塞到进程退出，只能在后台线程调用。
    static func capture(_ arguments: [String], uv: URL, environment: [String: String]? = nil) -> (status: Int32, text: String) {
        let process = Process()
        process.executableURL = uv
        process.arguments = arguments
        var env = environment ?? ProcessInfo.processInfo.environment
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        guard (try? process.run()) != nil else { return (-1, "") }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return (process.terminationStatus, String(decoding: data, as: UTF8.self))
    }

    // MARK: - 最新版本

    /// 只认正式 Release；latest 会自动跳过 draft 和 pre-release。
    static let latestReleaseURL = URL(string: "https://api.github.com/repos/bjfqdclf/chatsift/releases/latest")!

    /// 从 GitHub Release 的 JSON 里取 tag：`{"tag_name":"v1.1.1"}` → `1.1.1`。
    static func parseLatestTag(_ json: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: json) as? [String: Any],
              let tag = object["tag_name"] as? String, !tag.isEmpty else { return nil }
        return tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
    }

    /// 拉一次最新 Release 的版本号；失败时带一句人话原因。
    static func fetchLatestVersion(timeout: TimeInterval = 8, session: URLSession = .shared) async -> LatestVersionResult {
        var request = URLRequest(url: latestReleaseURL)
        request.timeoutInterval = timeout
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        request.setValue("ChatSift-macOS", forHTTPHeaderField: "User-Agent")
        do {
            let (data, response) = try await session.data(for: request)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                return .failure("GitHub 返回 \(http.statusCode)")
            }
            guard let version = parseLatestTag(data) else {
                return .failure("没解析出版本号")
            }
            return .success(version)
        } catch {
            return .failure(error.localizedDescription)
        }
    }

    /// 逐段比数字：`1.10.0` > `1.9.0`，缺的段补 0；带 `-rc1` 这类后缀时只比前面的数字。
    /// 解析不出数字返回 nil，交给调用方当成「没法判断」而不是「已是最新」。
    static func compareVersions(_ lhs: String, _ rhs: String) -> Int? {
        func numbers(_ text: String) -> [Int]? {
            var value = text.trimmingCharacters(in: .whitespaces)
            if value.hasPrefix("v") || value.hasPrefix("V") { value.removeFirst() }
            let core = value.split(separator: "-").first.map(String.init) ?? value
            let parts = core.split(separator: ".").map { Int($0) }
            guard !parts.isEmpty, !parts.contains(where: { $0 == nil }) else { return nil }
            return parts.compactMap { $0 }
        }
        guard let left = numbers(lhs), let right = numbers(rhs) else { return nil }
        for index in 0..<max(left.count, right.count) {
            let a = index < left.count ? left[index] : 0
            let b = index < right.count ? right[index] : 0
            if a != b { return a < b ? -1 : 1 }
        }
        return 0
    }

    /// 拿「已安装版本」和「最新版本」算一次检查结果。
    static func updateState(installed: String?, latest: String) -> CLIUpdateCheck {
        guard let installed else { return .failed("没读到已安装的版本") }
        guard let order = compareVersions(installed, latest) else {
            return .failed("版本号无法比较（\(installed) vs \(latest)）")
        }
        return order < 0 ? .outdated(latest) : .upToDate(latest)
    }
}
