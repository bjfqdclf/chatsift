import AppKit
import SwiftUI

/// 手动检查更新的「已是最新 / 无法判断」提示。
///
/// 系统 `NSAlert` 的图标和文字是左上角对齐的，没法居中；这里用无边框面板
/// 自己画一张居中的卡片，内容只有一句话 + 一个「好」，行为仍是同步模态。
@MainActor
enum UpdateNotice {
    static func present(title: String, informative: String? = nil) {
        let view = UpdateNoticeView(title: title, informative: informative) {
            NSApp.stopModal(withCode: .OK)
        }
        let host = NSHostingView(rootView: view)
        host.layoutSubtreeIfNeeded()
        var size = host.fittingSize
        if size.width < 1 || size.height < 1 { size = NSSize(width: 300, height: 220) }
        host.frame = NSRect(origin: .zero, size: size)

        let panel = NoticePanel(
            contentRect: NSRect(origin: .zero, size: size),
            styleMask: [.borderless, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isMovableByWindowBackground = true
        panel.level = .modalPanel
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.contentView = host

        NSApp.activate(ignoringOtherApps: true)
        panel.center()
        panel.makeKeyAndOrderFront(nil)
        NSApp.runModal(for: panel)
        panel.orderOut(nil)
        panel.contentView = nil
    }
}

private final class NoticePanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

private struct UpdateNoticeView: View {
    let title: String
    let informative: String?
    let onDismiss: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            BrandBadge(size: 64)
                .accessibilityHidden(true)
                .padding(.bottom, 18)

            Text(title)
                .font(.system(size: 15, weight: .semibold))
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)

            if let informative, !informative.isEmpty {
                Text(informative)
                    .font(.system(size: 13))
                    .foregroundStyle(.primary.opacity(0.88))
                    .multilineTextAlignment(.center)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
            }

            Button {
                onDismiss()
            } label: {
                Text("好")
                    .font(.system(size: 13, weight: .semibold))
                    .frame(maxWidth: .infinity, minHeight: 20)
            }
            .buttonStyle(.pressableProminent)
            .keyboardShortcut(.defaultAction)
            .padding(.top, 20)
        }
        .padding(.horizontal, 24)
        .padding(.top, 24)
        .padding(.bottom, 20)
        .frame(width: 300)
        .background {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(.regularMaterial)
        }
        .overlay {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(Color.primary.opacity(0.1), lineWidth: 0.5)
        }
        .background {
            Button("", action: { NSApp.stopModal(withCode: .cancel) })
                .keyboardShortcut(.cancelAction)
                .opacity(0)
                .frame(width: 0, height: 0)
                .accessibilityHidden(true)
        }
        .onExitCommand { NSApp.stopModal(withCode: .cancel) }
    }
}
