import Foundation

/// 跑 `sift` 子进程：把输出按块回调到主线程，支持中途终止。
final class SiftRunner {
    private var process: Process?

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

    func terminate() {
        guard let process, process.isRunning else { return }
        process.terminate()
    }

    func interrupt() {
        guard let process, process.isRunning else { return }
        kill(process.processIdentifier, SIGINT)
    }
}
