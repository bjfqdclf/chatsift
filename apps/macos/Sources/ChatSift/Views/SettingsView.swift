import AppKit
import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel

    /// Key 默认打码，需要核对时手动点开。
    @State private var revealKey = false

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

            Section("接入模型") {
                LabeledContent("接口地址") {
                    HStack(spacing: DS.Space.sm) {
                        TextField("https://…/v1", text: $model.modelBaseURL)
                            .textFieldStyle(.roundedBorder)
                            .font(DS.Typo.mono)
                            .frame(width: 300)
                        Text("OpenAI 兼容")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                    }
                }
                LabeledContent("API Key") {
                    HStack(spacing: DS.Space.sm) {
                        Group {
                            if revealKey {
                                TextField("sk-…", text: $model.modelAPIKey)
                            } else {
                                SecureField("sk-…", text: $model.modelAPIKey)
                            }
                        }
                        .textFieldStyle(.roundedBorder)
                        .font(DS.Typo.mono)
                        .frame(width: 300)
                        Button(revealKey ? "隐藏" : "显示") { revealKey.toggle() }
                            .buttonStyle(.pressable)
                        Text(model.savedModel.apiKey.isEmpty ? "未保存" : "已保存 \(model.savedModel.maskedKey)")
                            .font(DS.Typo.caption)
                            .foregroundStyle(.tertiary)
                    }
                }
                LabeledContent("模型") {
                    HStack(spacing: DS.Space.sm) {
                        TextField("例如 qwen3.8-flash", text: $model.modelName)
                            .textFieldStyle(.roundedBorder)
                            .font(DS.Typo.mono)
                            .frame(width: 220)
                        Button("拉取列表") { model.listModels() }
                            .buttonStyle(.pressable)
                            .disabled(model.isRunning || model.binaryURL == nil || model.modelBaseURL.isEmpty || model.modelAPIKey.isEmpty)
                            .help("按当前填写的地址与 Key 拉取，可直接选中一个填入")
                        if !model.modelList.isEmpty {
                            Menu("\(model.modelList.count) 个可选") {
                                ForEach(model.modelList, id: \.self) { name in
                                    Button(name) { model.modelName = name }
                                }
                            }
                            .frame(width: 120)
                        }
                    }
                }
                HStack(spacing: DS.Space.sm) {
                    Button("保存并测试") { model.saveModelConfig() }
                        .buttonStyle(.pressableProminent)
                        .disabled(model.isRunning || model.binaryURL == nil || !model.modelConfigFilled)
                    Button("测试连接") { model.testModelConfig() }
                        .buttonStyle(.pressable)
                        .disabled(model.isRunning || model.binaryURL == nil)
                    Button("清除配置") { model.clearModelConfig() }
                        .buttonStyle(.pressable)
                        .disabled(model.isRunning || model.binaryURL == nil)
                    Spacer(minLength: 0)
                    if model.isRunning, let task = model.runningTask, task.contains("模型") {
                        ProgressView().controlSize(.mini)
                    }
                }
                LabeledContent("状态") {
                    HStack(spacing: DS.Space.sm) {
                        StatusDot(color: modelStatusColor, size: 6)
                        Text(modelStatusText)
                            .font(DS.Typo.caption)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                        Spacer(minLength: DS.Space.sm)
                        Button {
                            model.reloadModelConfig()
                        } label: {
                            Label("重新读取", systemImage: "arrow.clockwise")
                        }
                        .buttonStyle(.pressable)
                        .help("丢掉未保存的修改，按 .env 里的值重填")
                        Button {
                            model.openConfigFile()
                        } label: {
                            Label("打开 .env", systemImage: "doc.text")
                        }
                        .buttonStyle(.pressable)
                    }
                }
                Text("保存交给 `sift model set`：先备份旧 .env、写入权限 0600，再真调一次对话接口；地址需 OpenAI 兼容（末尾 /v1）。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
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
                ForEach(["SIFT_HOME", "SIFT_VAULT", "SIFT_WEB_PORT", "CHATSIFT_BIN", "SIFT_API_BASE_URL", "SIFT_API_MODEL"], id: \.self) { key in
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

    // MARK: - 模型状态文案

    private var modelStatusText: String {
        if let status = model.modelStatus { return status.text }
        if model.savedModel.isComplete {
            return "已保存 · \(model.savedModel.model) · \(model.savedModel.maskedKey)"
        }
        return model.modelConfigFilled ? "有未保存的修改" : "还没配置接口"
    }

    private var modelStatusColor: Color {
        if let status = model.modelStatus {
            switch status.level {
            case .ok: return DS.StatusColor.ok
            case .warn: return DS.StatusColor.warn
            case .fail: return DS.StatusColor.fail
            }
        }
        if model.savedModel.isComplete { return DS.StatusColor.ok }
        return model.modelConfigFilled ? DS.StatusColor.warn : DS.StatusColor.idle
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
