import AppKit

/// 修 macOS 27 SwiftUI `NavigationSplitView` 标题栏里多出来的 2pt 台阶。
///
/// 系统生成的详情标题栏背景（`NSTitlebarBackgroundView`）左边缘比侧边栏列宽
/// 少 2pt（侧边栏 204，标题栏背景 202），会压住侧边栏最后 2pt；标题栏那段竖线
/// 就比内容区的分隔线偏左，深色下看得很明显。
///
/// 这里保留系统标题栏材质，只用 AppKit 把详情背景的左边缘推到侧边栏右边缘，
/// 和内容区竖线对齐；窗口缩放、侧边栏拖动 / 折叠后系统会把它改回 202，
/// 所以监听 frame 变化再补一次。
@MainActor
enum TitlebarAligner {
    private static weak var window: NSWindow?
    private static var windowTokens: [NSObjectProtocol] = []
    private static weak var sidebarBackground: NSView?
    private static weak var detailBackground: NSView?
    private static var viewTokens: [NSObjectProtocol] = []
    private static var isAdjusting = false

    /// `WindowAccessor` 登记主窗口时调用。
    static func attach(to window: NSWindow) {
        guard self.window !== window else {
            align(window)
            return
        }
        detach()
        self.window = window
        align(window)
        let center = NotificationCenter.default
        // 缩放 / 全屏切换后系统的布局会覆盖尺寸，重新对齐。
        let names: [Notification.Name] = [
            NSWindow.didResizeNotification,
            NSWindow.didEndLiveResizeNotification,
            NSWindow.didEnterFullScreenNotification,
            NSWindow.didExitFullScreenNotification,
            NSWindow.didChangeScreenNotification,
        ]
        for name in names {
            windowTokens.append(center.addObserver(forName: name, object: window, queue: .main) { [weak window] _ in
                MainActor.assumeIsolated {
                    guard let window else { return }
                    align(window)
                }
            })
        }
        // 窗口刚建出来时标题栏可能还没进视图树，下一拍再找一次。
        DispatchQueue.main.async { [weak window] in
            guard let window else { return }
            MainActor.assumeIsolated { align(window) }
        }
    }

    static func detach() {
        let center = NotificationCenter.default
        windowTokens.forEach(center.removeObserver)
        windowTokens.removeAll()
        viewTokens.forEach(center.removeObserver)
        viewTokens.removeAll()
        sidebarBackground = nil
        detailBackground = nil
        window = nil
        isAdjusting = false
    }

    private static func align(_ window: NSWindow) {
        guard !isAdjusting else { return }
        if sidebarBackground?.window !== window || detailBackground?.window !== window {
            discover(in: window)
        }
        guard let sidebar = sidebarBackground, let detail = detailBackground,
              sidebar !== detail, sidebar.window === window, detail.window === window,
              let superview = detail.superview else { return }
        // 统一换算到详情背景所在父视图（NSTitlebarView）的坐标系再比。
        let sidebarRect = superview.convert(sidebar.bounds, from: sidebar)
        // 侧边栏折叠后宽度为 0，详情标题栏从窗口最左（0）开始即可。
        let targetX = sidebarRect.width > 0.5 ? sidebarRect.maxX : max(0, sidebarRect.minX)
        var frame = detail.frame
        let delta = targetX - frame.minX
        guard abs(delta) > 0.01 else { return }

        isAdjusting = true
        defer { isAdjusting = false }
        frame.origin.x += delta
        frame.size.width -= delta
        detail.frame = frame
    }

    /// 找到标题栏里的两块背景视图（侧边栏 / 详情），并盯住它们的 frame 变化。
    private static func discover(in window: NSWindow) {
        let center = NotificationCenter.default
        viewTokens.forEach(center.removeObserver)
        viewTokens.removeAll()
        guard let root = window.contentView?.superview ?? window.contentView else {
            sidebarBackground = nil
            detailBackground = nil
            return
        }
        var found: [NSView] = []
        func walk(_ view: NSView) {
            if String(describing: type(of: view)).contains("TitlebarBackgroundView") {
                found.append(view)
            }
            for sub in view.subviews { walk(sub) }
        }
        walk(root)
        // 可能混着系统自己的整宽背景：挑「左边缘贴着侧边栏右边缘」的那一对
        // （系统默认差 2pt，对齐后差 0），而不是简单取最左边 / 最右边。
        let rects = found.map { ($0, $0.convert($0.bounds, to: nil)) }
        let lefts = rects.filter { $0.1.minX <= 0.5 && $0.1.width > 0.5 }
        let rights = rects.filter { $0.1.minX > 0.5 }
        var bestGap = CGFloat.greatestFiniteMagnitude
        sidebarBackground = nil
        detailBackground = nil
        for left in lefts {
            for right in rights where left.0 !== right.0 {
                let gap = abs(right.1.minX - left.1.maxX)
                if gap < bestGap {
                    bestGap = gap
                    sidebarBackground = left.0
                    detailBackground = right.0
                }
            }
        }

        for view in [sidebarBackground, detailBackground].compactMap({ $0 }) {
            view.postsFrameChangedNotifications = true
            viewTokens.append(center.addObserver(
                forName: NSView.frameDidChangeNotification, object: view, queue: .main
            ) { [weak window] _ in
                MainActor.assumeIsolated {
                    guard let window else { return }
                    align(window)
                }
            })
        }
    }
}
