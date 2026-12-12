import Foundation

/// 跑 `sift` 子进程：把输出按块回调到主线程，支持中断整棵进程树。
///
/// `sift summarize` 会再拉起 agent（claude / codex）子进程，只给父进程发信号会留下
/// 孤儿进程，所以中断按「先 SIGINT，宽限后 SIGTERM，再 SIGKILL」逐级作用于整棵树。
final class SiftRunner {
    private var process: Process?
    private let queue = DispatchQueue(label: "chatsift.runner", qos: .userInitiated)

    var isRunning: Bool { process?.isRunning ?? false }

    @discardableResult
    func start(
        binary: URL,
        arguments: [String],
        environment: [String: String],
        workingDirectory: URL? = nil,
        onOutput: @escaping (String) -> Void,
        onExit: @escaping (Int32) -> Void
    ) throws -> Process {
        let proc = Process()
        proc.executableURL = binary
        proc.arguments = arguments
        proc.environment = environment
        if let workingDirectory { proc.currentDirectoryURL = workingDirectory }

        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = pipe
        proc.standardInput = FileHandle.nullDevice

        pipe.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            guard !data.isEmpty else { return }
            let text = String(decoding: data, as: UTF8.self)
            DispatchQueue.main.async { onOutput(text) }
        }

        proc.terminationHandler = { finished in
            pipe.fileHandleForReading.readabilityHandler = nil
            let code = finished.terminationStatus
            DispatchQueue.main.async { onExit(code) }
        }

        try proc.run()
        process = proc
        return proc
    }

    /// 温和中断：整棵树 SIGINT；不退出就升级。
    func interrupt() {
        guard let proc = process, proc.isRunning else { return }
        let root = proc.processIdentifier
        let tree = descendants(of: root)
        signal(tree + [root], SIGINT)
        escalate(root: root, tree: tree, signal: SIGTERM, after: 2.5)
        escalate(root: root, tree: tree, signal: SIGKILL, after: 5.0)
    }

    /// 立刻收工：不等待宽限，用于退出 app。
    func terminateAll() {
        guard let proc = process, proc.isRunning else { return }
        let root = proc.processIdentifier
        signal(descendants(of: root) + [root], SIGTERM)
    }

    private func escalate(root: pid_t, tree: [pid_t], signal sig: Int32, after delay: TimeInterval) {
        queue.asyncAfter(deadline: .now() + delay) { [weak self] in
            guard let self, let proc = self.process, proc.isRunning, proc.processIdentifier == root else { return }
            self.signal(tree + [root], sig)
        }
    }

    private func signal(_ pids: [pid_t], _ sig: Int32) {
        for pid in pids where pid > 1 {
            kill(pid, sig)
        }
    }

    /// 用 pgrep -P 递归收集子孙进程（agent 往往再拉一层 node / python）。
    private func descendants(of pid: pid_t) -> [pid_t] {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        task.arguments = ["-P", String(pid)]
        let pipe = Pipe()
        task.standardOutput = pipe
        task.standardError = FileHandle.nullDevice
        guard (try? task.run()) != nil else { return [] }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        let direct = String(decoding: data, as: UTF8.self)
            .split(whereSeparator: \.isNewline)
            .compactMap { pid_t($0.trimmingCharacters(in: .whitespaces)) }
        return direct + direct.flatMap { descendants(of: $0) }
    }
}
