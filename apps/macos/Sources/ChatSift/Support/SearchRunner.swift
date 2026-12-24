import Foundation

/// 搜索子进程执行器抽象：生产走 `SearchRunner`，测试可注入 fake runner。
protocol SearchProcessRunning: AnyObject {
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

/// UTF-8 分块缓冲：管道可能把一个多字节字符切成两半，末尾最多留 3 个字节等下一块。
final class UTF8StreamBuffer {
    private var pending = Data()

    func append(_ data: Data) -> String {
        pending.append(data)
        let maxTrim = min(3, pending.count)
        for trim in 0...maxTrim {
            let length = pending.count - trim
            guard length > 0 else { break }
            if let text = String(data: pending.prefix(length), encoding: .utf8) {
                pending = Data(pending.dropFirst(length))
                return text
            }
        }
        // 非法字节序列：按替换字符输出，不永久卡住缓冲区。
        let text = String(decoding: pending, as: UTF8.self)
        pending.removeAll(keepingCapacity: true)
        return text
    }

    func flush() -> String {
        guard !pending.isEmpty else { return "" }
        let rest = String(decoding: pending, as: UTF8.self)
        pending.removeAll(keepingCapacity: true)
        return rest
    }
}

/// 跑 `sift search --json`：分离 stdout / stderr，回调统一派发到主线程。
final class SearchRunner: SearchProcessRunning {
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
