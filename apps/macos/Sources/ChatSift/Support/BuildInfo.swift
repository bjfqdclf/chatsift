import Foundation

/// 版本信息：客户端版本直接取 `Info.plist`，不在这里再写死一份，避免发版时漏改。
enum BuildInfo {
    static let shortVersion =
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "—"

    static let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? ""

    /// `1.1.0 (2)`；没有 build 号时只显示版本。
    static var display: String {
        build.isEmpty ? shortVersion : "\(shortVersion) (\(build))"
    }

    /// 跑一次 `sift --version` 取 CLI 版本（`sift 1.1.0` → `1.1.0`）。
    ///
    /// 会阻塞到子进程退出，只能在后台线程调用。
    static func siftVersion(at binary: URL?) -> String? {
        guard let binary else { return nil }
        let process = Process()
        process.executableURL = binary
        process.arguments = ["--version"]
        var env = ProcessInfo.processInfo.environment
        env["NO_COLOR"] = "1"
        process.environment = env
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe

        do {
            try process.run()
        } catch {
            return nil
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { return nil }

        let text = String(decoding: data, as: UTF8.self)
        return parseVersion(text)
    }

    /// `sift 1.1.0` / `1.1.0` → `1.1.0`；空输出返回 nil。
    static func parseVersion(_ text: String) -> String? {
        let first = text
            .split(separator: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .first { !$0.isEmpty }
        guard let first else { return nil }
        if first.hasPrefix("sift ") {
            return String(first.dropFirst("sift ".count))
        }
        return first
    }
}
