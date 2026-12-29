import Foundation

/// CLI 管理动作：安装 / 更新 / 卸载。
enum CLIAction: String, CaseIterable, Identifiable {
    case install
    case update
    case uninstall

    var id: String { rawValue }

    var title: String {
        switch self {
        case .install: String(localized: "安装", bundle: AppLanguage.currentBundle)
        case .update: String(localized: "更新", bundle: AppLanguage.currentBundle)
        case .uninstall: String(localized: "卸载", bundle: AppLanguage.currentBundle)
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
        case .github: String(localized: "GitHub 仓库", bundle: AppLanguage.currentBundle)
        case .local: String(localized: "本地目录", bundle: AppLanguage.currentBundle)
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

/// 最新版本查询的结果：`Result` 的失败分支要求 Error，这里只需要一句人话原因。
enum LatestReleaseResult: Equatable, Sendable {
    case success(LatestRelease)
    case failure(String)
}

/// GitHub 上一条正式 Release 里跟更新有关的信息。
struct LatestRelease: Equatable, Sendable {
    /// `v2.0.2` → `2.0.2`。
    var version: String
    /// 安装包附件；Release 没挂 `.dmg` 时为 nil，只能退到下载页。
    var dmgURL: URL?
    /// Release 页面，给「查看更新说明」用。
    var pageURL: URL?
}

/// 某个组件（客户端或 CLI）是否最新：以 GitHub 最新 Release 为基准比版本号。
///
/// 不用「客户端与 CLI 是否同号」来判断：两边可以各自发版，
/// 只要比最新的 Release 新就不报警；同一份结果给两边共用，所以不叫 CLIUpdateCheck。
enum VersionCheck: Equatable {
    case idle
    case checking
    case upToDate(String)
    case outdated(String)
    case failed(String)

    /// 可更新到的版本；已是最新、未知或出错时为 nil。
    var availableVersion: String? {
        if case let .outdated(version) = self { return version }
        return nil
    }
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

    /// Release 页面：更新说明与手动下载都落在这里。
    static let latestReleasePageURL = URL(string: "https://github.com/bjfqdclf/chatsift/releases/latest")!

    /// 从 GitHub Release 的 JSON 里取 tag：`{"tag_name":"v1.1.1"}` → `1.1.1`。
    static func parseLatestTag(_ json: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: json) as? [String: Any],
              let tag = object["tag_name"] as? String, !tag.isEmpty else { return nil }
        return tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
    }

    /// 解析整条 Release：版本号 + `.dmg` 附件 + 页面地址。
    ///
    /// 附件只认 `.dmg`，且排在前面的是 GitHub 上传顺序里的第一个；
    /// 没有附件不算失败——老版本 Release 只挂了源码包，这时退到下载页。
    static func parseLatestRelease(_ json: Data) -> LatestRelease? {
        guard let object = try? JSONSerialization.jsonObject(with: json) as? [String: Any],
              let tag = object["tag_name"] as? String, !tag.isEmpty else { return nil }
        let version = tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
        let assets = object["assets"] as? [[String: Any]] ?? []
        let dmg = assets
            .first { ($0["name"] as? String)?.lowercased().hasSuffix(".dmg") == true }
            .flatMap { ($0["browser_download_url"] as? String).flatMap(URL.init(string:)) }
        let page = (object["html_url"] as? String).flatMap(URL.init(string:))
        return LatestRelease(version: version, dmgURL: dmg, pageURL: page)
    }

    /// 拉一次最新 Release（版本号 + DMG 附件）；失败时带一句人话原因。
    ///
    /// 先走 API（能拿到真实附件地址），失败再走网页重定向：匿名 API 每个出口 IP
    /// 只有 60 次/小时，共享出口很容易撞上 403，重试只会把配额用得更干净。
    static func fetchLatestRelease(timeout: TimeInterval = 8, session: URLSession = .shared) async -> LatestReleaseResult {
        switch await requestLatestRelease(timeout: timeout, session: session) {
        case let .success(release):
            return .success(release)
        case let .failure(reason):
            switch await fetchLatestReleaseFromRedirect(timeout: timeout, session: session) {
            case let .success(release):
                return .success(release)
            case let .failure(webReason):
                // 两条原因各占一行：弹窗里一段话塞两条信息，读起来像报错串。
                return .failure(String(localized: "接口：\(tidy(reason))\n网页：\(tidy(webReason))", bundle: AppLanguage.currentBundle))
            }
        }
    }

    /// 去掉末尾的句号再拼接：`localizedDescription` 自带「。」，连起来会变成「。；」。
    private static func tidy(_ reason: String) -> String {
        reason.trimmingCharacters(in: CharacterSet(charactersIn: "。."))
    }

    /// 走 API 的那条路。
    private static func requestLatestRelease(timeout: TimeInterval, session: URLSession) async -> LatestReleaseResult {
        var request = URLRequest(url: latestReleaseURL)
        request.timeoutInterval = timeout
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        request.setValue("ChatSift-macOS", forHTTPHeaderField: "User-Agent")
        do {
            let (data, response) = try await session.data(for: request)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                return .failure(describe(http.statusCode))
            }
            guard let release = parseLatestRelease(data) else {
                return .failure(String(localized: "没解析出版本号", bundle: AppLanguage.currentBundle))
            }
            return .success(release)
        } catch {
            return .failure(error.localizedDescription)
        }
    }

    /// 接口被限流 / 被挡时的兜底：`/releases/latest` 会 302 到 `/releases/tag/v2.0.2`，
    /// 从最终 URL 取 tag，再按发版约定拼出 DMG 地址（`…/releases/download/v2.0.2/ChatSift-2.0.2.dmg`）。
    /// 网页没有接口配额，代价是附件名只能靠约定，拿不到时退回下载页。
    static func fetchLatestReleaseFromRedirect(timeout: TimeInterval = 8, session: URLSession = .shared) async -> LatestReleaseResult {
        var request = URLRequest(url: latestReleasePageURL)
        request.timeoutInterval = timeout
        request.setValue("ChatSift-macOS", forHTTPHeaderField: "User-Agent")
        do {
            let (_, response) = try await session.data(for: request)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                return .failure(describe(http.statusCode))
            }
            guard let url = response.url, let version = parseVersion(fromReleaseURL: url) else {
                return .failure(String(localized: "网页地址里没读到 tag", bundle: AppLanguage.currentBundle))
            }
            return .success(LatestRelease(
                version: version,
                dmgURL: downloadURL(version: version),
                pageURL: url
            ))
        } catch {
            return .failure(error.localizedDescription)
        }
    }

