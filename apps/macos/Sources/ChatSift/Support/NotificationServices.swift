import AppKit
import Darwin
import Foundation
import UserNotifications

// MARK: - 真实系统通知适配器（无 App bundle 环境不会创建）

final class SystemNotificationAdapter: NSObject, NotificationSending, NotificationAuthorizationProviding, UNUserNotificationCenterDelegate {
    private let center = UNUserNotificationCenter.current()

    override init() {
        super.init()
        center.delegate = self
    }

    func authorizationStatus(completion: @escaping (NotificationAuthorizationStatus) -> Void) {
        center.getNotificationSettings { settings in
            let status: NotificationAuthorizationStatus
            switch settings.authorizationStatus {
            case .notDetermined: status = .notDetermined
            case .denied: status = .denied
            case .authorized: status = .authorized
            case .provisional: status = .provisional
            case .ephemeral: status = .ephemeral
            @unknown default: status = .unknown
            }
            completion(status)
        }
    }

    func requestAuthorization(completion: @escaping (Bool) -> Void) {
        center.requestAuthorization(options: [.alert, .sound]) { granted, _ in
            completion(granted)
        }
    }

    func send(_ message: NotificationMessage, completion: @escaping () -> Void) {
        let content = UNMutableNotificationContent()
        content.title = message.title
        content.body = message.body
        content.sound = .default
        content.userInfo = message.userInfo
        let request = UNNotificationRequest(identifier: message.identifier, content: content, trigger: nil)
        center.add(request) { _ in completion() }
    }

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let dismiss = response.actionIdentifier == UNNotificationDismissActionIdentifier
        let destination = NotificationDestination(userInfo: response.notification.request.content.userInfo)
        DispatchQueue.main.async {
            if dismiss {
                NotificationRouting.handleDismiss()
            } else {
                NotificationRouting.handleClick(destination: destination)
            }
            completionHandler()
        }
    }

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .sound])
    }
}

@MainActor
enum NotificationEnvironment {
    static let appBundleIdentifier = "ai.flkj.chatsift"

    static var isAppBundle: Bool {
        Bundle.main.bundleIdentifier == appBundleIdentifier
    }

    static func makeCoordinator(defaults: UserDefaults, enabled: Bool) -> NotificationCoordinator {
        if isAppBundle {
            let adapter = SystemNotificationAdapter()
            return NotificationCoordinator(
                sender: adapter,
                authorizer: adapter,
                defaults: defaults,
                isEnabled: enabled,
                preferenceFileURL: NotificationPreferenceFile.defaultURL
            )
        }
        return NotificationCoordinator(
            sender: NoopNotificationSender(),
            authorizer: NoopNotificationAuthorizer(),
            defaults: defaults,
            isEnabled: enabled,
            preferenceFileURL: nil
        )
    }
}

// MARK: - 通知协调器

enum ScheduleNotificationOrigin {
    case watcher
    case urlSignal
    case appTrigger
    case backgroundLaunch
}

@MainActor
final class NotificationCoordinator {
    static let enabledDefaultsKey = "notificationsEnabled"

    let sender: NotificationSending
    let authorizer: NotificationAuthorizationProviding
    let defaults: UserDefaults
    let preferenceFileURL: URL?
    let deduper: ScheduleFingerprintDeduper

    private(set) var isEnabled: Bool
    private(set) var authorizationStatus: NotificationAuthorizationStatus = .notDetermined
    private var didRequestAuthorization = false
    var onAuthorizationChanged: ((NotificationAuthorizationStatus) -> Void)?

    init(
        sender: NotificationSending,
        authorizer: NotificationAuthorizationProviding,
        defaults: UserDefaults = .standard,
        isEnabled: Bool? = nil,
        preferenceFileURL: URL? = nil,
        deduper: ScheduleFingerprintDeduper? = nil
    ) {
        self.sender = sender
        self.authorizer = authorizer
        self.defaults = defaults
        self.preferenceFileURL = preferenceFileURL
        if let isEnabled {
            self.isEnabled = isEnabled
        } else {
            self.isEnabled = (defaults.object(forKey: Self.enabledDefaultsKey) as? Bool) ?? true
        }
        self.deduper = deduper ?? ScheduleFingerprintDeduper(
            store: UserDefaultsFingerprintStore(defaults: defaults)
        )
    }

    var authorizationDeniedNotice: Bool {
        isEnabled && authorizationStatus == .denied
    }

    func setEnabled(_ enabled: Bool) {
        isEnabled = enabled
        defaults.set(enabled, forKey: Self.enabledDefaultsKey)
        mirrorPreference()
    }

