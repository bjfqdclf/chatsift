import Foundation

/// Wiki 检查子进程执行器抽象：生产走 `WikiLintRunner`，测试可注入 fake runner。
protocol WikiLintProcessRunning: AnyObject {
    func start(
        binary: URL,
        arguments: [String],
        environment: [String: String],
        onStdout: @escaping (String) -> Void,
        onStderr: @escaping (String) -> Void,
        onExit: @escaping (Int32) -> Void
    ) throws
    func terminateAll()
}

/// 跑 `sift wiki lint --json --dry-run`：独立于主任务队列与其它 runner，
/// 分离 stdout / stderr，回调统一派发到主线程，支持终止；不触碰 UserDefaults / 日志 / 历史 / 通知。
final class WikiLintRunner: WikiLintProcessRunning {
    private var process: Process?
    private let lock = NSLock()

    func start(
        binary: URL,
        arguments: [String],
        environment: [String: String],
        onStdout: @escaping (String) -> Void,
        onStderr: @escaping (String) -> Void,
        onExit: @escaping (Int32) -> Void
    ) throws {
        let proc = Process()
        proc.executableURL = binary
        proc.arguments = arguments
        proc.environment = environment
        proc.standardInput = FileHandle.nullDevice

        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardOutput = outPipe
        proc.standardError = errPipe

        let outBuffer = UTF8StreamBuffer()
        let errBuffer = UTF8StreamBuffer()

        outPipe.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            guard !data.isEmpty else { return }
            let text = outBuffer.append(data)
            if !text.isEmpty {
                DispatchQueue.main.async { onStdout(text) }
            }
        }
        errPipe.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            guard !data.isEmpty else { return }
            let text = errBuffer.append(data)
            if !text.isEmpty {
                DispatchQueue.main.async { onStderr(text) }
            }
        }
        proc.terminationHandler = { finished in
            outPipe.fileHandleForReading.readabilityHandler = nil
            errPipe.fileHandleForReading.readabilityHandler = nil
            let restOut = outPipe.fileHandleForReading.readDataToEndOfFile()
            let restErr = errPipe.fileHandleForReading.readDataToEndOfFile()
            let tailOut = outBuffer.append(restOut) + outBuffer.flush()
            let tailErr = errBuffer.append(restErr) + errBuffer.flush()
            let code = finished.terminationStatus
            DispatchQueue.main.async {
                if !tailOut.isEmpty { onStdout(tailOut) }
                if !tailErr.isEmpty { onStderr(tailErr) }
                onExit(code)
            }
        }

        try proc.run()
        lock.lock()
        process = proc
        lock.unlock()
    }

    func terminateAll() {
        lock.lock()
        let proc = process
        lock.unlock()
        guard let proc, proc.isRunning else { return }
        proc.terminate()
    }
}
