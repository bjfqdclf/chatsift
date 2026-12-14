import AppKit
import Testing

@testable import ChatSift

/// 只是名字里带 `TitlebarBackgroundView`，让 `TitlebarAligner` 的类名匹配能认出来。
private final class TestTitlebarBackgroundView: NSView {}
/// 同上，对应系统放的标题栏容器。
private final class NSTitlebarContainerView: NSView {}

@Suite("标题栏对齐")
@MainActor
struct TitlebarAlignerTests {
    private func makeWindow() -> NSWindow {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 400, height: 300),
            styleMask: [.titled, .closable],
            backing: .buffered,
            defer: false
        )
        window.isReleasedWhenClosed = false
        return window
    }

    @Test func pushesDetailTitlebarBackgroundToSidebarEdge() {
        let window = makeWindow()
        defer {
            TitlebarAligner.detach()
            window.close()
        }
        guard let root = window.contentView?.superview else {
            Issue.record("窗口没有 theme frame")
            return
        }
        let sidebar = TestTitlebarBackgroundView(frame: NSRect(x: 0, y: 200, width: 204, height: 52))
        let detail = TestTitlebarBackgroundView(frame: NSRect(x: 202, y: 200, width: 198, height: 52))
        root.addSubview(sidebar)
        root.addSubview(detail)
        defer {
            sidebar.removeFromSuperview()
            detail.removeFromSuperview()
        }
        TitlebarAligner.attach(to: window)

        // 侧边栏 204，详情的标题栏背景从 202 推到 204，右边缘不动。
        #expect(detail.frame.minX == 204)
        #expect(detail.frame.width == 196)
        #expect(detail.frame.maxX == 400)
        #expect(sidebar.frame.width == 204)
    }

    @Test func movesTitlebarSeparatorLayerWithDetailEdge() {
        let window = makeWindow()
        defer {
            TitlebarAligner.detach()
            window.close()
        }
        guard let root = window.contentView?.superview else {
            Issue.record("窗口没有 theme frame")
            return
        }
        let container = NSTitlebarContainerView(frame: root.bounds)
        let titlebar = NSView(frame: container.bounds)
        container.addSubview(titlebar)
        container.wantsLayer = true
        root.addSubview(container)
        let separator = CALayer()
        separator.bounds = CGRect(x: 0, y: 0, width: 198, height: 1)
        separator.position = CGPoint(x: 202 + 99, y: -0.5)
        separator.contents = NSImage(size: NSSize(width: 1, height: 1))
        container.layer?.addSublayer(separator)
        let sidebar = TestTitlebarBackgroundView(frame: NSRect(x: 0, y: 200, width: 204, height: 52))
        let detail = TestTitlebarBackgroundView(frame: NSRect(x: 202, y: 200, width: 198, height: 52))
        titlebar.addSubview(sidebar)
        titlebar.addSubview(detail)
        defer {
            container.removeFromSuperview()
        }

        TitlebarAligner.attach(to: window)

        // 竖线在 204，底部横线也得从 204 起，不能多出 2pt 线头。
        #expect(detail.frame.minX == 204)
        #expect(separator.frame.minX == 204)
        #expect(separator.frame.width == 196)
    }

    @Test func expandsDetailTitlebarToWindowEdgeWhenSidebarCollapsed() {
        let window = makeWindow()
        defer {
            TitlebarAligner.detach()
            window.close()
        }
        guard let root = window.contentView?.superview else {
            Issue.record("窗口没有 theme frame")
            return
        }
        let sidebar = TestTitlebarBackgroundView(frame: NSRect(x: 0, y: 200, width: 2, height: 52))
        let detail = TestTitlebarBackgroundView(frame: NSRect(x: 2, y: 200, width: 398, height: 52))
        root.addSubview(sidebar)
        root.addSubview(detail)
        defer {
            sidebar.removeFromSuperview()
            detail.removeFromSuperview()
        }

        TitlebarAligner.attach(to: window)

        // 收起后不再留 2pt 缝，详情标题栏铺满整个窗口。
        #expect(detail.frame.minX == 0)
        #expect(detail.frame.width == 400)
    }

    @Test func leavesAlignedViewsAlone() {
        let window = makeWindow()
        defer {
            TitlebarAligner.detach()
            window.close()
        }
        guard let root = window.contentView?.superview else {
            Issue.record("窗口没有 theme frame")
            return
        }
        let sidebar = TestTitlebarBackgroundView(frame: NSRect(x: 0, y: 200, width: 204, height: 52))
        let detail = TestTitlebarBackgroundView(frame: NSRect(x: 204, y: 200, width: 196, height: 52))
        root.addSubview(sidebar)
        root.addSubview(detail)
        defer {
            sidebar.removeFromSuperview()
            detail.removeFromSuperview()
        }

        TitlebarAligner.attach(to: window)

        #expect(detail.frame.minX == 204)
        #expect(detail.frame.width == 196)
    }
}
