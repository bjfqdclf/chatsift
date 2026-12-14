import AppKit

/// 分隔条能拖到的宽度范围（`RootView` 和拖动把手共用）。
enum SidebarLimits {
    static let minWidth: CGFloat = 80
    static let maxWidth: CGFloat = 260
}

/// 直接操作 `NavigationSplitView` 内部那层 `NSSplitView`，把侧边栏宽度
/// 一步步推到目标值。
///
/// 只改 `navigationSplitViewColumnWidth` 的 `ideal` 推不动列宽（用户拖过
/// 分隔条之后 SwiftUI 就记住宽度了），锁 `min = ideal = max` 又会让分隔条
/// 拖不动。所以按钮切换走这里：每 1/60 秒推一次分隔条位置，每一帧都把
/// 当前宽度回调出去，让 SwiftUI 的「图标列 / 图标 + 标题」状态跟着宽度走，
/// 两边的动画才对得上。
@MainActor
enum SidebarSplit {
    private static var token = 0
    private static weak var cachedSplit: NSSplitView?

    static func animate(
        to target: CGFloat,
        step: @escaping (CGFloat) -> Void,
        completion: @escaping (CGFloat) -> Void
    ) {
        guard let split = splitView() else {
            completion(target)
            return
        }
        let start = split.arrangedSubviews.first?.frame.width ?? target
        guard abs(start - target) > 0.5 else {
            apply(target, to: split)
            completion(start)
            return
        }

        token += 1
        let current = token
        let duration: Double = 0.3
        let beganAt = CACurrentMediaTime()

        func tick() {
            // 被新一次切换顶掉就收手，免得两段动画轮流推分隔条。
            guard current == token else { return }
            let progress = min(1, (CACurrentMediaTime() - beganAt) / duration)
            let width = start + (target - start) * springEase(progress)
            apply(width, to: split)
            step(width)
            if progress < 1 {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.0 / 60.0) {
                    MainActor.assumeIsolated { tick() }
                }
            } else {
                apply(target, to: split)
                completion(target)
            }
        }
        tick()
    }

    /// 轻微回弹的缓动：收尾时越过目标再回来，看起来像弹簧。
    private static func springEase(_ t: Double) -> Double {
        let c1 = 1.15
        let c3 = c1 + 1
        let p = t - 1
        return 1 + c3 * p * p * p + c1 * p * p
    }

    private static func apply(_ width: CGFloat, to split: NSSplitView) {
        split.setPosition(width, ofDividerAt: 0)
        split.adjustSubviews()
    }

    static func splitView() -> NSSplitView? {
        if let cachedSplit, cachedSplit.window != nil { return cachedSplit }
        guard let window = WindowReopener.mainWindow, let root = window.contentView else { return nil }
        cachedSplit = find(in: root)
        return cachedSplit
    }

    private static func find(in view: NSView) -> NSSplitView? {
        if let split = view as? NSSplitView, split.isVertical, split.arrangedSubviews.count >= 2 {
            return split
        }
        for sub in view.subviews {
            if let found = find(in: sub) { return found }
        }
        return nil
    }
}
