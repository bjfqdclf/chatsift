import AppKit
import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Form {
            Section("命令行") {
                LabeledContent("sift 路径") {
                    HStack(spacing: DS.Space.sm) {
                        TextField("自动探测，可留空", text: $model.binaryPathSetting)
                            .textFieldStyle(.roundedBorder)
                            .font(DS.Typo.mono)
                            .frame(width: 300)
                        Button("选择…") { pickBinary() }
                            .buttonStyle(.pressable)
                    }
                }
                LabeledContent("当前") {
                    HStack(spacing: DS.Space.sm) {
                        StatusDot(color: model.binaryURL == nil ? DS.StatusColor.fail : DS.StatusColor.ok, size: 6)
                        Text(model.binaryURL?.path ?? "未找到，请手动指定")
                            .font(DS.Typo.mono)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Button("重新探测") { model.reload() }
                            .buttonStyle(.pressable)
                    }
                }
                LabeledContent("安装") {
                    Text("uv tool install git+https://github.com/bjfqdclf/chatsift")
                        .font(DS.Typo.mono)
                        .foregroundStyle(.tertiary)
                        .textSelection(.enabled)
                }
            }

            Section("知识库") {
                LabeledContent("SIFT_HOME") {
                    HStack(spacing: DS.Space.sm) {
                        TextField("例如 ~/chatsift", text: $model.homeOverride)
                            .textFieldStyle(.roundedBorder)
                            .font(DS.Typo.mono)
                            .frame(width: 300)
                        Button("选择…") { pickHome() }
                            .buttonStyle(.pressable)
                        Button("清空覆盖") {
                            model.homeOverride = ""
                            model.reload()
                        }
                        .buttonStyle(.pressable)
                    }
                }
                LabeledContent("生效路径") {
                    HStack(spacing: DS.Space.sm) {
                        Text(model.snapshot.knowledgeRoot?.path ?? "未解析到")
                            .font(DS.Typo.mono)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Button("打开") { model.openKnowledgeRoot() }
                            .buttonStyle(.pressable)
                            .disabled(model.snapshot.knowledgeRoot == nil)
                    }
                }
                Text("覆盖值只作为子进程环境变量传入，不会改写 ~/.config/chatsift/.env。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }

            Section("默认值") {
                LabeledContent("默认来源") {
                    Picker("", selection: $model.defaultSource) {
                        ForEach(AgentSource.allCases) { source in
                            Text(source.title).tag(source)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 200)
                }
                LabeledContent("图谱端口") {
                    HStack(spacing: DS.Space.sm) {
                        TextField("8766", value: $model.webPort, format: .number)
                            .textFieldStyle(.roundedBorder)
                            .frame(width: 90)
                            .monospacedDigit()
                        Stepper("", value: $model.webPort, in: 1024...65535)
                            .labelsHidden()
                        Text("固定端口后不再自动后移")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                    }
                }
            }

            Section("生效环境") {
                let env = model.envForDisplay
                ForEach(["SIFT_HOME", "SIFT_VAULT", "SIFT_WEB_PORT", "CHATSIFT_BIN"], id: \.self) { key in
                    LabeledContent(key) {
                        Text(env[key] ?? "—")
                            .font(DS.Typo.mono)
                            .foregroundStyle(env[key] == nil ? .tertiary : .secondary)
                            .textSelection(.enabled)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                }
                Button {
                    model.openConfigFile()
                } label: {
                    Label("打开 ~/.config/chatsift/.env", systemImage: "doc.text")
                }
                .buttonStyle(.pressable)
            }
        }
        .formStyle(.grouped)
        .frame(maxWidth: 760)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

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
