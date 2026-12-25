import CoreServices
import Foundation

/// 监听知识库目录变更（FSEvents），替代总览页每 60 秒轮询刷新。
///
/// 只接收目录级事件，不读取文件内容；回调统一切回主线程，由 `AppModel` 做短抖动合并。
final class VaultFileMonitor {
    private var stream: FSEventStreamRef?
    private let queue = DispatchQueue(label: "com.chatsift.vault-monitor", qos: .utility)
    private var handler: (() -> Void)?

    private(set) var watchedPaths: [String] = []

    var isRunning: Bool { stream != nil }

    func start(paths: [String], latency: CFTimeInterval = 0.25, handler: @escaping () -> Void) {
        stop()
        let valid = paths.filter { !$0.isEmpty }
        guard !valid.isEmpty else { return }
        self.handler = handler
        self.watchedPaths = valid
        var context = FSEventStreamContext(
            version: 0,
            info: Unmanaged.passUnretained(self).toOpaque(),
            retain: nil,
            release: nil,
            copyDescription: nil
        )
        let flags = FSEventStreamCreateFlags(
            kFSEventStreamCreateFlagFileEvents
                | kFSEventStreamCreateFlagWatchRoot
                | kFSEventStreamCreateFlagNoDefer
        )
        guard let created = FSEventStreamCreate(
            kCFAllocatorDefault,
            vaultFSEventCallback,
            &context,
            valid as CFArray,
            FSEventStreamEventId(kFSEventStreamEventIdSinceNow),
            latency,
            flags
        ) else {
            self.handler = nil
            self.watchedPaths = []
            return
        }
        FSEventStreamSetDispatchQueue(created, queue)
        guard FSEventStreamStart(created) else {
            FSEventStreamInvalidate(created)
            FSEventStreamRelease(created)
            self.handler = nil
            self.watchedPaths = []
            return
        }
        stream = created
    }

    func stop() {
        if let stream {
            FSEventStreamStop(stream)
            FSEventStreamInvalidate(stream)
            FSEventStreamRelease(stream)
        }
        stream = nil
        handler = nil
        watchedPaths = []
    }

    deinit {
        stop()
    }

    fileprivate func notify() {
        guard let handler else { return }
        DispatchQueue.main.async {
            handler()
        }
    }
}

private func vaultFSEventCallback(
    _ stream: ConstFSEventStreamRef,
    _ clientCallBackInfo: UnsafeMutableRawPointer?,
    _ numEvents: Int,
    _ eventPaths: UnsafeMutableRawPointer,
    _ eventFlags: UnsafePointer<FSEventStreamEventFlags>,
    _ eventIds: UnsafePointer<FSEventStreamEventId>
) {
    _ = stream
    _ = numEvents
    _ = eventPaths
    _ = eventFlags
    _ = eventIds
    guard let clientCallBackInfo else { return }
    let monitor = Unmanaged<VaultFileMonitor>
        .fromOpaque(clientCallBackInfo)
        .takeUnretainedValue()
    monitor.notify()
}
