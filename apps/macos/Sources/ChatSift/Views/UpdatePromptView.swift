import AppKit
import SwiftUI

/// 更新提示窗口：独立于主窗口，所以主窗口关掉、只剩菜单栏时也能弹出来。
///
/// 用 NSWindow + NSHostingView 而不是 `.sheet` / `WindowGroup`：`openWindow` 只能在
/// 视图里调用，而这个提示是由后台定时检查触发的，没有视图可以承载它。
@MainActor
final class UpdatePromptWindowController: NSObject, NSWindowDelegate {
    static let shared = UpdatePromptWindowController()

    private var window: NSWindow?
    private weak var model: AppModel?

    func show(model: AppModel) {
        self.model = model
        if let window {
            NSApp.activate(ignoringOtherApps: true)
            window.makeKeyAndOrderFront(nil)
            return
        }
        let host = NSHostingView(rootView: UpdatePromptView().environmentObject(model))
        host.layoutSubtreeIfNeeded()
        var size = host.fittingSize
        if size.width < 1 || size.height < 1 { size = NSSize(width: 480, height: 300) }
        host.frame = NSRect(origin: .zero, size: size)

        let window = NSWindow(
            contentRect: NSRect(origin: .zero, size: size),
            styleMask: [.titled, .closable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = String(localized: "ChatSift 更新", bundle: AppLanguage.currentBundle)
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.isMovableByWindowBackground = true
        window.contentView = host
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.center()
        self.window = window
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }

    /// 由 AppModel 调用：状态先清空，再关窗，避免代理回调又绕回 `dismissUpdatePrompt`。
    func close() {
        guard let window else { return }
        self.window = nil
        window.delegate = nil
        window.close()
    }

    /// 用户点窗口红点：等价于「稍后」，把 AppModel 里的状态一起清掉。
    func windowWillClose(_ notification: Notification) {
        window = nil
        model?.dismissUpdatePrompt()
    }
}

/// 更新提示卡片：同时列出客户端与 CLI，各自给一个可直接执行的按钮。
///
/// 客户端与 CLI 共用同一份 Release，所以只查一次 GitHub；但两边装没装、是不是
/// 最新是各自算的，这里就分成两行，避免「一键更新到一半」的含糊说法。
struct UpdatePromptView: View {
    @EnvironmentObject private var model: AppModel

    private var prompt: UpdatePrompt? { model.updatePrompt }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            header
            if let prompt {
                VStack(spacing: DS.Space.sm) {
                    appRow(prompt)
                    cliRow(prompt)
                }
            }
            phase
            footer
        }
        .padding(DS.Space.xl)
        .frame(width: 480)
        .background(Color(nsColor: .windowBackgroundColor))
        .background {
            // 表单里 Esc 也要能关：走 cancelAction，不依赖 onExitCommand 的响应链。
            Button("", action: { model.dismissUpdatePrompt() })
                .keyboardShortcut(.cancelAction)
                .opacity(0)
                .frame(width: 0, height: 0)
                .accessibilityHidden(true)
        }
        .onExitCommand { model.dismissUpdatePrompt() }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            Image(systemName: "arrow.down.circle.fill")
                .font(.system(size: 26, weight: .medium))
                .foregroundStyle(.tint)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text(titleText)
                    .font(DS.Typo.display(18))
                Text("客户端和 CLI 可以各自更新，也可以只更其中一个。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
    }

    private var titleText: String {
        guard let version = prompt?.release?.version else { return String(localized: "发现新版本", bundle: AppLanguage.currentBundle) }
        return String(localized: "发现新版本 \(version)", bundle: AppLanguage.currentBundle)
    }

    // MARK: - 两行组件

    private func appRow(_ prompt: UpdatePrompt) -> some View {
        let incoming = prompt.appVersion
        return row(
            symbol: "macwindow",
            title: String(localized: "ChatSift 客户端", bundle: AppLanguage.currentBundle),
            detail: versionLine(installed: BuildInfo.shortVersion, incoming: incoming)
        ) {
            if incoming != nil {
                Button { model.updateApp() } label: {
                    Label(updateButtonTitle(prompt), systemImage: "arrow.down.circle")
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.appUpdatePhase.isBusy)
                .help(model.appUpdatePhase.isBusy ? "正在下载或准备替换" : "下载安装包、替换并自动重启")
            } else {
                freshBadge
            }
        }
    }

    private func cliRow(_ prompt: UpdatePrompt) -> some View {
        let incoming = prompt.cliVersion
        return row(
            symbol: "terminal",
            title: "sift CLI",
            detail: cliDetail(incoming)
        ) {
            if incoming != nil {
                Button { model.updateCLIFromPrompt() } label: {
                    Label("更新 CLI", systemImage: "arrow.triangle.2.circlepath")
                }
                .buttonStyle(.pressable)
                .disabled(model.appUpdatePhase.isBusy)
                .help("跳到 CLI 页跑 uv tool upgrade，日志留在那里")
            } else if model.cliVersion == nil {
                Button("去安装") { model.openCLIPageFromPrompt() }
                    .buttonStyle(.pressable)
            } else {
                freshBadge
            }
        }
    }

    private var freshBadge: some View {
        HStack(spacing: DS.Space.xs) {
            StatusDot(color: DS.StatusColor.ok)
            Text("已是最新").font(DS.Typo.caption).foregroundStyle(.secondary)
        }
    }

    private func versionLine(installed: String, incoming: String?) -> String {
        guard let incoming else { return String(localized: "已是最新（\(installed)）", bundle: AppLanguage.currentBundle) }
        return "\(installed) → \(incoming)"
    }

    private func cliDetail(_ incoming: String?) -> String {
        guard let cli = model.cliVersion else { return String(localized: "未安装 sift，装好后再判断要不要更新", bundle: AppLanguage.currentBundle) }
        return versionLine(installed: cli, incoming: incoming)
    }

    private func updateButtonTitle(_ prompt: UpdatePrompt) -> String {
        if model.appUpdatePhase.isBusy { return String(localized: "更新中…", bundle: AppLanguage.currentBundle) }
        if prompt.release?.dmgURL == nil { return String(localized: "打开下载页", bundle: AppLanguage.currentBundle) }
        if !AppUpdater.canReplaceInPlace() { return String(localized: "打开下载页", bundle: AppLanguage.currentBundle) }
        return String(localized: "一键更新", bundle: AppLanguage.currentBundle)
    }

    private func row<Trailing: View>(
        symbol: String,
        title: String,
        detail: String,
        @ViewBuilder trailing: () -> Trailing
    ) -> some View {
        HStack(spacing: DS.Space.md) {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(.secondary)
                .frame(width: 22)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                Text(title).font(DS.Typo.rowTitle)
                Text(detail)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: DS.Space.sm)
            trailing()
        }
        .padding(DS.Space.md)
        .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: DS.Radius.control))
    }

    // MARK: - 进度与底部

    @ViewBuilder
    private var phase: some View {
        switch model.appUpdatePhase {
        case .idle:
            EmptyView()
        case .downloading:
            HStack(spacing: DS.Space.sm) {
                ProgressView().controlSize(.small)
                Text("正在下载安装包，完成后会自动退出并重启。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        case .preparing:
            HStack(spacing: DS.Space.sm) {
                ProgressView().controlSize(.small)
                Text("安装包已就绪，正在准备替换，稍后自动重启。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
        case let .failed(reason):
            Label(reason, systemImage: "exclamationmark.triangle.fill")
                .font(DS.Typo.caption)
                .foregroundStyle(DS.StatusColor.warn)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var footer: some View {
        HStack(spacing: DS.Space.sm) {
            Button("更新说明") { model.openReleaseNotes() }
                .buttonStyle(.pressable)
                .disabled(prompt?.release?.pageURL == nil)
                .help("在浏览器打开 Release 页面")
            Spacer(minLength: 0)
            Button("跳过这个版本") { model.skipUpdateVersion() }
                .buttonStyle(.pressable)
                .disabled(model.appUpdatePhase.isBusy)
                .help("以后不再提醒这个版本，可在设置里手动检查")
            Button("稍后") { model.dismissUpdatePrompt() }
                .buttonStyle(.pressable)
                .disabled(model.appUpdatePhase.isBusy)
        }
    }
}
