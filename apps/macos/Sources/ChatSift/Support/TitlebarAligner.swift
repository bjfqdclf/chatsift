import AppKit

/// 修 macOS 27 SwiftUI `NavigationSplitView` 标题栏里多出来的 2pt 台阶。
///
/// 系统生成的详情标题栏背景（`NSTitlebarBackgroundView`）左边缘比侧边栏列宽
/// 少 2pt（侧边栏 204，标题栏背景 202），会压住侧边栏最后 2pt；标题栏那段竖线
/// 就比内容区的分隔线偏左，深色下看得很明显。
///
/// 这里保留系统标题栏材质，只用 AppKit 把详情背景的左边缘推到侧边栏右边缘，
/// 和内容区竖线对齐；标题栏底部那条 1pt 横线是容器图层里的独立 CALayer，
/// 系统同样按 202 画，会对齐出 2pt「线头」，也一并推过去。窗口缩放、外观切换、
/// 侧边栏拖动 / 折叠后系统会把它改回去，所以监听相关变化再补一次。
@MainActor
enum TitlebarAligner {
    private static weak var window: NSWindow?
    private static var windowTokens: [NSObjectProtocol] = []
    private static var observations: [NSKeyValueObservation] = []
    private static weak var sidebarBackground: NSView?
    private static weak var detailBackground: NSView?
    private static var viewTokens: [NSObjectProtocol] = []
    private static weak var separatorLayer: CALayer?
    private static var separatorObservations: [NSKeyValueObservation] = []
    private static var isAdjusting = false
    private static var retryWorkItem: DispatchWorkItem?
    private static var retryAttempts = 0

    /// `WindowAccessor` 登记主窗口时调用。
    static func attach(to window: NSWindow) {
        guard self.window !== window else {
            align(window)
            return
        }
        detach()
        self.window = window
        align(window)
        // 切换深色 / 浅色外观时系统会重画标题栏，把横线改回 202。
        let alignAfterAppearanceChange: () -> Void = { [weak window] in
            MainActor.assumeIsolated {
                guard let window else { return }
                align(window)
                // 系统可能在同一次外观更新里稍晚再重画一次，下一拍补查。
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        align(window)
                    }
                }
            }
        }
        observations.append(window.observe(\.effectiveAppearance) { _, _ in
            alignAfterAppearanceChange()
        })
        observations.append(window.observe(\.appearance) { _, _ in
            alignAfterAppearanceChange()
        })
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
        observations.forEach { $0.invalidate() }
        observations.removeAll()
        viewTokens.forEach(center.removeObserver)
        viewTokens.removeAll()
        separatorObservations.forEach { $0.invalidate() }
        separatorObservations.removeAll()
        separatorLayer = nil
        retryWorkItem?.cancel()
        retryWorkItem = nil
        retryAttempts = 0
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
        // 侧边栏收起后系统会在左边留一块 0~2pt 的隐藏条，这时详情标题栏
        // 从窗口最左（0）铺满到右缘，跟图标列的左边缘一致。
        let targetX: CGFloat = sidebarRect.width <= 4 ? 0 : sidebarRect.maxX
        var detailFrame = detail.frame
        let delta = targetX - detailFrame.minX

        isAdjusting = true
        if abs(delta) > 0.01 {
            detailFrame.origin.x += delta
            detailFrame.size.width -= delta
            detail.frame = detailFrame
        }
        let found = alignSeparator(in: detail, targetX: targetX)
        isAdjusting = false

        if found {
            retryAttempts = 0
        } else if retryAttempts < 20 {
            // 首次登记时标题栏和它底部的横线可能还没建出来，稍后补查。
            retryWorkItem?.cancel()
            let work = DispatchWorkItem { [weak window] in
                MainActor.assumeIsolated {
                    guard let window, self.window === window else { return }
                    retryAttempts += 1
                    align(window)
                }
            }
            retryWorkItem = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.05, execute: work)
        }
    }

    /// 详情标题栏底部横线所在的 CALayer，对齐后返回 true（没找到 / 还没建好返回 false）。
    private static func alignSeparator(in detail: NSView, targetX: CGFloat) -> Bool {
        var ancestor = detail.superview
        while let view = ancestor,
              !String(describing: type(of: view)).contains("NSTitlebarContainerView") {
            ancestor = view.superview
        }
        guard let containerLayer = ancestor?.layer else { return false }
        for layer in containerLayer.sublayers ?? [] {
            // 只认容器图层里那条 1pt 高、有内容、没隐藏的横向分隔线。
            guard String(describing: type(of: layer)) == "CALayer",
                  !layer.isHidden,
                  layer.contents != nil,
                  layer.bounds.height > 0, layer.bounds.height <= 2,
                  layer.bounds.width > 0.5 else { continue }
            if separatorLayer !== layer {
                watchSeparator(layer)
            }
            let containerWidth = containerLayer.bounds.width
            let newWidth = containerWidth - targetX
            guard newWidth > 0.5 else { return false }
            let frame = layer.frame
            guard abs(frame.minX - targetX) > 0.01 || abs(frame.width - newWidth) > 0.01 else { return true }
            // 系统是分两步改 position / bounds 的，中间态不重要，统一推到
            // 「左边缘贴侧边栏、右边缘贴窗口右缘」，重复触发也会收敛到同一结果。
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            var newFrame = frame
            newFrame.origin.x = targetX
            newFrame.size.width = newWidth
            layer.frame = newFrame
            CATransaction.commit()
            return true
        }
        return false
    }

    /// 系统重画（缩放、外观切换等）会把横线改回 202；盯住图层几何变化自动补回。
    private static func watchSeparator(_ layer: CALayer) {
        separatorObservations.forEach { $0.invalidate() }
        separatorObservations.removeAll()
        separatorLayer = layer
        let recheck: () -> Void = { [weak window] in
            // 等系统把这一轮 position / bounds 都写完，再统一对齐。
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let window else { return }
                    align(window)
                }
            }
        }
        for observation in [
            layer.observe(\.position) { _, _ in recheck() },
            layer.observe(\.bounds) { _, _ in recheck() },
        ] {
            separatorObservations.append(observation)
        }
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
