import AppKit

/// 盖在侧边栏分隔条上的拖动把手。
///
/// 直接用 `NSSplitView` 自己的分隔条拖到底时，系统会把侧边栏整列折叠掉
/// （图标被「收回」），而且这个折叠由 `NSSplitViewItem.canCollapse` 控制，
/// SwiftUI 每次更新列宽都会把它改回 true，拦不住。这里用一层很薄的
/// AppKit 视图盖住分隔条，自己处理拖动：位置自己算、最小 80 自己卡，
/// 系统那套折叠逻辑就完全用不上了。
@MainActor
final class SidebarDividerHandle: NSView {
    static let shared = SidebarDividerHandle(frame: .zero)

    /// 松手时回调（交给 RootView 决定要不要收拢到图标列宽度）。
    var onDragEnd: (() -> Void)?

    private weak var split: NSSplitView?
    private var resizeObserver: NSObjectProtocol?
    /// 把手离分隔线的左右余量：左边少一点，别挡住侧边栏里的滚动条。
    private static let leadingReach: CGFloat = 2
    private static let trailingReach: CGFloat = 6

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        autoresizingMask = [.height]
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    static func installIfNeeded(onDragEnd: @escaping () -> Void) {
        shared.onDragEnd = onDragEnd
        guard let split = SidebarSplit.splitView() else { return }
        shared.attach(to: split)
    }

    private func attach(to split: NSSplitView) {
        guard let parent = split.superview else { return }
        if self.split !== split || superview !== parent {
            resizeObserver.map(NotificationCenter.default.removeObserver)
            self.split = split
            removeFromSuperview()
            parent.addSubview(self, positioned: .above, relativeTo: nil)
            resizeObserver = NotificationCenter.default.addObserver(
                forName: NSSplitView.didResizeSubviewsNotification,
                object: split,
                queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.reposition() }
            }
        }
        reposition()
    }

    func reposition() {
        guard let split, superview != nil else { return }
        let width = split.arrangedSubviews.first?.frame.width ?? 0
        let newFrame = NSRect(
            x: split.frame.minX + width - Self.leadingReach,
            y: split.frame.minY,
            width: Self.leadingReach + Self.trailingReach,
            height: split.frame.height
        )
        if frame != newFrame { frame = newFrame }
        window?.invalidateCursorRects(for: self)
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .resizeLeftRight)
    }

    override func mouseDown(with event: NSEvent) {
        guard let split, let window else { return }
        let startWidth = split.arrangedSubviews.first?.frame.width ?? 0
        guard startWidth > 1 else { return }
        let startX = event.locationInWindow.x
        var dragged = false

        while let next = window.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            if next.type == .leftMouseUp { break }
            dragged = true
            let dx = next.locationInWindow.x - startX
            let width = min(
                SidebarLimits.maxWidth,
                max(SidebarLimits.minWidth, startWidth + dx)
            )
            split.setPosition(width, ofDividerAt: 0)
            split.adjustSubviews()
            reposition()
            // 让 SwiftUI 的布局 / preference 跟上这一帧，两态才能在手还在拖的时候切换。
            RunLoop.main.run(until: Date().addingTimeInterval(0.004))
        }

        if dragged { onDragEnd?() }
    }
}