    func mirrorPreference() {
        guard let preferenceFileURL else { return }
        NotificationPreferenceFile.write(enabled: isEnabled, to: preferenceFileURL)
    }

    func refreshAuthorizationStatus(completion: (() -> Void)? = nil) {
        authorizer.authorizationStatus { [weak self] status in
            Self.onMain {
                guard let self else { return }
                self.updateAuthorizationStatus(status)
                completion?()
            }
        }
    }

    /// 仅前台首次使用场景调用：notDetermined 时请求一次；后台 / 启动 / 测试不调用。
    func prepareForegroundAuthorizationIfNeeded() {
        guard isEnabled else { return }
        authorizer.authorizationStatus { [weak self] status in
            Self.onMain {
                guard let self else { return }
                self.updateAuthorizationStatus(status)
                guard status == .notDetermined, !self.didRequestAuthorization else { return }
                self.didRequestAuthorization = true
                self.authorizer.requestAuthorization { _ in
                    self.authorizer.authorizationStatus { newStatus in
                        Self.onMain {
                            self.updateAuthorizationStatus(newStatus)
                        }
                    }
                }
            }
        }
    }

    private func updateAuthorizationStatus(_ status: NotificationAuthorizationStatus) {
        guard authorizationStatus != status || onAuthorizationChanged != nil else { return }
        authorizationStatus = status
        onAuthorizationChanged?(status)
    }

    static func onMain(_ block: @escaping () -> Void) {
        if Thread.isMainThread {
            block()
        } else {
            DispatchQueue.main.async(execute: block)
        }
    }

    // MARK: 长任务通知

    func sendLongTask(_ summary: TaskNotificationSummary) {
        guard isEnabled, let message = NotificationMessageBuilder.longTask(summary) else { return }
        deliver(message) { _ in }
    }

    private func deliver(_ message: NotificationMessage, completion: @escaping (Bool) -> Void) {
        guard isEnabled else {
            completion(false)
            return
        }
        authorizer.authorizationStatus { [weak self] status in
            Self.onMain {
                guard let self else { return }
                self.updateAuthorizationStatus(status)
                guard status.canSend else {
                    completion(false)
                    return
                }
                self.sender.send(message) {
                    Self.onMain { completion(true) }
                }
            }
        }
    }

    // MARK: 待办提醒

    /// 发送一次未完成待办提醒；是否去重由调用方（AppModel）按日控制。
    func sendTodoReminder(day: String, openCount: Int, highCount: Int) {
        guard isEnabled,
              let message = NotificationMessageBuilder.todoReminder(
                  day: day,
                  openCount: openCount,
                  highCount: highCount
              ) else { return }
        deliver(message) { _ in }
    }

    // MARK: 定时任务通知

    /// 启动水位：登记当前已有摘要但不补发通知。
    func initializeScheduleWatermark(lastRun: ScheduleLastRun?, rawData: Data?) {
        guard let fingerprint = Self.scheduleFingerprint(lastRun: lastRun, rawData: rawData) else { return }
        if !deduper.isProcessed(fingerprint) {
            deduper.markProcessed(fingerprint)
        }
    }

    @discardableResult
    func processScheduleResult(
        lastRun: ScheduleLastRun?,
        rawData: Data?,
        exitCode: Int? = nil,
        origin: ScheduleNotificationOrigin,
        fallbackFingerprint: String? = nil,
        fallbackTriggerLabel: String? = nil,
        fallbackDate: String? = nil,
        retryPendingCheck: ((ScheduleLastRun) -> Bool)? = nil,
        completion: ((Bool) -> Void)? = nil
    ) -> Bool {
        let fingerprint: String
        if let lastRun, let computed = ScheduleFingerprint.make(lastRun) {
            fingerprint = computed
        } else if origin == .appTrigger, let fallbackFingerprint, !fallbackFingerprint.isEmpty {
            // 应用内手动触发：摘要缺失 / 损坏时每次运行独立通知；摘要正常时仍共享摘要指纹。
            fingerprint = fallbackFingerprint
        } else if let rawData, !rawData.isEmpty {
            fingerprint = ScheduleFingerprint.make(rawData: rawData)
        } else if let fallbackFingerprint, !fallbackFingerprint.isEmpty {
            fingerprint = fallbackFingerprint
        } else {
            fingerprint = "schedule-empty-\(exitCode ?? -1)"
        }
        if deduper.isProcessed(fingerprint) {
            completion?(false)
            return false
        }
        if origin != .appTrigger, let lastRun, retryPendingCheck?(lastRun) == true {
            deduper.markProcessed(fingerprint)
            completion?(false)
            return false
        }
        deduper.markProcessed(fingerprint)
        guard isEnabled else {
            completion?(false)
            return false
        }
        guard let message = NotificationMessageBuilder.schedule(ScheduleNotificationInput(
            lastRun: lastRun,
            exitCode: exitCode,
            fingerprint: fingerprint,
            fallbackTriggerLabel: fallbackTriggerLabel,
            fallbackDate: fallbackDate
        )) else {
            completion?(false)
            return false
        }
        deliver(message) { sent in completion?(sent) }
        return true
    }

