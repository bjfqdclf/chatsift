import AppKit
import Testing

@testable import ChatSift

/// 只是名字里带 `TitlebarBackgroundView`，让 `TitlebarAligner` 的类名匹配能认出来。
private final class TestTitlebarBackgroundView: NSView {}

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
