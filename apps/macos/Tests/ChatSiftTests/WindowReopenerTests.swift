import AppKit
import Testing

@testable import ChatSift

/// 关掉 / 隐藏主窗口后点 Dock 图标，要能把窗口找回来。
/// 这里只测「找回来」的决策：窗口还在就拿回前台，窗口没了才让 SwiftUI 重建。
@Suite("主窗口找回")
@MainActor
struct WindowReopenerTests {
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

    @Test func bringsHiddenWindowBackWithoutRebuilding() {
        let window = makeWindow()
        var rebuilt = false
        WindowReopener.mainWindow = window
        WindowReopener.openMain = { rebuilt = true }
        defer {
            WindowReopener.mainWindow = nil
            WindowReopener.openMain = nil
            window.close()
        }

        window.orderFront(nil)
        window.orderOut(nil)
        #expect(!window.isVisible)

        WindowReopener.reopenMain()
        #expect(window.isVisible)
        // 窗口还在，就不该再开一扇。
        #expect(!rebuilt)
    }

    @Test func attachRegistersWindowAndKeepsTitlebarMaterial() {
        let window = makeWindow()
        defer {
            TitlebarAligner.detach()
            WindowReopener.mainWindow = nil
            window.close()
        }
        #expect(!window.titlebarAppearsTransparent)

        WindowReopener.attach(window)
        #expect(WindowReopener.mainWindow === window)
        // 不再靠「标题栏透明」遮掉错位，材质保留。
        #expect(!window.titlebarAppearsTransparent)
    }

    @Test func repeatedReopenDoesNotCreateAdditionalWindow() {
        let window = makeWindow()
        var rebuilds = 0
        WindowReopener.mainWindow = window
        WindowReopener.openMain = { rebuilds += 1 }
        defer {
            WindowReopener.mainWindow = nil
            WindowReopener.openMain = nil
            window.close()
        }

        window.orderFront(nil)
        window.orderOut(nil)
        WindowReopener.reopenMain()
        WindowReopener.reopenMain()

        #expect(window.isVisible)
        #expect(rebuilds == 0)
        #expect(WindowReopener.mainWindow === window)
    }

    @Test func lateAttachDoesNotReplaceVisibleMainWindow() {
        let first = makeWindow()
        let second = makeWindow()
        defer {
            TitlebarAligner.detach()
            WindowReopener.mainWindow = nil
            first.close()
            second.close()
        }
        first.orderFront(nil)
        second.orderFront(nil)

        WindowReopener.attach(first)
        WindowReopener.attach(second)

        #expect(WindowReopener.mainWindow === first)
    }

    @Test func asksSwiftUIToRebuildWhenWindowIsGone() {
        var rebuilt = false
        WindowReopener.mainWindow = nil
        WindowReopener.openMain = { rebuilt = true }
        defer { WindowReopener.openMain = nil }

        WindowReopener.reopenMain()
        #expect(rebuilt)
    }
}
