import Foundation

/// 定时任务的状态与命令拼装。
///
/// 真正的读写与系统调度都由 CLI（`sift schedule show --json` / `set` / `disable` / `remove`）
/// 负责，客户端只解析 JSON、收集输入并原样转交，不复制时间或调度逻辑。
struct ScheduleState: Equatable {
    var configured = false
    var enabled = false
    var installed = false
    var time = "23:30"
    var target = "today"
    var sources: [AgentSource] = []
    var pipeline = true
    var model = ""
    var nextRun: String?
    var nextTarget: String?
    var platform = ""
    var logPath = ""
    var error: String?

    /// 界面状态：已启用且系统调度就位才视为真正在运行。
    var isActive: Bool { configured && enabled && installed }
}

enum ScheduleCLI {
    static let today = "today"
    static let yesterday = "yesterday"

    private struct Payload: Codable {
        var configured: Bool?
        var enabled: Bool?
        var installed: Bool?
        var time: String?
        var target: String?
        var sources: [String]?
        var model: String?
        var pipeline: Bool?
        var next_run: String?
        var next_target: String?
        var platform: String?
        var log_path: String?
        var error: String?
    }

    /// 解析 `sift schedule show --json` 的输出；不是 JSON 时返回 nil。
    static func parseStatus(_ data: Data) -> ScheduleState? {
        guard let payload = try? JSONDecoder().decode(Payload.self, from: data) else { return nil }
        var state = ScheduleState()
        state.configured = payload.configured ?? false
        state.enabled = payload.enabled ?? false
        state.installed = payload.installed ?? false
        if let time = payload.time, !time.isEmpty { state.time = time }
        if let target = payload.target, target == today || target == yesterday {
            state.target = target
        }
        state.sources = (payload.sources ?? []).compactMap(AgentSource.init(rawValue:))
        state.pipeline = payload.pipeline ?? true
        state.model = payload.model ?? ""
        state.nextRun = payload.next_run
        state.nextTarget = payload.next_target
        state.platform = payload.platform ?? ""
        state.logPath = payload.log_path ?? ""
        state.error = payload.error
        return state
    }

    /// 归一化 `HH:MM`；格式/范围不对返回 nil。
    static func normalizeTime(_ raw: String) -> String? {
        let parts = raw.trimmingCharacters(in: .whitespaces).split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2,
              !parts[0].isEmpty, !parts[1].isEmpty,
              parts[0].allSatisfy(\.isNumber), parts[1].allSatisfy(\.isNumber),
              let hour = Int(parts[0]), let minute = Int(parts[1]),
              (0...23).contains(hour), (0...59).contains(minute)
        else { return nil }
        return String(format: "%02d:%02d", hour, minute)
    }

    /// 拼出 `sift schedule set …` 的参数。
    static func setArguments(
        time: String,
        target: String,
        sources: [AgentSource],
        pipeline: Bool,
        model: String
    ) -> [String] {
        var arguments = ["schedule", "set", "--time", time, "--target", target]
        if !sources.isEmpty {
            arguments += ["--sources", sources.map(\.rawValue).joined(separator: ",")]
        }
        let trimmed = model.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty { arguments += ["--model", trimmed] }
        if !pipeline { arguments.append("--only-summary") }
        return arguments
    }

    /// 同步读一次状态；失败时带回 error，界面仍可显示配置/安装失败原因。
    static func load(binary: URL?, environment: [String: String]) -> ScheduleState {
        guard let binary else {
            var state = ScheduleState()
            state.error = "找不到 sift 可执行文件"
            return state
        }
        let process = Process()
        process.executableURL = binary
        process.arguments = ["schedule", "show", "--json"]
        var env = environment
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        do {
            try process.run()
        } catch {
            var state = ScheduleState()
            state.error = "读取定时任务失败：\(error.localizedDescription)"
            return state
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            var state = ScheduleState()
            let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            state.error = text.isEmpty ? "读取定时任务失败（exit \(process.terminationStatus)）" : text
            return state
        }
        return parseStatus(data) ?? {
            var state = ScheduleState()
            state.error = "定时任务状态不是合法 JSON"
            return state
        }()
    }
}
