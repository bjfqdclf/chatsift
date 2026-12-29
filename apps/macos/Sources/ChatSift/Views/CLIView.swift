import AppKit
import SwiftUI

/// CLI 管理页：看清 sift 装在哪、什么版本，并直接安装 / 更新 / 卸载。
///
/// 所有动作都交给 `uv tool`，app 不碰包目录：uv 会自己写
/// `~/.local/share/uv/tools/chatsift` 并在 `~/.local/bin` 建软链。
struct CLIView: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirmUninstall = false
    @State private var advanced = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                header
                if !model.cliInstalled { missingCLI }
                if model.uvURL == nil { missingUV }
                status
                actions
                source
                console
                notes
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: DS.Layout.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
        .onAppear {
            model.refreshCLI()
            if model.updateCheck == .idle { model.checkForUpdates() }
        }
        .onChange(of: model.cliVersion) { _, _ in
            if model.updateCheck == .idle { model.checkForUpdates() }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            if !model.isCLIRunning { model.refreshCLI() }
        }
    }

    // MARK: - 头部

    private var header: some View {
        HStack(spacing: DS.Space.lg) {
            Image(systemName: "terminal")
                .font(.system(size: 23, weight: .medium))
                .foregroundStyle(.tint)
                .frame(width: 48, height: 48)
                .background(Color.accentColor.opacity(0.13), in: RoundedRectangle(cornerRadius: DS.Radius.well))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("sift CLI").font(DS.Typo.display(22))
                Text("ChatSift 的所有能力都在 sift 命令里，客户端只是它的界面。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if model.isCLIRunning {
                ProgressView().controlSize(.small)
            }
            if model.cliInstalled {
                Button { model.section = .integrations } label: {
                    Label("Agent 集成", systemImage: "puzzlepiece.extension")
                }
                .buttonStyle(.pressable)
                .help("配置 Hook、Skill 与 MCP")
            }
            Button { model.refreshCLI() } label: {
                Label("重新检测", systemImage: "arrow.clockwise")
            }
            .buttonStyle(.pressable)
            .disabled(model.isCLIRunning)
            .help("重新查找 sift 与 uv")
        }
        .cardSurface()
    }

    // MARK: - 缺失提示

    private var missingCLI: some View {
        HStack(alignment: .top, spacing: DS.Space.md) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 20))
                .foregroundStyle(DS.StatusColor.warn)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("未检测到 sift CLI").font(DS.Typo.rowTitle)
                Text("总览、总结、体检、图谱都要靠它。装一次就能一直用，之后可以在这里更新。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: DS.Space.sm)
            Button { model.installCLI() } label: {
                Label("一键安装", systemImage: "arrow.down.circle")
            }
            .buttonStyle(.pressableProminent)
            .disabled(!canInstall)
            .help(model.uvURL == nil ? "先装好 uv 才能安装 sift" : "运行 uv tool install")
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: DS.Radius.card))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.card)
                .strokeBorder(DS.StatusColor.warn.opacity(0.28))
        }
    }

    private var missingUV: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                Label("没有找到 uv", systemImage: "shippingbox")
                    .font(DS.Typo.sectionTitle)
                    .foregroundStyle(DS.StatusColor.warn)
                Spacer()
                Button { model.openUVDocs() } label: {
                    Label("安装文档", systemImage: "arrow.up.right.square")
                }
                .buttonStyle(.pressable)
            }
            Text("sift 用 uv 安装和管理。装好 uv 后回到这里点「重新检测」即可。")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            HStack(spacing: DS.Space.sm) {
                Text(verbatim: "$ " + CLIManager.homebrewCommand)
                    .font(DS.Typo.mono)
                    .textSelection(.enabled)
                CopyButton(help: String(localized: "复制 brew 命令", bundle: AppLanguage.currentBundle)) {
                    model.copyToPasteboard(CLIManager.homebrewCommand)
                }
                Spacer()
            }
            .padding(DS.Space.sm)
            .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: DS.Radius.control))
            Text("没有 Homebrew 时，也可以用官方脚本：curl -LsSf https://astral.sh/uv/install.sh | sh")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
                .textSelection(.enabled)
        }
        .cardSurface()
    }

    // MARK: - 当前状态

    private var status: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                CardHeader(String(localized: "当前状态", bundle: AppLanguage.currentBundle), symbol: "info.circle")
                StatusDot(color: model.cliInstalled ? DS.StatusColor.ok : DS.StatusColor.warn)
                Text(model.cliInstalled ? "已安装" : "未安装")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
            VStack(spacing: DS.Space.sm) {
                row("可执行文件") {
                    StatusDot(color: model.binaryURL == nil ? DS.StatusColor.fail : DS.StatusColor.ok)
                    path(model.binaryURL?.path ?? String(localized: "未找到 sift", bundle: AppLanguage.currentBundle))
                    if model.binaryURL != nil {
                        Button("显示") { model.revealInFinder(model.binaryURL) }
                            .buttonStyle(.pressable)
                            .help("在 Finder 中显示")
                    }
                }
                row("CLI 版本") {
                    Text(model.cliVersion ?? (model.binaryURL == nil ? "—" : String(localized: "读取中…", bundle: AppLanguage.currentBundle)))
                        .font(DS.Typo.mono)
                        .foregroundStyle(model.cliVersion == nil ? .secondary : .primary)
                        .textSelection(.enabled)
                    updateBadge
                    Spacer(minLength: 0)
                }
                row("uv") {
                    if let uv = model.uvURL {
                        Text(uv.path).font(DS.Typo.mono).foregroundStyle(.secondary)
                            .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                            .help(uv.path)
                        if let version = model.uvVersion {
                            Text(version).font(DS.Typo.mono).foregroundStyle(.secondary).monospacedDigit()
                        }
                        Spacer(minLength: 0)
                    } else {
                        Text("未找到").font(DS.Typo.mono).foregroundStyle(DS.StatusColor.warn)
                        Spacer(minLength: 0)
                        Button("选择 uv…", action: pickUV).buttonStyle(.pressable)
                    }
                }
                if let tool = model.toolVersion {
                    row("uv tool 记录") {
                        Text(tool).font(DS.Typo.mono).textSelection(.enabled)
                        if model.cliVersionDiverged {
                            Text("与 CLI 版本不一致")
                                .font(DS.Typo.caption)
                                .foregroundStyle(DS.StatusColor.warn)
                                .help("uv 记的是包版本，CLI 版本是 sift --version 报的。两者不一致通常说明装了一半（点「重新安装」），或当前选中的 sift 不是 uv 装的那一个。")
                        }
                        Spacer(minLength: 0)
                        Text("uv tool list 里的 chatsift").font(DS.Typo.caption).foregroundStyle(.tertiary)
                    }
                }
            }
        }
        .cardSurface()
    }

    /// 「是不是最新版」只看 GitHub 最新 Release，不跟客户端版本比：
    /// 客户端和 CLI 可以各自发版，客户端 2.0.0 配 CLI 1.1.1 也可能正好是最新。
    @ViewBuilder
    private var updateBadge: some View {
        if model.cliVersion == nil {
            EmptyView()
        } else {
            switch model.updateCheck {
            case .idle:
                Button("检查更新") { model.checkForUpdates() }
                    .buttonStyle(.pressable)
                    .help("向 GitHub 查最新 Release，需要联网")
            case .checking:
                ProgressView().controlSize(.small)
                Text("检查中…").font(DS.Typo.caption).foregroundStyle(.secondary)
            case let .upToDate(latest):
                StatusDot(color: DS.StatusColor.ok)
                Text("已是最新（\(latest)）")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            case let .outdated(latest):
                StatusDot(color: DS.StatusColor.warn)
                Text("可更新到 \(latest)")
                    .font(DS.Typo.caption)
                    .foregroundStyle(DS.StatusColor.warn)
                Button("更新") { model.updateCLI() }
                    .buttonStyle(.pressable)
                    .disabled(!canInstall)
            case let .failed(reason):
                Text("未能检查更新")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .help(reason)
                Button("重试") { model.checkForUpdates() }
                    .buttonStyle(.pressable)
            }
        }
    }

    // MARK: - 动作
    private var actions: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                CardHeader(String(localized: "安装与更新", bundle: AppLanguage.currentBundle), symbol: "shippingbox")
                if let action = model.cliAction {
                    Text("正在\(action.title)…")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                } else if let note = model.cliNote {
                    StatusDot(color: color(for: note.level))
                    Text(note.text)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            HStack(spacing: DS.Space.sm) {
                if model.cliInstalled {
                    Button { model.updateCLI() } label: {
                        Label("更新", systemImage: "arrow.triangle.2.circlepath")
                    }
                    .buttonStyle(.pressableProminent)
                    .disabled(!canInstall)

                    Button { model.installCLI() } label: {
                        Label("重新安装", systemImage: "arrow.down.circle")
                    }
                    .buttonStyle(.pressable)
                    .disabled(!canInstall)
                    .help("按当前来源重新安装，可修好损坏的安装")

                    Button(role: .destructive) { confirmUninstall = true } label: {
                        Label("卸载", systemImage: "trash")
                    }
                    .buttonStyle(.pressable)
                    .disabled(!canUninstall)
                    .help("删除 uv tool 里的 chatsift")
                } else {
                    Button { model.installCLI() } label: {
                        Label("安装 sift", systemImage: "arrow.down.circle")
                    }
                    .buttonStyle(.pressableProminent)
                    .disabled(!canInstall)
                }
                if model.isCLIRunning {
                    Button("中断") { model.cancelCLI() }
                        .buttonStyle(.pressable)
                }
                Spacer(minLength: 0)
                if model.uvURL == nil {
                    Text("先装好 uv").font(DS.Typo.caption).foregroundStyle(DS.StatusColor.warn)
                }
            }
            .controlSize(.regular)

            HStack(spacing: DS.Space.sm) {
                Text("sift 由 uv 托管，安装位置固定，卸载会连同包目录一起删掉。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                Spacer(minLength: 0)
                Button("选择 sift…", action: pickSift)
                    .buttonStyle(.pressable)
                    .help("已经装在别处时，手动指定可执行文件")
            }
        }
        .cardSurface()
        .alert("卸载 sift CLI？", isPresented: $confirmUninstall) {
            Button("取消", role: .cancel) {}
            Button("卸载", role: .destructive) { model.uninstallCLI() }
        } message: {
            Text("会从 uv 里移除 chatsift 包，客户端随后无法总结、体检和看图谱；知识库里的笔记不受影响。")
        }
    }

    /// 安装 / 更新要校验本地目录；卸载只看 uv 在不在。
    private var canInstall: Bool {
        !model.isCLIRunning && model.uvURL != nil && model.cliLocalPathHasProject
    }

    private var canUninstall: Bool { !model.isCLIRunning && model.uvURL != nil }

    // MARK: - 安装来源

    private var source: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            CardHeader(String(localized: "安装来源", bundle: AppLanguage.currentBundle), symbol: "link")
            Picker("安装来源", selection: Binding(
                get: { model.cliLocalPath.trimmingCharacters(in: .whitespaces).isEmpty ? 0 : 1 },
                set: { choice in
                    if choice == 0 {
                        model.cliLocalPath = ""
                    } else if model.cliLocalPath.trimmingCharacters(in: .whitespaces).isEmpty {
                        // 选「本地目录」就直接弹选择框，选不到就留在 GitHub，不写半截路径。
                        pickLocalRepo()
                    }
                }
            )) {
                Text("GitHub 仓库").tag(0)
                Text("本地目录").tag(1)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .disabled(model.isCLIRunning)

            if model.cliLocalPath.trimmingCharacters(in: .whitespaces).isEmpty {
                HStack(spacing: DS.Space.sm) {
                    Text(verbatim: CLIManager.packageSpec)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .textSelection(.enabled)
                    Spacer(minLength: 0)
                    Text("需要联网").font(DS.Typo.caption).foregroundStyle(.tertiary)
                }
            } else {
                HStack(spacing: DS.Space.sm) {
                    TextField("本地仓库路径（含 pyproject.toml）", text: $model.cliLocalPath)
                        .font(DS.Typo.mono)
                    Button("选择…", action: pickLocalRepo).buttonStyle(.pressable)
                }
                Text("本地目录会直接从这个文件夹构建安装，改完代码要重新安装一次才生效；路径填到仓库根目录（有 pyproject.toml 的那层）。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                if !model.cliLocalPathHasProject {
                    Label("这个目录里没有 pyproject.toml，安装会失败", systemImage: "exclamationmark.triangle")
                        .font(DS.Typo.caption)
                        .foregroundStyle(DS.StatusColor.warn)
                }
            }
        }
        .cardSurface()
    }

    // MARK: - 日志

    private var console: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            LogConsole(minHeight: 180, title: String(localized: "uv 日志", bundle: AppLanguage.currentBundle), showsProgress: false, source: .cli)
                .frame(height: 200)
        }
    }

    private var notes: some View {
        DisclosureGroup(isExpanded: $advanced) {
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                ForEach(CLIAction.allCases) { action in
                    HStack(spacing: DS.Space.sm) {
                        Text(action.title).frame(width: 42, alignment: .leading)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                        Text(verbatim: "$ " + CLIManager.commandPreview(
                            CLIManager.arguments(for: action, source: model.cliSource)
                        ))
                        .font(DS.Typo.mono)
                        .textSelection(.enabled)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        Spacer(minLength: 0)
                    }
                }
                Text("装好后 `sift` 会出现在 ~/.local/bin。终端里提示找不到命令时，运行一次 uv tool update-shell 再重开终端。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
                Text("「检查更新」只比 GitHub 上的最新 Release，不会看客户端版本；从本地目录安装时以你本地代码为准，可以忽略这条提示。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.top, DS.Space.md)
        } label: {
            HStack {
                Label("实际执行的命令", systemImage: "chevron.left.forwardslash.chevron.right")
                    .font(DS.Typo.sectionTitle)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { advanced.toggle() }
        }
        .cardSurface()
    }

    // MARK: - 小工具

    private func row<Content: View>(_ title: LocalizedStringKey, @ViewBuilder content: () -> Content) -> some View {
        HStack(spacing: DS.Space.md) {
            Text(title).font(DS.Typo.rowTitle).frame(width: 96, alignment: .leading)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func path(_ value: String) -> some View {
        Text(value).font(DS.Typo.mono).foregroundStyle(.secondary)
            .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading).help(value)
    }

    private func color(for level: CLINote.Level) -> Color {
        switch level {
        case .ok: DS.StatusColor.ok
        case .warn: DS.StatusColor.warn
        case .fail: DS.StatusColor.fail
        }
    }

    private func pickSift() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = String(localized: "选择 sift", bundle: AppLanguage.currentBundle)
        panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".local/bin")
        if panel.runModal() == .OK, let url = panel.url {
            model.binaryPathSetting = url.path
            model.reload()
        }
    }

    private func pickUV() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = String(localized: "选择 uv", bundle: AppLanguage.currentBundle)
        panel.directoryURL = URL(fileURLWithPath: "/opt/homebrew/bin")
        if panel.runModal() == .OK, let url = panel.url {
            model.uvPathSetting = url.path
            model.refreshCLI()
        }
    }

    private func pickLocalRepo() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.prompt = String(localized: "选择仓库目录", bundle: AppLanguage.currentBundle)
        if panel.runModal() == .OK, let url = panel.url {
            model.cliLocalPath = url.path
        }
    }
}