    /// `…/releases/tag/v2.0.2` → `2.0.2`；路径里没有 tag 时返回 nil。
    static func parseVersion(fromReleaseURL url: URL) -> String? {
        let parts = url.pathComponents
        guard let index = parts.firstIndex(of: "tag"), index + 1 < parts.count else { return nil }
        let tag = parts[index + 1]
        let version = tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
        return version.isEmpty ? nil : version
    }

    /// 发版约定：tag 固定 `v<版本>`、附件固定 `ChatSift-<版本>.dmg`。
    /// 版本号先过白名单再拼 URL，避免怪字符进路径。
    static func downloadURL(version: String) -> URL? {
        guard AppUpdater.isValidVersion(version) else { return nil }
        return URL(string: "https://github.com/bjfqdclf/chatsift/releases/download/v\(version)/ChatSift-\(version).dmg")
    }

    /// 状态码翻成人话：403/429 基本是匿名接口限流，值得说清楚。
    private static func describe(_ status: Int) -> String {
        switch status {
        case 403, 429: String(localized: "GitHub 返回 \(status)（匿名接口限流，稍后再试）", bundle: AppLanguage.currentBundle)
        case 404: String(localized: "GitHub 返回 404（仓库或发布不存在）", bundle: AppLanguage.currentBundle)
        default: String(localized: "GitHub 返回 \(status)", bundle: AppLanguage.currentBundle)
        }
    }

    /// 只要版本号的薄封装：CLI 页与自检只关心「是不是最新」。
    static func fetchLatestVersion(timeout: TimeInterval = 8, session: URLSession = .shared) async -> LatestVersionResult {
        switch await fetchLatestRelease(timeout: timeout, session: session) {
        case let .success(release): .success(release.version)
        case let .failure(reason): .failure(reason)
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
    static func updateState(installed: String?, latest: String) -> VersionCheck {
        guard let installed else { return .failed(String(localized: "没读到已安装的版本", bundle: AppLanguage.currentBundle)) }
        guard let order = compareVersions(installed, latest) else {
            return .failed(String(localized: "版本号无法比较（\(installed) vs \(latest)）", bundle: AppLanguage.currentBundle))
        }
        return order < 0 ? .outdated(latest) : .upToDate(latest)
    }
}
