import AppKit
import SwiftUI

/// 把主窗口找回来：菜单栏常驻的 app 关掉窗口（或 ⌘H）后进程还活着，
/// 这时点 Dock 图标要能回到窗口，而不是什么也不发生。
///
/// SwiftUI 默认的 reopen 只在「还有可见窗口」时才激活窗口；窗口已经被关掉时
/// 它不会重建场景，点 Dock 图标看起来就是死按钮。所以这里留两件东西：
/// - `mainWindow`：主窗口的弱引用，窗口还活着（只是隐藏 / 最小化 / 在别的空间）就直接拿到前台；
/// - `openMain`：视图里才取得到的 `openWindow(id:)`，窗口真被关掉时用它重建场景。
@MainActor
enum WindowReopener {
    /// 由 `RootView` 注册。窗口重建后 `onAppear` 会再注册一次。
    static var openMain: (() -> Void)?
    /// 主窗口本身；窗口被 SwiftUI 销毁后自动变 nil。
    static weak var mainWindow: NSWindow?

    /// 登记主窗口，并顺手把系统标题栏那 2pt 的错位对平（见 `TitlebarAligner`）。
    static func attach(_ window: NSWindow?) {
        guard let window else { return }
        // 只让真正的主窗口登记：已有一扇可见主窗口时，迟到的窗口不能覆盖它。
        if let existing = mainWindow, existing !== window, existing.isVisible {
            return
        }
        mainWindow = window
        // 标题栏里改用居中的标题（见 `RootView` 的 principal toolbar item），
        // 系统那枚左对齐标题藏起来，免得同一个标题出现两次。
        window.titleVisibility = .hidden
        TitlebarAligner.attach(to: window)
    }

    static func reopenMain() {
        // 用 `NSApplication.shared` 而不是 `NSApp`：单元测试里没有启动 AppKit，
        // `NSApp` 可能是 nil，这里要能在测试进程里跑通。
        let app = NSApplication.shared
        app.unhide(nil)
        app.activate(ignoringOtherApps: true)
        // 窗口还在：直接拿到前台，不必重建（重建会丢掉当前选中的页面）。
        if let window = mainWindow {
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.makeKeyAndOrderFront(nil)
            if !window.isVisible { openMain?() }
            return
        }
        openMain?()
    }
}

/// 只干一件事：点 Dock 图标 / 重新激活时，把主窗口捞回来；同时接收通知点击与后台 URL 唤醒。
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    /// 后台 URL 唤醒（未运行被 `open -g -j chatsift://...` 拉起）时不显示窗口、不抢焦点。
    static var isBackgroundNotificationLaunch = false
    private var hasBeenActive = false
    private var didFinishLaunching = false

    /// 启动时就按偏好决定要不要 Dock 图标，别等窗口出来再跳一下。
    func applicationWillFinishLaunching(_ notification: Notification) {
        Self.isBackgroundNotificationLaunch = Self.launchEventIsURL()
        if Self.isBackgroundNotificationLaunch {
            NSApplication.shared.setActivationPolicy(.accessory)
        } else {
            DockIcon.apply(hidden: DockIcon.isHidden())
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        didFinishLaunching = true
        if Self.isBackgroundNotificationLaunch {
            // SwiftUI 可能已经建好窗口：后台唤醒模式立即隐藏，处理完通知后退出。
            for window in NSApplication.shared.windows {
                window.orderOut(nil)
            }
            NSApplication.shared.setActivationPolicy(.accessory)
            // 兜底：URL 回调缺失 / 模型未就绪时也绝不留在后台或菜单栏。
            DispatchQueue.main.asyncAfter(deadline: .now() + 6) {
                if Self.isBackgroundNotificationLaunch { exit(0) }
            }
        }
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        hasBeenActive = true
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if Self.isBackgroundNotificationLaunch { return false }
        guard !flag else { return true }
        WindowReopener.reopenMain()
        return true
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        let valid = urls.filter { ScheduleWakeURL.matches($0) }
        guard !valid.isEmpty else { return }
        if !didFinishLaunching || (!hasBeenActive && !application.isActive) {
            Self.isBackgroundNotificationLaunch = true
            application.setActivationPolicy(.accessory)
            for window in application.windows {
                window.orderOut(nil)
            }
        }
        for url in valid {
            NotificationRouting.handleURL(url)
        }
    }

    /// 启动 AppleEvent 本身就是 URL 打开：提前识别，避免先弹主窗再隐藏。
    private static func launchEventIsURL() -> Bool {
        guard let event = NSAppleEventManager.shared().currentAppleEvent else { return false }
        return event.eventClass == AEEventClass(kInternetEventClass)
            && event.eventID == AEEventID(kAEGetURL)
    }
}

/// 把 SwiftUI 建的这扇窗悄悄登记给 `WindowReopener`。
/// SwiftUI 没有公开「拿到当前窗口」的接口，只能塞一个空视图去问它的 `window`。
struct WindowAccessor: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView(frame: .zero)
        // `makeNSView` 时还没进窗口树，等一拍再取。
        DispatchQueue.main.async { WindowReopener.attach(view.window) }
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        DispatchQueue.main.async { WindowReopener.attach(view.window) }
    }
}