    private static func scheduleFingerprint(lastRun: ScheduleLastRun?, rawData: Data?) -> String? {
        if let lastRun, let fingerprint = ScheduleFingerprint.make(lastRun) {
            return fingerprint
        }
        if let rawData, !rawData.isEmpty {
            return ScheduleFingerprint.make(rawData: rawData)
        }
        return nil
    }
}

// MARK: - 定时摘要文件监听

@MainActor
final class ScheduleFileMonitor {
    private let path: String
    private let onChange: () -> Void
    private var directoryFD: Int32 = -1
    private var directorySource: DispatchSourceFileSystemObject?
    private var timer: DispatchSourceTimer?
    private var observer: NSObjectProtocol?
    private var started = false

    init(path: String, onChange: @escaping () -> Void) {
        self.path = path
        self.onChange = onChange
    }

    func start() {
        guard !started else { return }
        started = true
        openDirectoryWatch()
        let timer = DispatchSource.makeTimerSource(queue: .main)
        timer.schedule(deadline: .now() + 5, repeating: 5)
        timer.setEventHandler { [weak self] in
            self?.onChange()
        }
        timer.resume()
        self.timer = timer
        observer = NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in self?.onChange() }
        }
    }

    func stop() {
        started = false
        timer?.cancel()
        timer = nil
        if let observer {
            NotificationCenter.default.removeObserver(observer)
            self.observer = nil
        }
        closeDirectoryWatch()
    }

    private func openDirectoryWatch() {
        closeDirectoryWatch()
        let directory = URL(fileURLWithPath: path).deletingLastPathComponent().path
        let fd = open(directory, O_EVTONLY)
        guard fd >= 0 else { return }
        directoryFD = fd
        let source = DispatchSource.makeFileSystemObjectSource(
            fileDescriptor: fd,
            eventMask: [.write, .rename, .delete, .attrib],
            queue: .main
        )
        source.setEventHandler { [weak self] in
            self?.onChange()
        }
        source.setCancelHandler {
            close(fd)
        }
        directorySource = source
        source.resume()
    }

    private func closeDirectoryWatch() {
        directorySource?.cancel()
        directorySource = nil
        directoryFD = -1
    }
}

// MARK: - URL Scheme 与点击路由

enum ScheduleWakeURL {
    static let string = "chatsift://schedule/result"

    static func matches(_ url: URL) -> Bool {
        guard let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        return components.scheme?.lowercased() == "chatsift"
            && components.host?.lowercased() == "schedule"
            && components.path == "/result"
    }
}

@MainActor
enum NotificationRouting {
    static weak var model: AppModel?
    private static var pendingDestinations: [NotificationDestination] = []
    private static var pendingURLs: [URL] = []

    static func bind(_ model: AppModel) {
        self.model = model
        let destinations = pendingDestinations
        pendingDestinations.removeAll()
        for destination in destinations {
            model.handleNotificationDestination(destination)
        }
        let urls = pendingURLs
        pendingURLs.removeAll()
        if AppDelegate.isBackgroundNotificationLaunch {
            for url in urls {
                model.handleBackgroundNotificationURL(url)
            }
        } else {
            for url in urls {
                model.handleNotificationURL(url)
            }
        }
    }

    static func handleClick(destination: NotificationDestination?) {
        guard let destination else { return }
        if let model {
            model.handleNotificationDestination(destination)
        } else {
            pendingDestinations.append(destination)
        }
    }

    static func handleDismiss() {
        // 用户关闭 / 忽略通知：不切页、不做事。
    }

    static func resetForTesting() {
        model = nil
        pendingDestinations.removeAll()
        pendingURLs.removeAll()
    }

    static func handleURL(_ url: URL) {
        guard ScheduleWakeURL.matches(url) else { return }
        if let model {
            if AppDelegate.isBackgroundNotificationLaunch {
                model.handleBackgroundNotificationURL(url)
            } else {
                model.handleNotificationURL(url)
            }
        } else {
            pendingURLs.append(url)
        }
    }
}
