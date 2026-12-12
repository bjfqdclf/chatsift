import AppKit
import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Card(title: "sift 可执行文件", systemImage: "terminal") {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack(spacing: 8) {
                            TextField("自动探测，可留空", text: $model.binaryPathSetting)
                                .textFieldStyle(.roundedBorder)
                                .font(.system(.callout, design: .monospaced))
                            Button("选择…") { pickBinary() }
                                .controlSize(.small)
                        }
                        HStack(spacing: 8) {
                            Text("当前：\(model.binaryURL?.path ?? "未找到")")
                                .font(.system(.caption, design: .monospaced))
                                .foregroundStyle(model.binaryURL == nil ? .red : .secondary)
                                .textSelection(.enabled)
                                .lineLimit(1)
                                .truncationMode(.middle)
                            Button("重新探测") { model.reload() }
                                .controlSize(.small)
                        }
                        Text("装法：uv tool install git+https://github.com/bjfqdclf/chatsift")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                }

                Card(title: "知识库", systemImage: "externaldrive") {
                    VStack(alignment: .leading, spacing: 8) {
                        TextField("SIFT_HOME（项目地址，例如 ~/chatsift）", text: $model.homeOverride)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(.callout, design: .monospaced))
                        HStack(spacing: 8) {
                            Button("选择目录…") { pickHome() }
                                .controlSize(.small)
                            Button("清空（读 ~/.config/chatsift/.env）") {
                                model.homeOverride = ""
                                model.reload()
                            }
                            .controlSize(.small)
                        }
                        Text("生效路径：\(model.snapshot.knowledgeRoot?.path ?? "未解析到")")
                            .font(.system(.caption, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .lineLimit(2)
                            .truncationMode(.middle)
                        Text("app 只把 SIFT_HOME 传给子进程，不改你的 .env 文件。")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                }

                Card(title: "图谱与默认值", systemImage: "slider.horizontal.3") {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 12) {
                            Picker("默认来源", selection: $model.defaultSource) {
                                ForEach(AgentSource.allCases) { source in
                                    Text(source.title).tag(source)
                                }
                            }
                            .frame(maxWidth: 260)
                            Stepper(value: $model.webPort, in: 1024...65535, step: 1) {
                                Text("图谱端口 \(model.webPort)")
                                    .font(.callout)
                                    .monospacedDigit()
                            }
                            .frame(maxWidth: 240)
                        }
                        Text("sift wiki serve 默认 8766，被占用时命令行会自动后移；这里指定则固定端口。")
                            .font(.caption2)
                            .foregroundStyle(.tertiary)
                    }
                }

                Card(title: "生效环境（只读）", systemImage: "list.bullet.rectangle") {
                    let env = model.envForDisplay
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(["SIFT_HOME", "SIFT_VAULT", "SIFT_WEB_PORT", "CHATSIFT_BIN"], id: \.self) { key in
                            HStack(spacing: 8) {
                                Text(key)
                                    .font(.system(.caption, design: .monospaced))
                                    .foregroundStyle(.secondary)
                                    .frame(width: 130, alignment: .leading)
                                Text(env[key] ?? "—")
                                    .font(.system(.caption, design: .monospaced))
                                    .textSelection(.enabled)
                                    .lineLimit(1)
                                    .truncationMode(.middle)
                            }
                        }
                        HStack(spacing: 8) {
                            Button("打开 ~/.config/chatsift/.env") { model.openConfigFile() }
                                .controlSize(.small)
                            Button("打开知识库") { model.openKnowledgeRoot() }
                                .controlSize(.small)
                                .disabled(model.snapshot.knowledgeRoot == nil)
                        }
                        .padding(.top, 4)
                    }
                }
            }
            .padding(20)
            .frame(maxWidth: 820, alignment: .leading)
        }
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
