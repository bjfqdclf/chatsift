import AppKit
import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.xl) {
                binaryCard
                knowledgeCard
                behaviorCard
                environmentCard
            }
            .padding(.horizontal, DS.Space.xl)
            .padding(.vertical, DS.Space.xl)
            .frame(maxWidth: 720, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    // MARK: - sift 路径

    private var binaryCard: some View {
        section("命令行", symbol: "terminal") {
            VStack(alignment: .leading, spacing: DS.Space.md) {
                HStack(spacing: DS.Space.sm) {
                    TextField("自动探测，可留空", text: $model.binaryPathSetting)
                        .textFieldStyle(.roundedBorder)
                        .font(DS.Typo.mono)
                    Button("选择…") { pickBinary() }
                        .buttonStyle(.pressable)
                }
                HStack(spacing: DS.Space.sm) {
                    StatusDot(color: model.binaryURL == nil ? DS.StatusColor.fail : DS.StatusColor.ok, size: 6)
                    Text(model.binaryURL?.path ?? "未找到，请手动指定")
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 0)
                    Button("重新探测") { model.reload() }
                        .buttonStyle(.pressable)
                }
                Text("安装：uv tool install git+https://github.com/bjfqdclf/chatsift")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .textSelection(.enabled)
            }
        }
    }

    // MARK: - 知识库

    private var knowledgeCard: some View {
        section("知识库", symbol: "externaldrive") {
            VStack(alignment: .leading, spacing: DS.Space.md) {
                HStack(spacing: DS.Space.sm) {
                    TextField("SIFT_HOME，例如 ~/chatsift", text: $model.homeOverride)
                        .textFieldStyle(.roundedBorder)
                        .font(DS.Typo.mono)
                    Button("选择…") { pickHome() }
                        .buttonStyle(.pressable)
                }
                HStack(spacing: DS.Space.sm) {
                    Text(model.snapshot.knowledgeRoot?.path ?? "未解析到路径")
                        .font(DS.Typo.mono)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .lineLimit(2)
                        .truncationMode(.middle)
                    Spacer(minLength: 0)
                    Button("打开") { model.openKnowledgeRoot() }
                        .buttonStyle(.pressable)
                        .disabled(model.snapshot.knowledgeRoot == nil)
                    Button("清空覆盖") {
                        model.homeOverride = ""
                        model.reload()
                    }
                    .buttonStyle(.pressable)
                }
                Text("覆盖值只作为子进程环境变量传入，不会改写 ~/.config/chatsift/.env。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }
        }
    }

    // MARK: - 行为

    private var behaviorCard: some View {
        section("默认值", symbol: "slider.horizontal.3") {
            VStack(alignment: .leading, spacing: DS.Space.md) {
                HStack(spacing: DS.Space.md) {
                    Text("默认来源")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .frame(width: 66, alignment: .leading)
                    Picker("", selection: $model.defaultSource) {
                        ForEach(AgentSource.allCases) { source in
                            Text(source.title).tag(source)
                        }
                    }
                    .labelsHidden()
                    .frame(maxWidth: 200)
                }
                HStack(spacing: DS.Space.md) {
                    Text("图谱端口")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .frame(width: 66, alignment: .leading)
                    TextField("8766", value: $model.webPort, format: .number)
                        .textFieldStyle(.roundedBorder)
                        .frame(width: 90)
                        .monospacedDigit()
                    Stepper("", value: $model.webPort, in: 1024...65535)
                        .labelsHidden()
                    Text("被占用时命令行会自动后移，这里固定端口后就不再后移")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                }
            }
        }
    }

    // MARK: - 环境

    private var environmentCard: some View {
        section("生效环境", symbol: "list.bullet.rectangle") {
            let env = model.envForDisplay
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                ForEach(["SIFT_HOME", "SIFT_VAULT", "SIFT_WEB_PORT", "CHATSIFT_BIN"], id: \.self) { key in
                    HStack(alignment: .firstTextBaseline, spacing: DS.Space.md) {
                        Text(key)
                            .font(DS.Typo.mono)
                            .foregroundStyle(.tertiary)
                            .frame(width: 118, alignment: .leading)
                        Text(env[key] ?? "—")
                            .font(DS.Typo.mono)
                            .foregroundStyle(env[key] == nil ? .tertiary : .secondary)
                            .textSelection(.enabled)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                }
                Divider().opacity(0.4).padding(.vertical, DS.Space.xs)
                Button {
                    model.openConfigFile()
                } label: {
                    Label("打开 ~/.config/chatsift/.env", systemImage: "doc.text")
                }
                .buttonStyle(.pressable)
            }
        }
    }

    private func section<Content: View>(_ title: String, symbol: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader(title, symbol: symbol)
            content().cardSurface()
        }
    }

    // MARK: - 选择器

    private func pickBinary() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = false
        panel.prompt = "选择 sift"
        panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".local/bin")
        if panel.runModal() == .OK, let url = panel.url {
            model.binaryPathSetting = url.path
            model.reload()
        }
    }

    private func pickHome() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = "选择项目地址"
        if panel.runModal() == .OK, let url = panel.url {
            model.homeOverride = url.path
            model.reload()
        }
    }
}
